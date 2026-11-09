#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文字识别模型管理。

只做三件事，避免把模型下载/校验逻辑散落在界面里：
- 检测：RapidOCR 自带目录 / 本程序 models/ocr 下是否已有可用模型；
- 下载：从 RapidOCR 官方 ModelScope 地址下载推荐的 PP-OCR 模型；
- 导入：把本地已有的 ONNX 模型复制到程序目录并校验可用性。
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import shutil
import urllib.request
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

from core.config import APP_ROOT

PROJECT_ROOT = APP_ROOT
MODELS_DIR = PROJECT_ROOT / "models" / "ocr"

# 方向分类模型（判断文字是否倒置），所有 PP-OCR 组合共用，约 0.6 MB。
CLS_FILE = "ch_ppocr_mobile_v2.0_cls_mobile.onnx"
CLS_URL = (
    "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/"
    "onnx/PP-OCRv4/cls/ch_ppocr_mobile_v2.0_cls_mobile.onnx"
)
CLS_SHA256 = "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c"
CLS_SIZE = 585_532

DOWNLOAD_CHUNK = 256 * 1024
DOWNLOAD_TIMEOUT = 60
USER_AGENT = "FunctionMouse/1.0 (+https://github.com/RapidAI/RapidOCR)"

ProgressCallback = Callable[[int, int, str], None]


class DownloadCancelled(Exception):
    """用户取消下载。"""


@dataclass(frozen=True)
class OCRModelPreset:
    id: str
    name: str
    desc: str
    det_file: str
    det_url: str
    det_sha256: str
    det_size: int
    rec_file: str
    rec_url: str
    rec_sha256: str
    rec_size: int
    cls_file: str = ""
    cls_url: str = ""
    cls_sha256: str = ""
    cls_size: int = 0

    @property
    def total_size(self) -> int:
        return int(self.det_size) + int(self.rec_size) + int(self.cls_size)

    @property
    def files(self):
        items = [
            (self.det_file, self.det_url, self.det_sha256, self.det_size),
            (self.rec_file, self.rec_url, self.rec_sha256, self.rec_size),
        ]
        if self.cls_file:
            items.append((self.cls_file, self.cls_url, self.cls_sha256, self.cls_size))
        return tuple(items)


# 只保留 3 个最推荐的组合：默认小模型、老电脑轻量版、高精度版。
PRESETS = (
    OCRModelPreset(
        id="ppocr-v6-small",
        name="PP-OCRv6 小模型（推荐）",
        desc="中 / 英 / 日等 50+ 语言，约 31 MB，速度与精度均衡",
        det_file="PP-OCRv6_det_small.onnx",
        det_url=(
            "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/"
            "onnx/PP-OCRv6/det/PP-OCRv6_det_small.onnx"
        ),
        det_sha256="090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f",
        det_size=9_929_594,
        rec_file="PP-OCRv6_rec_small.onnx",
        rec_url=(
            "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/"
            "onnx/PP-OCRv6/rec/PP-OCRv6_rec_small.onnx"
        ),
        rec_sha256="6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884",
        rec_size=21_234_383,
        cls_file=CLS_FILE,
        cls_url=CLS_URL,
        cls_sha256=CLS_SHA256,
        cls_size=CLS_SIZE,
    ),
    OCRModelPreset(
        id="ppocr-v5-mobile",
        name="PP-OCRv5 移动版（轻量）",
        desc="中 / 英，约 21 MB，老电脑或低配机器更快",
        det_file="ch_PP-OCRv5_det_mobile.onnx",
        det_url=(
            "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/"
            "onnx/PP-OCRv5/det/ch_PP-OCRv5_det_mobile.onnx"
        ),
        det_sha256="4d97c44a20d30a81aad087d6a396b08f786c4635742afc391f6621f5c6ae78ae",
        det_size=4_819_576,
        rec_file="ch_PP-OCRv5_rec_mobile.onnx",
        rec_url=(
            "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/"
            "onnx/PP-OCRv5/rec/ch_PP-OCRv5_rec_mobile.onnx"
        ),
        rec_sha256="5825fc7ebf84ae7a412be049820b4d86d77620f204a041697b0494669b1742c5",
        rec_size=16_631_306,
        cls_file=CLS_FILE,
        cls_url=CLS_URL,
        cls_sha256=CLS_SHA256,
        cls_size=CLS_SIZE,
    ),
    OCRModelPreset(
        id="ppocr-v6-medium",
        name="PP-OCRv6 中模型（高精度）",
        desc="中 / 英 / 日等 50+ 语言，约 139 MB，小字和复杂背景更准",
        det_file="PP-OCRv6_det_medium.onnx",
        det_url=(
            "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/"
            "onnx/PP-OCRv6/det/PP-OCRv6_det_medium.onnx"
        ),
        det_sha256="92078b7355007ccfffcd4c8cd441a3afd4538904d06881b29a155e1e679907c2",
        det_size=62_119_454,
        rec_file="PP-OCRv6_rec_medium.onnx",
        rec_url=(
            "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/"
            "onnx/PP-OCRv6/rec/PP-OCRv6_rec_medium.onnx"
        ),
        rec_sha256="eef444829dbbe18d7fea59a3f6eb75647518d2b3a9568d27c92e42940204894b",
        rec_size=76_629_984,
        cls_file=CLS_FILE,
        cls_url=CLS_URL,
        cls_sha256=CLS_SHA256,
        cls_size=CLS_SIZE,
    ),
)

PRESET_BY_ID = {preset.id: preset for preset in PRESETS}

# “自动”模式实际使用的 RapidOCR 默认模型组合（PP-OCRv6 小模型 + 分类模型）。
# 它不在上面的推荐列表里，但可以在设置页检测 / 下载，保证离线也能用。
DEFAULT_PRESET = replace(
    PRESETS[0],
    id="rapidocr-default",
    name="RapidOCR 默认模型（自动）",
    desc="RapidOCR 自带的 PP-OCRv6 小模型组合，约 31 MB，适合大多数人",
)


@dataclass(frozen=True)
class OCRModelStatus:
    """一个预设模型的检测结果。"""

    installed: bool
    location: Optional[Path] = None
    det_path: Optional[Path] = None
    rec_path: Optional[Path] = None
    cls_path: Optional[Path] = None
    reason: str = ""

    @property
    def total_size(self) -> int:
        total = 0
        for path in (self.det_path, self.rec_path, self.cls_path):
            try:
                if path and path.is_file():
                    total += path.stat().st_size
            except OSError:
                pass
        return total


@dataclass(frozen=True)
class CustomModel:
    det_path: Path
    rec_path: Path
    directory: Path


def human_size(size: int) -> str:
    try:
        size = int(size)
    except (TypeError, ValueError):
        return "0 B"
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / 1024 / 1024:.1f} MB"


def _rapidocr_models_dir() -> Optional[Path]:
    """RapidOCR 自带的模型目录；未安装时返回 None。"""
    try:
        import rapidocr

        package_dir = Path(rapidocr.__file__).resolve().parent
    except Exception:
        return None
    candidate = package_dir / "models"
    return candidate if candidate.is_dir() else None


def model_search_dirs(extra_dirs: Optional[Iterable[os.PathLike]] = None):
    """返回所有可能存放模型的目录，顺序即优先级。"""
    dirs = [Path(MODELS_DIR)]
    rapidocr_dir = _rapidocr_models_dir()
    if rapidocr_dir is not None:
        dirs.append(rapidocr_dir)
    for item in extra_dirs or ():
        if item:
            dirs.append(Path(item))
    seen = set()
    result = []
    for directory in dirs:
        try:
            key = str(directory.resolve())
        except OSError:
            key = str(directory)
        if key in seen:
            continue
        seen.add(key)
        result.append(directory)
    return result


def _file_matches(path: Optional[Path], expected_size: int = 0,
                  expected_sha256: str = "") -> bool:
    """复用已有模型前的检查。

    只比文件大小不够：下载中断后被外部恢复、手工放错模型时，大小可能恰好
    相同但内容是坏的，跳过下载会让 OCR 初始化失败或输出乱码。下载路径会
    额外传 SHA256；界面上的「是否已安装」检测为避免每次算 100MB+ 哈希，
    仍只查存在性与大小。
    """
    if path is None:
        return False
    try:
        if not path.is_file() or path.stat().st_size <= 0:
            return False
        if expected_size > 0 and path.stat().st_size != int(expected_size):
            return False
        if expected_sha256 and _sha256(path).lower() != str(expected_sha256).lower():
            return False
        return True
    except (OSError, ValueError):
        return False


def locate_preset(
    preset: OCRModelPreset,
    extra_dirs: Optional[Iterable[os.PathLike]] = None,
) -> OCRModelStatus:
    """按“本程序目录 -> RapidOCR 默认目录 -> 额外目录”的顺序查找模型。

    检测 / 识别模型必须完整；方向分类模型（cls）可选，缺失时 RapidOCR
    会自动补下载，不影响识别。
    """
    partial_location = None
    partial_reason = ""

    for directory in model_search_dirs(extra_dirs):
        for base in (directory / preset.id, directory):
            det = base / preset.det_file
            rec = base / preset.rec_file
            if not det.is_file() and not rec.is_file():
                continue

            det_ok = _file_matches(det, preset.det_size)
            rec_ok = _file_matches(rec, preset.rec_size)
            if det_ok and rec_ok:
                cls = base / preset.cls_file if preset.cls_file else None
                cls_path = (
                    cls
                    if cls is not None and _file_matches(cls, preset.cls_size)
                    else None
                )
                return OCRModelStatus(
                    installed=True,
                    location=base,
                    det_path=det,
                    rec_path=rec,
                    cls_path=cls_path,
                )

            if partial_location is None:
                partial_location = base
                required = [
                    (det, preset.det_size, "检测模型"),
                    (rec, preset.rec_size, "识别模型"),
                ]
                for path, expected, label in required:
                    if not path.is_file():
                        partial_reason = f"缺少{label}"
                        break
                    if not _file_matches(path, expected):
                        partial_reason = f"{label}文件不完整"
                        break
                else:
                    partial_reason = "模型文件不完整"

    return OCRModelStatus(
        installed=False,
        location=partial_location,
        reason=partial_reason,
    )


def detect_presets(extra_dirs: Optional[Iterable[os.PathLike]] = None):
    return {preset.id: locate_preset(preset, extra_dirs) for preset in PRESETS}


def _absolute(path: os.PathLike | str) -> Path:
    path = Path(str(path)).expanduser()
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


def to_config_path(path: os.PathLike | str) -> str:
    """程序目录内的模型用相对路径保存，整个文件夹搬家后仍然可用。"""
    path = Path(path)
    try:
        return path.resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
    except (OSError, ValueError):
        return str(path)


def resolve_model(
    selection: str = "auto",
    det_path: Optional[os.PathLike | str] = None,
    rec_path: Optional[os.PathLike | str] = None,
) -> Optional[dict]:
    """把配置里的选择解析成实际模型路径。

    - auto：优先使用本程序下载的默认模型；使用 RapidOCR 自带模型时返回 None，
      交给 RapidOCR 自己处理；
    - 推荐模型 / custom：返回检测、识别（以及可用的方向分类）模型路径。
    """
    selection = str(selection or "auto").strip()
    if selection in ("", "auto"):
        status = locate_preset(DEFAULT_PRESET)
        if not status.installed or status.location is None:
            return None
        try:
            status.location.resolve().relative_to(Path(MODELS_DIR).resolve())
        except (OSError, ValueError):
            # 模型在 RapidOCR 自己目录里，不需要显式传路径。
            return None
        return {
            "id": DEFAULT_PRESET.id,
            "label": DEFAULT_PRESET.name,
            "det": status.det_path,
            "rec": status.rec_path,
            "cls": status.cls_path,
        }

    if selection == "custom":
        det = _absolute(det_path) if det_path else None
        rec = _absolute(rec_path) if rec_path else None
        if _file_matches(det) and _file_matches(rec):
            return {
                "id": "custom",
                "label": "自定义模型",
                "det": det,
                "rec": rec,
                "cls": None,
            }
        return None

    preset = PRESET_BY_ID.get(selection)
    if preset is None:
        return None
    status = locate_preset(preset)
    if not status.installed:
        return None
    return {
        "id": preset.id,
        "label": preset.name,
        "det": status.det_path,
        "rec": status.rec_path,
        "cls": status.cls_path,
    }


def build_rapidocr_params(model: dict) -> dict:
    """生成 RapidOCR 3.x 的 params 覆盖项（检测 / 方向分类 / 识别模型）。"""
    params = {"Global.log_level": "warning"}
    if model.get("det"):
        params["Det.model_path"] = str(model["det"])
    if model.get("cls"):
        params["Cls.model_path"] = str(model["cls"])
    if model.get("rec"):
        params["Rec.model_path"] = str(model["rec"])
    return params


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def engine_status():
    """返回 (RapidOCR 是否可用, EasyOCR 是否可用)。只检查安装，不加载模型。"""
    rapidocr = _has_module("rapidocr") or _has_module("rapidocr_onnxruntime")
    easyocr = _has_module("easyocr")
    return rapidocr, easyocr


def describe_model_selection(
    selection: str = "auto",
    det_path: Optional[os.PathLike | str] = None,
    rec_path: Optional[os.PathLike | str] = None,
) -> str:
    """给界面 / 日志用的模型状态说明。"""
    selection = str(selection or "auto").strip()
    if selection in ("", "auto"):
        return DEFAULT_PRESET.name
    if selection == "custom":
        return "自定义模型"
    preset = PRESET_BY_ID.get(selection)
    return preset.name if preset is not None else selection


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download_file(
    url: str,
    dest: Path,
    expected_size: int = 0,
    expected_sha256: str = "",
    stop_event=None,
    progress: Optional[Callable[[int, int], None]] = None,
) -> None:
    """下载到 .part 文件，校验大小和 SHA256 后再原子替换。"""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})

    try:
        with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT) as response:
            header_size = response.headers.get("Content-Length")
            total = int(header_size) if header_size and str(header_size).isdigit() else 0
            total = expected_size or total
            done = 0
            with open(tmp, "wb") as fh:
                while True:
                    if stop_event is not None and stop_event.is_set():
                        raise DownloadCancelled("下载已取消")
                    chunk = response.read(DOWNLOAD_CHUNK)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    if progress is not None:
                        progress(done, total)

        actual_size = tmp.stat().st_size
        if expected_size and actual_size != int(expected_size):
            raise ValueError(
                f"文件大小校验失败（期望 {expected_size} 字节，实际 {actual_size} 字节）"
            )
        if expected_sha256:
            actual_sha = _sha256(tmp)
            if actual_sha.lower() != str(expected_sha256).lower():
                raise ValueError("文件 SHA256 校验失败，下载内容可能已损坏")
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def download_preset(
    preset: OCRModelPreset,
    target_dir: Optional[os.PathLike | str] = None,
    progress: Optional[ProgressCallback] = None,
    stop_event=None,
) -> Path:
    """下载一个预设的检测 + 识别模型，返回模型目录。"""
    if stop_event is not None and stop_event.is_set():
        raise DownloadCancelled("下载已取消")

    root = Path(target_dir) if target_dir else Path(MODELS_DIR)
    folder = root / preset.id
    folder.mkdir(parents=True, exist_ok=True)

    total = preset.total_size
    overall = 0
    try:
        for filename, url, sha, size in preset.files:
            if stop_event is not None and stop_event.is_set():
                raise DownloadCancelled("下载已取消")
            dest = folder / filename
            if _file_matches(dest, size, sha):
                overall += size
                if progress is not None:
                    progress(overall, total, f"{filename} 已存在")
                continue

            def _on_file_progress(done, file_total, _filename=filename, _base=overall):
                label = (
                    f"{_filename}  "
                    f"{done * 100 // file_total if file_total else 0}%"
                )
                if progress is not None:
                    progress(_base + done, total, label)

            _download_file(
                url,
                dest,
                expected_size=size,
                expected_sha256=sha,
                stop_event=stop_event,
                progress=_on_file_progress,
            )
            overall += size
            if progress is not None:
                progress(overall, total, f"{filename} 下载完成")
    except DownloadCancelled:
        # 取消时清掉本次新建的空目录，避免设置页误以为已经下载过；
        # 已下载完成的文件保留，下次可继续。
        try:
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
        except OSError:
            pass
        raise

    return folder


def _role_of(path: Path) -> str:
    name = path.name.lower()
    if "det" in name or "检测" in name:
        return "det"
    if "rec" in name or "识别" in name:
        return "rec"
    return ""


def classify_models(paths: Sequence[os.PathLike | str]):
    """从两个 ONNX 文件中判断哪个是检测模型、哪个是识别模型。"""
    paths = [Path(str(path)) for path in paths]
    if len(paths) != 2:
        raise ValueError("请选择 2 个 ONNX 文件：检测模型（det）+ 识别模型（rec）")

    det = [path for path in paths if _role_of(path) == "det"]
    rec = [path for path in paths if _role_of(path) == "rec"]
    if len(det) == 1 and len(rec) == 1:
        return det[0], rec[0]

    if not det and not rec:
        # 文件名看不出角色时按体积判断：PP-OCR 的检测模型通常更小。
        try:
            ordered = sorted(paths, key=lambda path: path.stat().st_size)
        except OSError as exc:
            raise ValueError(f"无法读取模型文件: {exc}") from exc
        return ordered[0], ordered[1]

    missing = "检测" if not det else "识别"
    raise ValueError(f"无法确定{missing}模型，请把文件名改成包含 det / rec 的形式")


def validate_onnx_file(path: os.PathLike | str) -> Path:
    """校验 ONNX 文件；onnxruntime 可用时顺便确认模型能加载。"""
    path = Path(str(path))
    if not path.is_file():
        raise ValueError(f"模型文件不存在: {path}")
    if path.suffix.lower() != ".onnx":
        raise ValueError(f"只支持 .onnx 模型: {path.name}")
    if path.stat().st_size < 1024:
        raise ValueError(f"模型文件过小，可能不完整: {path.name}")

    try:
        import onnxruntime as ort
    except ImportError:
        return path

    try:
        ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    except Exception as exc:
        raise ValueError(f"无法加载模型 {path.name}: {exc}") from exc
    return path


def import_model_files(
    paths: Sequence[os.PathLike | str],
    target_dir: Optional[os.PathLike | str] = None,
) -> CustomModel:
    """导入本地 ONNX 模型（复制到程序目录，避免原文件被移动后失效）。"""
    det, rec = classify_models(paths)
    validate_onnx_file(det)
    validate_onnx_file(rec)

    root = Path(target_dir) if target_dir else Path(MODELS_DIR)
    root.mkdir(parents=True, exist_ok=True)
    stem = datetime.now().strftime("custom_%Y%m%d_%H%M%S")
    folder = root / stem
    suffix = 1
    while folder.exists():
        folder = root / f"{stem}_{suffix}"
        suffix += 1
    folder.mkdir(parents=True)

    dest_det = folder / "det.onnx"
    dest_rec = folder / "rec.onnx"
    try:
        shutil.copy2(det, dest_det)
        shutil.copy2(rec, dest_rec)
    except Exception:
        # 复制失败不能留下只含半个模型的目录，否则会出现在“已安装”检测里
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return CustomModel(det_path=dest_det, rec_path=dest_rec, directory=folder)
