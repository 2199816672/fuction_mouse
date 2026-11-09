#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""应用内检查更新与一键升级（纯逻辑层，不依赖 Qt，便于单元测试）。

链路：查询 GitHub latest release → 找到一键安装包资产 → 下载（可取消、带进度）
→ SHA256 校验 → 退出主程序后由安装程序静默升级并自动重启。

网络 / 下载都必须在工作线程里调用；本模块不接触任何 Qt 控件。
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

REPO = "2199816672/fuction_mouse"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET_API = f"https://api.github.com/repos/{REPO}/releases/assets/{{id}}"
RELEASES_URL = f"https://github.com/{REPO}/releases"
USER_AGENT = "FunctionMouse-Updater"
TOKEN_ENV_VARS = ("GITHUB_TOKEN", "GH_TOKEN", "GITHUB_ACCESS_TOKEN")
PRIVATE_HINT = (
    "仓库可能是私有的，且本机未找到 GitHub 登录凭据。"
    "请登录 GitHub CLI（gh auth login）或设置环境变量 GITHUB_TOKEN。"
)

# 只认官方命名的一键安装包，避免误下便携 zip 或被改名的资产
SETUP_NAME_RE = re.compile(r"^FunctionMouse-Setup-v[0-9][0-9A-Za-z.\-]*\.exe$", re.I)
SHA256_RE = re.compile(r"\b([0-9a-f]{64})\b", re.I)
DIGEST_RE = re.compile(r"^sha256:([0-9a-f]{64})$", re.I)
_PRERELEASE_RE = re.compile(r"[-+](?:alpha|beta|rc|dev|pre|preview|a|b)\d*", re.I)


class UpdateError(Exception):
    """检查更新 / 下载过程中可展示给用户的错误。"""


class UpdateCancelled(Exception):
    """用户主动取消下载。"""


class _StripAuthRedirect(urllib.request.HTTPRedirectHandler):
    """私有仓库资产会 302 到签名 URL；跨主机时要去掉 Authorization，
    否则对象存储会因同时存在两种认证方式而拒绝请求。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and new.has_header("Authorization"):
            new.remove_header("Authorization")
        return new


def _safe_opener():
    """所有网络请求统一走这个 opener，重定向时剥离认证头。"""
    return urllib.request.build_opener(_StripAuthRedirect()).open


_token_lock = threading.Lock()
_token_cache = None  # None = 尚未探测；"" = 已确认本机没有凭据


def _token_from_gh_cli() -> str:
    exe = shutil.which("gh")
    if not exe:
        for base in (os.environ.get("ProgramFiles", ""),
                     os.environ.get("LOCALAPPDATA", "")):
            candidate = Path(base) / "GitHub CLI" / "gh.exe"
            if candidate.is_file():
                exe = str(candidate)
                break
    if not exe:
        return ""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        result = subprocess.run(
            [exe, "auth", "token"], capture_output=True, text=True,
            timeout=6, creationflags=flags,
        )
        if result.returncode == 0:
            return (result.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def _token_from_gh_config() -> str:
    """兼容旧版 gh：token 曾明文存在 hosts.yml，新版已改用系统凭据库。"""
    candidates = [Path.home() / ".config" / "gh" / "hosts.yml"]
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        candidates.insert(0, Path(appdata) / "GitHub CLI" / "hosts.yml")
    pattern = re.compile(r"^\s*oauth_token:\s*['\"]?([^\s'\"#]+)", re.M)
    for path in candidates:
        try:
            match = pattern.search(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if match:
            return match.group(1)
    return ""


def _find_token() -> str:
    for name in TOKEN_ENV_VARS:
        value = (os.environ.get(name) or "").strip()
        if value:
            return value
    return _token_from_gh_cli() or _token_from_gh_config()


def github_token(refresh: bool = False) -> str:
    """读取本机 GitHub 凭据；只在内存里缓存，绝不写日志或配置文件。"""
    global _token_cache
    with _token_lock:
        if refresh or _token_cache is None:
            _token_cache = _find_token()
        return _token_cache


def auth_headers(accept: str = "application/vnd.github+json") -> dict:
    headers = {"User-Agent": USER_AGENT, "Accept": accept}
    token = github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


@dataclass
class ReleaseInfo:
    version: str
    tag: str
    name: str
    body: str
    page_url: str
    setup_name: str = ""
    setup_url: str = ""
    setup_size: int = 0
    sha256: str = ""
    setup_asset_id: int = 0

    @property
    def has_installer(self) -> bool:
        return bool(self.setup_url and self.setup_name)


def version_tuple(version) -> tuple:
    """把版本号补齐到固定 4 段，(1,2) 与 (1,2,0) 才能正确比较。

    预发布 / 构建元数据（-beta.1、+build）不参与数字比较，否则
    1.3.0-beta.1 会被误判成比 1.3.0 还新。
    """
    text = str(version or "").strip().lstrip("vV")
    core = re.split(r"[-+]", text, maxsplit=1)[0]
    parts = re.findall(r"\d+", core)[:4]
    parts += ["0"] * (4 - len(parts))
    return tuple(int(p) for p in parts)


def _is_prerelease(version) -> bool:
    return bool(_PRERELEASE_RE.search(str(version or "").strip().lstrip("vV")))


def is_newer(remote: str, current: str) -> bool:
    if not remote:
        return False
    r, c = version_tuple(remote), version_tuple(current)
    if r != c:
        return r > c
    # 数字段相同时，正式版高于预发布版；两个预发布之间不互相提示
    return _is_prerelease(current) and not _is_prerelease(remote)


def parse_sha256_from_notes(body: str, asset_name: str) -> str:
    """兼容旧发布说明：从含资产名的行里提取 64 位十六进制校验值。"""
    needle = asset_name.lower()
    for line in str(body or "").splitlines():
        if needle in line.lower():
            match = SHA256_RE.search(line)
            if match:
                return match.group(1).lower()
    return ""


def _http_error(exc, has_token: bool) -> str:
    code = getattr(exc, "code", None)
    if code == 403:
        remaining = None
        try:
            remaining = exc.headers.get("X-RateLimit-Remaining")
        except Exception:
            pass
        if str(remaining) == "0":
            return "GitHub API 请求次数已用完（匿名每小时 60 次），请稍后再试。"
        return "GitHub 凭据无效或没有访问权限，请重新登录 GitHub CLI。"
    if code == 401:
        return "GitHub 凭据无效或没有访问权限，请重新登录 GitHub CLI。"
    if code == 404 and not has_token:
        return f"无法访问最新发布信息（HTTP 404）。{PRIVATE_HINT}"
    if code == 404:
        return "找不到发布信息（HTTP 404），新版本可能尚未发布。"
    return f"更新服务器返回 HTTP {code or '错误'}：{exc}"


def fetch_latest_release(timeout: float = 10, api_url: str = API_URL,
                         opener=None) -> ReleaseInfo:
    """查询最新 Release。找不到安装包资产不算错误，界面会退回「打开发布页」。

    仓库是私有的时候必须带本机 GitHub 凭据；凭据过期会刷新后重试一次。
    """
    _open = opener or _safe_opener()
    payload = None
    last_exc = None
    for attempt in (0, 1):
        headers = auth_headers()
        has_token = bool(headers.get("Authorization"))
        req = urllib.request.Request(api_url, headers=headers)
        try:
            with _open(req, timeout=timeout) as resp:
                payload = resp.read().decode("utf-8", "replace")
            break
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if attempt == 0 and exc.code in (401, 403) and has_token:
                github_token(refresh=True)
                continue
            raise UpdateError(_http_error(exc, has_token)) from exc
        except (urllib.error.URLError, OSError, TimeoutError,
                http.client.HTTPException, UnicodeError) as exc:
            # 响应体读到一半断开会抛 IncompleteRead（HTTPException 子类），
            # 不能让它变成一段原始异常文本直接展示给用户。
            raise UpdateError(f"无法连接更新服务器：{exc}") from exc
    if payload is None:
        raise UpdateError(f"无法连接更新服务器：{last_exc}")

    try:
        data = json.loads(payload)
        if not isinstance(data, dict):
            raise ValueError("不是 JSON 对象")
    except (ValueError, TypeError) as exc:
        raise UpdateError("更新信息格式异常") from exc

    tag = str(data.get("tag_name") or "")
    version = tag.lstrip("vV")
    title = str(data.get("name") or f"v{version}")
    body = str(data.get("body") or "")
    page_url = str(data.get("html_url") or RELEASES_URL)

    info = ReleaseInfo(version=version, tag=tag, name=title,
                       body=body, page_url=page_url)

    for asset in (data.get("assets") or []):
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        if not SETUP_NAME_RE.match(name):
            continue
        info.setup_name = name
        info.setup_url = str(asset.get("browser_download_url") or "")
        try:
            info.setup_size = int(asset.get("size") or 0)
        except (TypeError, ValueError):
            info.setup_size = 0
        try:
            info.setup_asset_id = int(asset.get("id") or 0)
        except (TypeError, ValueError):
            info.setup_asset_id = 0
        # 新版 GitHub API 直接给出 digest，旧版发布说明里也有校验值
        digest = str(asset.get("digest") or "")
        match = DIGEST_RE.match(digest)
        if match:
            info.sha256 = match.group(1).lower()
        else:
            info.sha256 = parse_sha256_from_notes(body, name)
        break

    return info


def installer_url(info: ReleaseInfo) -> str:
    """私有仓库必须走带认证的 API 资产端点；browser_download_url 依赖浏览器会话。"""
    if info.setup_asset_id and github_token():
        return ASSET_API.format(id=info.setup_asset_id)
    return info.setup_url


def download_headers() -> dict:
    headers = {"User-Agent": USER_AGENT}
    token = github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
        headers["Accept"] = "application/octet-stream"
    return headers


def update_dir() -> Path:
    path = Path(tempfile.gettempdir()) / "FunctionMouse-Updates"
    path.mkdir(parents=True, exist_ok=True)
    return path


def cleanup_old_installers(keep: Path) -> None:
    """校验成功后清掉旧版本安装包与中断残留，避免临时目录堆积几百 MB。"""
    keep = Path(keep).resolve()
    try:
        entries = list(keep.parent.iterdir())
    except OSError:
        return
    for item in entries:
        if item.resolve() == keep or not item.is_file():
            continue
        name = item.name
        stale_part = name.startswith(".FunctionMouse-Setup") and name.endswith(".part")
        old_setup = bool(SETUP_NAME_RE.match(name))
        if not (stale_part or old_setup):
            continue
        try:
            item.unlink()
        except OSError:
            pass


def safe_download_path(info: ReleaseInfo) -> Path:
    """资产名来自远端，但已经过 SETUP_NAME_RE 白名单，这里再防一次路径穿越。"""
    name = Path(info.setup_name).name
    if not SETUP_NAME_RE.match(name):
        raise UpdateError("安装包文件名不合法，已取消下载")
    return update_dir() / name


def download_file(url: str, dest: Path, progress_cb: Optional[Callable] = None,
                  cancel: Optional[threading.Event] = None,
                  timeout: float = 30, chunk_size: int = 256 * 1024,
                  opener=None, headers=None,
                  expected_size: int = 0,
                  expected_sha256: str = "") -> Path:
    """下载到唯一的 .part 再原子替换，校验通过后才变成正式安装包。

    - 唯一 part 名：取消后旧线程还在跑也不会和新一次下载写同一文件。
    - Content-Length 核对：连接被提前截断时 read() 只是返回 b""，不抛异常，
      不核对长度就会把半截 exe 当成完整包直接安装。
    - expected_size：私有仓库资产常以 chunked 传输，用它兜底进度条和完整性。
    - expected_sha256：在 os.replace 之前校验，坏包永远不会进入待安装路径。
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(
        f".{dest.name}.{os.getpid()}.{threading.get_ident()}."
        f"{int(time.time() * 1000)}.part"
    )
    req = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    _open = opener or _safe_opener()

    try:
        with _open(req, timeout=timeout) as resp, open(part, "wb") as out:
            resp_headers = getattr(resp, "headers", {}) or {}
            try:
                declared = int(resp_headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                declared = 0
            try:
                expected_size = max(0, int(expected_size or 0))
            except (TypeError, ValueError):
                expected_size = 0
            total = declared if declared > 0 else expected_size
            done = 0
            while True:
                if cancel is not None and cancel.is_set():
                    raise UpdateCancelled()
                block = resp.read(chunk_size)
                if not block:
                    break
                out.write(block)
                done += len(block)
                if progress_cb is not None:
                    progress_cb(done, total)
        if declared > 0 and done != declared:
            raise UpdateError(
                f"下载不完整（收到 {done}/{declared} 字节），已取消安装，请重试")
        if expected_size > 0 and declared > 0 and declared != expected_size:
            raise UpdateError(
                "下载大小与发布信息不一致，可能取到了错误的资产，已取消安装")
        if expected_size > 0 and done != expected_size:
            raise UpdateError(
                f"安装包大小与发布信息不一致（{done}/{expected_size} 字节），已取消安装")
        if expected_sha256 and file_sha256(part).lower() != str(expected_sha256).lower():
            raise UpdateError("安装包 SHA256 校验失败，已取消安装")
        os.replace(part, dest)
    except BaseException:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    cleanup_old_installers(dest)
    return dest


def file_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk_size), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_download(path: Path, expected: str) -> Optional[bool]:
    """返回 None 表示发布方没提供校验值（跳过校验）。"""
    if not expected:
        return None
    return file_sha256(path).lower() == str(expected).lower()


_pending_lock = threading.Lock()
_pending_install: Optional[str] = None


def queue_install(path) -> None:
    """登记待启动的安装包；由 main.py 在事件循环退出后再真正启动。"""
    global _pending_install
    with _pending_lock:
        _pending_install = str(path)


def cancel_pending_install() -> None:
    """退出流程异常、程序其实没关掉时撤销登记，避免下次正常退出误装。"""
    global _pending_install
    with _pending_lock:
        _pending_install = None


def consume_pending_install() -> Optional[str]:
    global _pending_install
    with _pending_lock:
        path, _pending_install = _pending_install, None
    return path


def launch_installer(path, restart: bool = True,
                     minimized: bool = False) -> None:
    """启动 Inno Setup 安装包。

    必须等 GUI 事件循环退出后再调用；installer.iss 的 InitializeSetup 还会
    额外等待几秒，确保旧进程的文件映射彻底释放，CloseApplications 才有意义。
    /RESTARTAPP=1 让静默安装完成后自动拉起新版本。
    """
    path = Path(path)
    if not path.is_file():
        raise UpdateError(f"安装包不存在：{path}")
    args = [str(path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"]
    if restart:
        args.append("/RESTARTAPP=1")
    # 升级前若是开机自启（--minimized 托盘运行），升级后保持一致
    if minimized:
        args.append("/RESTARTARGS=--minimized")
    log = path.parent / "upgrade-setup.log"
    args.append(f'/LOG="{log}"')
    flags = 0
    if sys.platform == "win32":
        flags = (getattr(subprocess, "DETACHED_PROCESS", 0)
                 | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    subprocess.Popen(
        args,
        cwd=str(path.parent),
        close_fds=True,
        creationflags=flags,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
