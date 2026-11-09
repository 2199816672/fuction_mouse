#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""构建 Function Mouse 的一键安装程序（端到端）。

用法：
    python build_installer.py                # 重新打包 exe + 编译 setup.exe
    python build_installer.py --skip-exe     # 复用最近一次构建的程序目录，只编译安装包
    python build_installer.py --portable     # 额外生成免安装 zip

输出：
    dist/installer/FunctionMouse-Setup-v<版本>.exe
    dist/installer/FunctionMouse-v<版本>-win64.zip（仅 --portable）

版本号唯一来源是 core/config.py 的 APP_VERSION，安装脚本通过
ISCC 的 /dMyAppVersion 注入，避免多处硬编码不同步。
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST_APP = ROOT / "dist" / "FunctionMouse"
OUT_DIR = ROOT / "dist" / "installer"
ISS = ROOT / "installer.iss"
ISL = ROOT / "packaging" / "ChineseSimplified.isl"

# 程序运行时生成的用户数据。绝不能进入安装清单：一旦被登记，覆盖升级会用
# 包内默认配置覆盖用户设置（ignoreversion），卸载时还会被当作安装文件删掉。
# config.json 的备份 / 另存文件带时间戳，必须用通配符扫，不能只列固定名字。
RUNTIME_DATA = ("templates", "records", "models")
CONFIG_PATTERNS = ("config.json", "config.json.*")
COMPLETE_MARKER = "_complete"


def read_version() -> str:
    text = (ROOT / "core" / "config.py").read_text(encoding="utf-8")
    match = re.search(r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']', text, re.M)
    if not match:
        raise RuntimeError("无法从 core/config.py 读取 APP_VERSION")
    return match.group(1)


def ensure_utf8_bom() -> None:
    """Inno Setup 需要 BOM 才能正确解析含中文的脚本 / 语言包。"""
    for path in (ISS, ISL):
        data = path.read_bytes()
        if not data.startswith(b"\xef\xbb\xbf"):
            path.write_bytes(b"\xef\xbb\xbf" + data)
            print(f"已为 {path.name} 补上 UTF-8 BOM")


def latest_staging_app():
    """找到最近一次**完整**构建出的程序目录，供 --skip-exe 复用。

    PyInstaller 生成 exe 后、复制 _internal 中途失败会留下「有 exe 但缺文件」
    的半残目录；以前按 mtime 选最新会把这种目录打进安装包。现在只认带
    _complete 标记的目录。
    """
    candidates = [
        p for p in ROOT.glob("dist/staging_*/FunctionMouse")
        if (p / "FunctionMouse.exe").is_file()
        and (p.parent / COMPLETE_MARKER).is_file()
    ]
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0] if candidates else None


def find_iscc() -> str:
    env = os.environ.get("ISCC")
    if env and Path(env).is_file():
        return env
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return found
    candidates = []
    for var in ("LOCALAPPDATA", "ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(var)
        if base:
            candidates.append(Path(base) / "Programs" / "Inno Setup 6" / "ISCC.exe")
            candidates.append(Path(base) / "Inno Setup 6" / "ISCC.exe")
    candidates += [
        Path("C:/Program Files (x86)/Inno Setup 6/ISCC.exe"),
        Path("C:/Program Files/Inno Setup 6/ISCC.exe"),
        Path("C:/Program Files (x86)/Inno Setup 5/ISCC.exe"),
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    raise RuntimeError(
        "未找到 Inno Setup 编译器 ISCC.exe。请先安装：\n"
        "  winget install --id JRSoftware.InnoSetup -e\n"
        "或设置环境变量 ISCC 指向 ISCC.exe。"
    )


def build_exe() -> Path:
    # 每次用全新的暂存目录，天然不会混入上次运行生成的 config.json / records，
    # 也不需要删除任何旧产物（批量删除在受控环境下会被拦截）。
    stage = ROOT / "dist" / f"staging_{time.strftime('%Y%m%d_%H%M%S')}"
    stage.mkdir(parents=True, exist_ok=True)
    print(f"暂存目录: {stage}", flush=True)
    print("正在用 PyInstaller 打包程序，请稍候……", flush=True)
    subprocess.run(
        [sys.executable, "build_exe.py", "--distpath", str(stage)],
        cwd=ROOT, check=True,
    )
    app_dir = stage / "FunctionMouse"
    exe = app_dir / "FunctionMouse.exe"
    if not exe.is_file():
        raise RuntimeError(f"打包结束但没有找到 {exe}")
    # 只有完整走完 PyInstaller 的流程才允许被 --skip-exe 复用
    (stage / COMPLETE_MARKER).write_text(
        f"complete {time.strftime('%Y-%m-%d %H:%M:%S')}\n", encoding="utf-8")
    others = [p for p in (ROOT / "dist").glob("staging_*") if p != stage]
    if others:
        print(f"提示: dist/ 下还有 {len(others)} 个历史暂存目录，确认无用后可手动清理",
              flush=True)
    print(f"程序目录: {app_dir}")
    return app_dir


def sanitize_app_dir(app_dir: Path) -> None:
    """把源目录里残留的运行时数据挪到构建目录外，保证打包源是纯程序文件。

    暂存目录可能被直接双击运行过（exe 会在同目录生成 config.json 和数据目录），
    ``--skip-exe`` 复用它时若不清干净，安装包就会夹带默认配置。
    用移动而不是删除，既保住数据，也避开受控环境下的批量删除限制。
    """
    park = app_dir.parent / "_runtime_leftovers"
    moved = []
    targets = [app_dir / name for name in RUNTIME_DATA]
    for pattern in CONFIG_PATTERNS:
        targets.extend(app_dir.glob(pattern))
    for src in sorted(set(targets)):
        name = src.name
        if not src.exists():
            continue
        stamp = time.strftime("%H%M%S")
        dst = park / f"{stamp}_{name}"
        suffix = 0
        while dst.exists():
            suffix += 1
            dst = park / f"{stamp}_{suffix}_{name}"
        try:
            park.mkdir(exist_ok=True)
            src.rename(dst)
            moved.append(name)
        except OSError as exc:
            print(f"警告：无法移出 {name}: {exc}", flush=True)
    if moved:
        print(f"已从打包源移出运行时数据: {', '.join(moved)}", flush=True)
    else:
        print("打包源干净（无运行时数据）", flush=True)


def build_setup(version: str, iscc: str, app_dir: Path) -> Path:
    sanitize_app_dir(app_dir)
    ensure_utf8_bom()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    name = f"FunctionMouse-Setup-v{version}"
    # 编译失败时不能让上次同名安装包留在输出目录里冒充新产物
    old_setup = OUT_DIR / f"{name}.exe"
    if old_setup.exists():
        try:
            old_setup.unlink()
            print("已移除上次同名安装包，避免编译失败时留下过期产物", flush=True)
        except OSError as exc:
            raise RuntimeError(f"无法移除旧安装包 {old_setup}: {exc}") from exc
    cmd = [
        iscc,
        f"/dMyAppVersion={version}",
        f"/dSourceDir={app_dir}",
        f"/O{OUT_DIR}",
        f"/F{name}",
        str(ISS),
    ]
    print("正在编译安装程序……", flush=True)
    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode != 0:
        raise RuntimeError(f"ISCC 编译失败，退出码 {result.returncode}")
    setup = OUT_DIR / f"{name}.exe"
    if not setup.is_file():
        raise RuntimeError(f"编译结束但没有找到 {setup}")
    return setup


def build_portable(version: str, app_dir: Path) -> Path:
    zip_path = OUT_DIR / f"FunctionMouse-v{version}-win64.zip"
    print("正在生成免安装 zip（可能需要一两分钟）……", flush=True)
    shutil.make_archive(
        str(zip_path.with_suffix("")), "zip",
        root_dir=str(app_dir.parent), base_dir=app_dir.name,
    )
    return zip_path


def main() -> int:
    parser = argparse.ArgumentParser(description="构建 Function Mouse 安装程序")
    parser.add_argument("--skip-exe", action="store_true",
                        help="复用已有 dist/FunctionMouse，跳过 PyInstaller")
    parser.add_argument("--portable", action="store_true",
                        help="额外生成免安装 zip")
    args = parser.parse_args()

    version = read_version()
    iscc = find_iscc()
    print(f"版本 v{version} | ISCC: {iscc}")

    if args.skip_exe:
        app_dir = latest_staging_app()
        if app_dir is None or not (app_dir / "FunctionMouse.exe").is_file():
            raise RuntimeError(
                "--skip-exe 找不到带 _complete 标记的完整构建目录，"
                "请先运行一次完整构建（不加 --skip-exe）"
            )
        print(f"复用已有程序目录: {app_dir}")
    else:
        app_dir = build_exe()

    setup = build_setup(version, iscc, app_dir)
    print(f"安装包: {setup} ({setup.stat().st_size / 1024 / 1024:.1f} MB)")

    if args.portable:
        zip_path = build_portable(version, app_dir)
        print(f"便携包: {zip_path} ({zip_path.stat().st_size / 1024 / 1024:.1f} MB)")

    print("构建完成。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"构建失败: {exc}", file=sys.stderr)
        raise SystemExit(1)
