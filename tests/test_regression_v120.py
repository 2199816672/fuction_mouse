#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.2.0 / v1.3.0 缺陷回归测试。

所有会真实移动鼠标 / 按键的路径都用桩替换 Win32 调用，测试全程无副作用，
也不会修改用户配置。运行：python tests/test_regression_v120.py
"""
import json
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import config as config_mod
from core import recorder as recorder_mod
from core import clicker as clicker_mod
from core.config import APP_VERSION, Config
from core.recorder import InputEvent, Recorder, RecordState, _parse_event
from core.clicker import MouseClicker
from core.keyboard_emulator import KeyboardEmulator, KeyboardState

_results = []


def check(name, ok, detail=""):
    _results.append((name, bool(ok), detail))


class FakeWin32:
    """记录所有模拟输入调用，不发真实系统消息。"""

    def __init__(self):
        self.calls = []

    def SetCursorPos(self, x, y):
        self.calls.append(("setpos", x, y))
        return 1

    def mouse_event(self, *args):
        self.calls.append(("mouse",) + args)

    def keybd_event(self, *args):
        self.calls.append(("key",) + args)

    def VkKeyScanW(self, ch):
        return -1


def test_version_and_coerce():
    check("版本号统一为 1.3.0", APP_VERSION == "1.3.0", APP_VERSION)

    coerce = Config._coerce
    check("bool 不再混进 int 字段",
          coerce(True, 100) == 100 and coerce(False, 100) == 100)
    check("bool 不再混进 float 字段", coerce(True, 1.0) == 1.0)
    check("bool 不再混进 str 字段", coerce(True, "F6") == "F6")
    check("list 字段拒绝非字典元素",
          coerce(["bad", 1], []) == [] and coerce([{"id": 1}], []) == [{"id": 1}])
    check("inf / NaN 仍被拒绝",
          coerce(float("inf"), 1.0) == 1.0 and coerce(float("nan"), 1.0) == 1.0)


def test_readonly_install_dir():
    """安装到只读目录时数据目录应回退到用户目录，而不是启动崩溃。"""
    tmp = tempfile.mkdtemp(prefix="fm_data_")
    with mock.patch.object(config_mod, "_is_writable", return_value=False), \
         mock.patch.object(config_mod, "_user_data_root", return_value=Path(tmp)), \
         mock.patch.object(sys, "frozen", True, create=True), \
         mock.patch.object(sys, "executable",
                           r"C:\Program Files\FunctionMouse\FunctionMouse.exe"):
        result = config_mod._app_root()
    check("只读安装目录自动回退用户目录", result == Path(tmp), str(result))
    check("写探针能识别不存在的目录",
          config_mod._is_writable(Path(tmp) / "no_such_dir") is False)


def test_recorder():
    check("inf 时间戳被丢弃", _parse_event({
        "event_type": "move", "timestamp": "inf"}) is None)
    check("1e400 时间戳被丢弃", _parse_event({
        "event_type": "move", "timestamp": 1e400}) is None)
    check("正常时间戳保留", _parse_event({
        "event_type": "move", "timestamp": 1.5}).timestamp == 1.5)

    tmp = tempfile.mkdtemp(prefix="fm_rec_")
    path = Path(tmp) / "record.json"

    r = Recorder()
    r._events = [InputEvent(event_type="move", timestamp=0.0,
                            button="", x=1, y=2, key="", action="")]
    ok = r.save(str(path))
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    check("录像原子写入成功", ok and isinstance(saved, list) and len(saved) == 1)
    check("临时文件已清理", not Path(str(path) + ".tmp").exists())

    # 未调用 set_callbacks() 直接回放：旧版会 AttributeError 被吞掉后谎报完成
    logs = []
    fake = FakeWin32()
    with mock.patch.object(recorder_mod, "_user32", fake):
        r2 = Recorder()
        r2._events = [InputEvent(event_type="move", timestamp=0.0,
                                 button="", x=1, y=2, key="", action="")]
        r2._on_log = logs.append
        r2.start_play(total=1, speed=1.0)
        thread = r2._thread
        thread.join(3)
    check("未注册回调也能正常回放",
          r2.state == RecordState.IDLE
          and not any("异常" in m for m in logs)
          and any("回放完成" in m for m in logs),
          " / ".join(logs))
    check("回放移动事件确实发出", any(c[0] == "setpos" for c in fake.calls))


def test_clicker_hold():
    fake = FakeWin32()
    with mock.patch.object(clicker_mod, "_user32", fake):
        c = MouseClicker()
        c.configure(interval_ms=1, click_mode="hold",
                    pos_mode="fixed", fixed_pos=(10, 20))
        c.start()
        time.sleep(0.45)
        pressed = c._hold_active
        c.stop()
        time.sleep(0.05)
        downs = [x for x in fake.calls if x[0] == "mouse" and x[1] == 0x0002]
        ups = [x for x in fake.calls if x[0] == "mouse" and x[1] == 0x0004]
        check("hold 模式确实按下过", pressed, f"down={len(downs)}")
        check("stop 后按键成对抬起",
              not c._hold_active and len(downs) == len(ups) and len(downs) > 0,
              f"down={len(downs)} up={len(ups)}")

        # 快速启停：线程还没按下时 stop 不能留下未抬起的键
        fake2 = FakeWin32()
        with mock.patch.object(clicker_mod, "_user32", fake2):
            c2 = MouseClicker()
            c2.configure(interval_ms=1, click_mode="hold",
                         pos_mode="fixed", fixed_pos=(10, 20))
            c2.start()
            c2.stop()
            time.sleep(0.4)
            d2 = [x for x in fake2.calls if x[0] == "mouse" and x[1] == 0x0002]
            u2 = [x for x in fake2.calls if x[0] == "mouse" and x[1] == 0x0004]
            check("快速启停不残留按下的键",
                  not c2._hold_active and len(d2) == len(u2),
                  f"down={len(d2)} up={len(u2)}")

        # owner 令牌：旧线程不能误松新任务按下的键
        c3 = MouseClicker()
        c3._hold_active = True
        c3._hold_owner = 999
        c3._hold_button = "left"
        blocked = c3._release_hold(1)
        still_held = c3._hold_active
        released = c3._release_hold()
        check("按 run token 区分按键归属",
              blocked is False and still_held and released is True
              and not c3._hold_active)


def test_keyboard_stop():
    k = KeyboardEmulator()
    k._state = KeyboardState.RUNNING
    notified = []
    k._on_state_change = lambda s: notified.append(s)
    k._release_pressed = lambda: None
    before = k._run_id
    k.stop()
    check("停止时递增 run_id 避免重复收尾",
          k._run_id == before + 1 and len(notified) == 1
          and k.state == KeyboardState.IDLE,
          f"run_id {before}->{k._run_id} notify={len(notified)}")


class StubListener:
    def __init__(self, *args, **kwargs):
        self.daemon = True

    def start(self):
        return None


def test_gui_smoke():
    from PySide6.QtWidgets import QApplication
    from gui.theme import apply_theme

    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    with mock.patch("keyboard.add_hotkey", return_value=None), \
         mock.patch("keyboard.unhook_all", return_value=None), \
         mock.patch("pynput.mouse.Listener", StubListener), \
         mock.patch.object(Config, "save", return_value=True):
        from gui.main_window import MainWindow
        w = MainWindow()
        w.show()
        app.processEvents()
        check("版本比较补齐 4 段", w._version_tuple("1.2") == (1, 2, 0, 0))
        check("定时器持有实例且可停止", w._tick_timer.isActive())
        check("更新检查退出标志存在", hasattr(w, "_update_stop"))
        check("快捷键 GUI 线程桥存在", hasattr(w._ui_bridge, "hotkeyCall"))
        check("托盘不可用兜底入口存在", hasattr(w, "_minimize_to_tray"))
        check("设置页版本与常量一致",
              w.settings_page.version_label.text() == f"v{APP_VERSION}")
        check("五个页面齐全", w.stackedWidget.count() == 5)

        # ── 应用内升级流程：全用桩，不联网、不弹模态对话框 ──
        from core.updater import ReleaseInfo
        from gui.update_dialog import UPGRADE
        from qfluentwidgets import InfoBar

        newer = ReleaseInfo(
            version="1.3.0", tag="v1.3.0", name="v1.3.0", body="修复若干问题",
            page_url="https://example.com/releases",
            setup_name="FunctionMouse-Setup-v1.3.0.exe",
            setup_url="https://example.com/setup.exe", setup_size=1024,
            sha256="a" * 64,
        )
        with mock.patch.object(w, "_start_upgrade") as starter, \
             mock.patch("gui.main_window.UpdateDialog.exec", return_value=UPGRADE):
            w._on_update_found(newer, silent=False)
            check("手动检查点立即升级会进入下载", starter.called)

        w._on_update_found(newer, silent=True)
        app.processEvents()
        check("自动检查给出可点击升级提示条", len(w.findChildren(InfoBar)) >= 1)
        # 「发现新版」入口是持久的；验证它存在后清掉，让下面的手动检查走
        # 真实的（桩）联网路径，而不是直接重开升级确认框。
        check("设置页保留新版本入口", w.settings_page.has_update_hint())
        w.settings_page.clear_update_hint()
        w._upgrade_info = None

        results = []
        w._ui_bridge.updateResult.connect(lambda *args: results.append(args))
        with mock.patch("core.updater.fetch_latest_release",
                        return_value=ReleaseInfo(
                            version=APP_VERSION, tag="v" + APP_VERSION,
                            name="", body="", page_url="")):
            w._check_update(silent=False)
            w._update_thread.join(3)
            app.processEvents()
        check("已是最新时给出明确提示", any("已是最新" in r[2] for r in results))

        w._update_stop.set()
        w._tick_timer.stop()
        w._cursor_timer.stop()


def test_installer_sanitize():
    """打包源里的运行时数据必须被移出，否则覆盖升级会重置 / 删除用户配置。"""
    import build_installer

    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "staging_test"
        app = stage / "FunctionMouse"
        app.mkdir(parents=True)
        (app / "FunctionMouse.exe").write_bytes(b"EXE")
        (app / "config.json").write_text('{"user": 1}', encoding="utf-8")
        (app / "config.json.broken").write_text("{}", encoding="utf-8")
        for folder in ("templates", "records", "models"):
            (app / folder).mkdir()
        (app / "templates" / "t.png").write_bytes(b"T")

        build_installer.sanitize_app_dir(app)

        check("清理后程序本体仍在", (app / "FunctionMouse.exe").is_file())
        for name in ("config.json", "config.json.broken", "templates",
                     "records", "models"):
            check(f"运行时数据已移出打包源 {name}", not (app / name).exists())
        parked = list((stage / "_runtime_leftovers").glob("*"))
        check("被移出的数据可恢复", len(parked) == 5, f"{len(parked)} 项")
        build_installer.sanitize_app_dir(app)
        check("重复清理幂等", (app / "FunctionMouse.exe").is_file())


class _FakeResponse:
    """模拟 urllib 响应：支持无参 read（API）与分块 read（下载）。"""

    def __init__(self, payload: bytes, headers=None):
        self._payload = payload
        # 显式传 {} 表示 chunked / 无 Content-Length，不能回落到默认值
        self.headers = (headers if headers is not None
                        else {"Content-Length": str(len(payload))})
        self._pos = 0

    def read(self, size=-1):
        if size is None or size < 0:
            size = len(self._payload)
        chunk = self._payload[self._pos:self._pos + size]
        self._pos += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _release_json(assets, body="## 更新说明"):
    return json.dumps({
        "tag_name": "v1.3.0", "name": "v1.3.0", "body": body,
        "html_url": "https://github.com/x/releases/tag/v1.3.0",
        "assets": assets,
    }).encode("utf-8")


def test_updater():
    """应用内升级逻辑：全程用桩，不联网、不下载、不启动任何安装程序。"""
    import threading
    from core import updater

    check("updater 版本补齐", updater.version_tuple("1.2") == (1, 2, 0, 0))
    check("updater 新版判断",
          updater.is_newer("1.3", "1.2") and not updater.is_newer("1.2", "1.2"))

    def _fetch(payload):
        # 不让单元测试依赖本机 GitHub 登录状态
        with mock.patch.object(updater, "auth_headers",
                               return_value={"User-Agent": "test"}):
            return updater.fetch_latest_release(
                opener=lambda req, timeout: _FakeResponse(payload))

    sha_notes = "a" * 64
    setup_asset = {
        "name": "FunctionMouse-Setup-v1.3.0.exe",
        "browser_download_url": "https://x/FunctionMouse-Setup-v1.3.0.exe",
        "size": 123456,
        "id": 728455389,
        "digest": "sha256:" + "b" * 64,
    }
    payload = _release_json(
        [setup_asset, {"name": "FunctionMouse-v1.3.0-win64.zip", "size": 999}],
        body=f"## 说明\n{sha_notes}  FunctionMouse-Setup-v1.3.0.exe",
    )
    info = _fetch(payload)
    check("解析版本号", info.version == "1.3.0")
    check("解析资产 id 供私有下载", info.setup_asset_id == 728455389)
    check("只挑一键安装包资产",
          info.setup_name == "FunctionMouse-Setup-v1.3.0.exe")
    check("优先用 API digest", info.sha256 == "b" * 64)
    check("解析资产大小", info.setup_size == 123456)
    check("发布页地址", info.page_url.endswith("v1.3.0"))
    check("有无安装包标记", info.has_installer)

    asset_no_digest = dict(setup_asset)
    del asset_no_digest["digest"]
    info2 = _fetch(_release_json(
        [asset_no_digest],
        body=f"{sha_notes}  FunctionMouse-Setup-v1.3.0.exe"))
    check("digest 缺失时从发布说明取校验值", info2.sha256 == sha_notes)

    info3 = _fetch(_release_json(
        [{"name": "FunctionMouse-v1.3.0-win64.zip"}]))
    check("没有安装包时不报错", not info3.has_installer)

    data = b"ABCDEF" * 1000
    opener = lambda req, timeout: _FakeResponse(
        data, {"Content-Length": str(len(data))})

    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "setup.exe"
        progress = []
        updater.download_file(
            "https://x/setup.exe", dest,
            progress_cb=lambda done, total: progress.append((done, total)),
            chunk_size=1000, opener=opener)
        check("下载内容完整", dest.read_bytes() == data)
        check("下载进度回调", len(progress) >= 2 and progress[-1][0] == len(data))
        check("不残留 .part", not list(Path(tmp).glob("*.part*")))

        cancel = threading.Event()
        cancel.set()
        cancelled_dest = Path(tmp) / "cancelled.exe"
        try:
            updater.download_file("https://x/setup.exe", cancelled_dest,
                                  cancel=cancel, chunk_size=1000, opener=opener)
            cancelled = False
        except updater.UpdateCancelled:
            cancelled = True
        check("取消下载抛 UpdateCancelled", cancelled)
        check("取消不残留文件",
              not cancelled_dest.exists()
              and not list(Path(tmp).glob("*.part*")))

        digest = updater.file_sha256(dest)
        check("校验正确哈希", updater.verify_download(dest, digest) is True)
        check("校验错误哈希", updater.verify_download(dest, "0" * 64) is False)
        check("无校验值时跳过", updater.verify_download(dest, "") is None)

        try:
            bad = updater.ReleaseInfo(
                version="1.3.0", tag="v1.3.0", name="", body="", page_url="",
                setup_name="../../evil.exe", setup_url="x")
            updater.safe_download_path(bad)
            rejected = False
        except updater.UpdateError:
            rejected = True
        check("拒绝路径穿越文件名", rejected)

        updater.queue_install(dest)
        check("待安装队列可读一次", updater.consume_pending_install() == str(dest))
        check("待安装队列只消费一次", updater.consume_pending_install() is None)

        with mock.patch.object(updater.subprocess, "Popen") as popen:
            updater.launch_installer(dest, restart=True)
            args = popen.call_args[0][0]
            check("静默安装参数",
                  "/VERYSILENT" in args and "/NORESTART" in args)
            check("升级后自动重启参数", "/RESTARTAPP=1" in args)
            check("安装包脱离父进程",
                  sys.platform != "win32"
                  or popen.call_args[1].get("creationflags", 0) != 0)
        try:
            updater.launch_installer(Path(tmp) / "missing.exe")
            no_file = False
        except updater.UpdateError:
            no_file = True
        check("安装包不存在时拒绝启动", no_file)

    # ── 私有仓库：本机凭据 + 带认证的资产下载端点 ──
    import urllib.error

    with mock.patch.dict("os.environ", {"GITHUB_TOKEN": "env-token"}):
        check("环境变量凭据优先",
              updater.github_token(refresh=True) == "env-token")
        headers = updater.download_headers()
        check("下载头带 Bearer 认证",
              headers.get("Authorization") == "Bearer env-token")
        check("下载头指定二进制",
              headers.get("Accept") == "application/octet-stream")
        check("私有仓库走 API 资产端点",
              updater.installer_url(info)
              == updater.ASSET_API.format(id=info.setup_asset_id))
    with mock.patch.object(updater, "github_token", return_value=""):
        check("无凭据时退回浏览器下载地址",
              updater.installer_url(info) == info.setup_url)

    def not_found(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)

    with mock.patch.object(updater, "auth_headers",
                           return_value={"User-Agent": "test"}):
        try:
            updater.fetch_latest_release(opener=not_found)
            hint = ""
        except updater.UpdateError as exc:
            hint = str(exc)
    check("私有仓库 404 给出配置指引",
          "私有" in hint and "GITHUB_TOKEN" in hint)

    calls = {"n": 0}

    def flaky(req, timeout):
        calls["n"] += 1
        if calls["n"] == 1:
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)
        return _FakeResponse(payload)

    with mock.patch.object(updater, "auth_headers",
                           return_value={"User-Agent": "test",
                                         "Authorization": "Bearer old"}), \
         mock.patch.object(updater, "github_token", return_value="new"):
        info4 = updater.fetch_latest_release(opener=flaky)
    check("凭据过期自动刷新重试", calls["n"] == 2 and info4.version == "1.3.0")

    with tempfile.TemporaryDirectory() as tmp2:
        captured = []

        def cap_opener(req, timeout):
            captured.append(req)
            return _FakeResponse(b"xyz", {"Content-Length": "3"})

        dest3 = Path(tmp2) / "auth.bin"
        updater.download_file("https://x/asset", dest3,
                              headers={"Authorization": "Bearer t"},
                              opener=cap_opener)
        check("下载请求带上认证头",
              captured[0].get_header("Authorization") == "Bearer t")

    updater._token_cache = None


def test_update_dialogs():
    """升级对话框：只构造并驱动状态，不 exec()、不弹窗阻塞。"""
    import threading
    from PySide6.QtWidgets import QApplication, QLabel
    from gui.theme import apply_theme
    from gui.update_dialog import UpdateDialog, DownloadDialog
    from core.updater import ReleaseInfo

    app = QApplication.instance() or QApplication([])
    apply_theme(app)

    info = ReleaseInfo(
        version="1.3.0", tag="v1.3.0", name="v1.3.0",
        body="## 更新\n- 修复若干问题\n- 优化界面",
        page_url="https://github.com/x/releases/tag/v1.3.0",
        setup_name="FunctionMouse-Setup-v1.3.0.exe",
        setup_url="https://x/setup.exe", setup_size=118 * 1024 * 1024,
        sha256="a" * 64,
    )
    dlg = UpdateDialog(info, "1.2.0")
    texts = [lbl.text() for lbl in dlg.findChildren(QLabel)]
    check("升级对话框显示新版本号", any("v1.3.0" in t for t in texts))
    check("升级对话框显示更新摘要", any("修复若干问题" in t for t in texts))
    check("升级对话框有立即升级按钮", dlg.upgrade_btn.text() == "立即升级")
    dlg.close()

    cancel = threading.Event()
    down = DownloadDialog(info, cancel)
    down.set_progress(25 * 1024 * 1024, 100 * 1024 * 1024)
    check("下载进度显示 25%", down.progress.value() == 25)
    down.set_done(Path("C:/tmp/fake-setup.exe"), True)
    check("下载完成后记录安装包路径", down.installer_path is not None)
    check("下载完成后按钮变为安装", down.primary_btn.text() == "立即安装并重启")
    check("校验通过有明确文案", "校验通过" in down.status.text())
    down.close()

    down2 = DownloadDialog(info, cancel)
    down2.show_error("网络连接中断")
    check("下载失败显示错误", "网络连接中断" in down2.status.text())
    check("下载失败按钮变为关闭", down2.primary_btn.text() == "关闭")
    down2.close()


def test_v130_fixes():
    """v1.3.0 复检修复：下载完整性、数据保护、升级退出与构建防护。"""
    import http.client
    import urllib.error
    from core import updater, config as cfg_mod, recorder as rec_mod

    # ── 版本号：预发布不能被当成正式新版 ──
    check("预发布版本不误报升级",
          not updater.is_newer("1.3.0-beta.1", "1.3.0")
          and updater.is_newer("1.3.0", "1.3.0-beta.1"))
    check("第四段修订号参与比较", updater.is_newer("1.2.0.1", "1.2.0"))

    err = urllib.error.HTTPError(
        "u", 403, "Forbidden", {"X-RateLimit-Remaining": "0"}, None)
    check("匿名限流不误报凭据无效",
          "请求次数已用完" in updater._http_error(err, False))

    with mock.patch.object(updater, "auth_headers",
                           return_value={"User-Agent": "test"}):
        def broken_read(req, timeout):
            raise http.client.IncompleteRead(b"{}")

        try:
            updater.fetch_latest_release(opener=broken_read)
            friendly = ""
        except updater.UpdateError as exc:
            friendly = str(exc)
        except Exception as exc:
            friendly = f"raw:{exc}"
    check("响应体截断给出友好提示", friendly.startswith("无法连接更新服务器"))

    # ── 下载：截断 / 哈希 / 分块进度 / 唯一 part ──
    payload = b"REAL-INSTALLER" * 100
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        dest = base / "FunctionMouse-Setup-v1.3.0.exe"
        truncated = lambda req, timeout: _FakeResponse(
            b"ABC", {"Content-Length": "9999"})
        try:
            updater.download_file("https://x/s.exe", dest, opener=truncated)
            rejected = False
        except updater.UpdateError:
            rejected = True
        check("Content-Length 不符时拒绝半截安装包",
              rejected and not dest.exists())
        check("下载失败不残留任何 .part", not list(base.glob("*.part*")))

        good = lambda req, timeout: _FakeResponse(payload)
        try:
            updater.download_file("https://x/s.exe", dest, opener=good,
                                  expected_sha256="0" * 64)
            hash_rejected = False
        except updater.UpdateError:
            hash_rejected = True
        check("哈希不符时不会生成正式安装包",
              hash_rejected and not dest.exists())

        chunked = lambda req, timeout: _FakeResponse(payload, {})
        progress = []
        dest2 = base / "FunctionMouse-Setup-v1.3.1.exe"
        updater.download_file("https://x/s.exe", dest2, opener=chunked,
                              expected_size=len(payload),
                              progress_cb=lambda d, t: progress.append((d, t)))
        check("私有仓库分块传输也有百分比进度",
              bool(progress) and progress[-1][1] == len(payload))

        dest3 = base / "FunctionMouse-Setup-v1.3.2.exe"
        try:
            updater.download_file("https://x/s.exe", dest3, opener=chunked,
                                  expected_size=999999)
            size_rejected = False
        except updater.UpdateError:
            size_rejected = True
        check("分块传输大小不符也拒绝", size_rejected and not dest3.exists())

        # 旧包清理：只保留刚校验通过的当前版本
        keep = base / "FunctionMouse-Setup-v1.4.0.exe"
        keep.write_bytes(b"new", )
        old = base / "FunctionMouse-Setup-v1.2.0.exe"
        old.write_bytes(b"old")
        part = base / ".FunctionMouse-Setup-v1.3.0.exe.1.part"
        part.write_bytes(b"x")
        updater.cleanup_old_installers(keep)
        check("升级成功后清掉旧包与残留",
              keep.exists() and not old.exists() and not part.exists())

        fake_setup = base / "FunctionMouse-Setup-v1.5.0.exe"
        fake_setup.write_bytes(b"EXE")
        with mock.patch.object(updater.subprocess, "Popen") as popen:
            updater.launch_installer(fake_setup, restart=True, minimized=True)
            args = popen.call_args[0][0]
            check("最小化升级会传重启参数", "/RESTARTARGS=--minimized" in args)
            check("静默安装带日志便于排查",
                  any(a.startswith("/LOG=") for a in args))

    # ── 配置：逐元素过滤 / 损坏备份 / 写盘保护 / 目录迁移 ──
    check("单条坏数据不丢全部识别任务",
          Config._coerce([{"id": "a"}, None, "bad"], []) == [{"id": "a"}])

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        broken = base / "config.json"
        broken.write_text("{ broken", encoding="utf-8")
        with mock.patch.object(cfg_mod, "CONFIG_PATH", broken), \
             mock.patch.object(cfg_mod, "TEMPLATES_DIR", base / "templates"), \
             mock.patch.object(cfg_mod, "RECORDS_DIR", base / "records"):
            c = Config()
            check("损坏配置有唯一时间戳备份",
                  len(list(base.glob("config.json.broken.*"))) == 1)
            check("损坏配置原件仍保留", broken.is_file())
            c.save()
            check("写盘前另存损坏原件",
                  len(list(base.glob("config.json.replaced.*"))) == 1)
            check("新配置可正常读取",
                  json.loads(broken.read_text(encoding="utf-8")).get("hk_clicker") == "F6")

    with tempfile.TemporaryDirectory() as tmp:
        old = Path(tmp) / "old"
        new = Path(tmp) / "new"
        old.mkdir()
        (old / "config.json").write_text('{"a":1}', encoding="utf-8")
        (old / "templates").mkdir()
        (old / "templates" / "t.png").write_bytes(b"T")
        cfg_mod._migrate_legacy_data(old, new)
        check("只读目录回退时迁移旧配置",
              (new / "config.json").is_file()
              and (new / "templates" / "t.png").is_file())

    # ── 录像 / 键盘：数据丢失与按键卡住 ──
    check("inf 坐标不会让整份录像加载失败",
          _parse_event({"event_type": "move", "timestamp": 1.0,
                        "x": float("inf"), "y": 1e400}) is not None)
    r = Recorder()
    r._events = [InputEvent(event_type="move", timestamp=0.0,
                            button="", x=1, y=2, key="", action="")]
    check("已有录像时拒绝静默清空",
          r.start_record() is False and len(r._events) == 1)
    with mock.patch.object(rec_mod.threading, "Thread"):
        ok = r.start_record(overwrite=True)
    check("明确授权后仍可重新录制", ok is True)

    key_src = (ROOT / "core" / "keyboard_emulator.py").read_text(encoding="utf-8")
    check("键盘线程 finally 无条件释放按键",
          "            self._release_pressed()\n"
          "            if run_id is None or run_id == self._run_id:" in key_src)

    # ── 安装包 / 主窗口 / 构建链 ──
    iss = (ROOT / "installer.iss").read_text(encoding="utf-8-sig")
    check("升级安装等待旧进程退出", "InitializeSetup" in iss and "Sleep(3000)" in iss)
    check("升级重启保持最小化启动方式", "RESTARTARGS" in iss)
    check("自动重启失败会写日志", "ErrorCode" in iss and "Log(" in iss)
    check("安装排除日志与缓存", "*.log" in iss and "*.pyc" in iss)

    main_src = (ROOT / "main.py").read_text(encoding="utf-8")
    check("升级重启传入当前启动方式", "minimized=start_minimized" in main_src)

    win_src = (ROOT / "gui" / "main_window.py").read_text(encoding="utf-8")
    check("自动检查定时器持有实例", "_auto_check_timer" in win_src)
    check("升级有 generation 隔离", "_upgrade_generation" in win_src)
    check("退出流程保证结束事件循环",
          "finally:" in win_src and "QApplication.quit()" in win_src)
    check("提示条按钮不再裁切文字", "setFixedHeight(34)" in win_src)
    check("开始录制前确认清空",
          "_confirm_action" in win_src and "overwrite=True" in win_src)
    check("空录像不覆盖已有文件", "operation_count == 0" in win_src)

    settings_src = (ROOT / "gui" / "settings_page.py").read_text(encoding="utf-8")
    check("设置页有持久新版本入口",
          "def set_update_hint" in settings_src
          and "def has_update_hint" in settings_src)

    build_src = (ROOT / "build_installer.py").read_text(encoding="utf-8")
    check("只复用完整构建目录", "COMPLETE_MARKER" in build_src)
    check("编译失败不留下旧安装包", "old_setup.unlink()" in build_src)
    check("配置备份通配符清理",
          "CONFIG_PATTERNS" in build_src and "config.json.*" in build_src)

    upd_src = (ROOT / "core" / "updater.py").read_text(encoding="utf-8")
    check("SHA256 在原子替换前校验",
          "expected_sha256" in upd_src and "os.replace(part, dest)" in upd_src)
    check("下载临时文件唯一", "get_ident()" in upd_src)
    check("API 请求也剥离重定向认证", "opener or _safe_opener()" in upd_src)
    check("升级成功清理旧包", "cleanup_old_installers" in upd_src)
    check("403 限流有专门提示", "X-RateLimit-Remaining" in upd_src)


def main():
    for fn in (test_version_and_coerce, test_readonly_install_dir, test_recorder,
               test_clicker_hold, test_keyboard_stop, test_installer_sanitize,
               test_updater, test_update_dialogs, test_gui_smoke,
               test_v130_fixes):
        try:
            fn()
        except Exception as exc:
            check(f"{fn.__name__} 执行", False, f"{type(exc).__name__}: {exc}")

    print("v1.3.0 回归测试")
    print("=" * 56)
    failed = 0
    for name, ok, detail in _results:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
        failed += 0 if ok else 1
    print("=" * 56)
    print(f"结果：{len(_results) - failed} 通过，{failed} 失败")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
