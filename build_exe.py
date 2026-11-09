#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把项目打包成免安装的 Windows 程序目录。

用法：
    python build_exe.py

输出：
    dist/FunctionMouse/FunctionMouse.exe

说明：
- 只打包 onnxruntime 版 OCR，排除 torch / paddle / easyocr / openvino 等
  体积很大的可选后端；
- OCR 模型文件不打包，用户可在程序里自动下载或手动导入；
- 只复制 RapidOCR 的 config.yaml / default_models.yaml 两个配置文件。
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> int:
    parser = argparse.ArgumentParser(description="打包 Function Mouse 免安装程序目录")
    parser.add_argument("--distpath", default=None,
                        help="PyInstaller 输出父目录（默认 dist），用于构建安装程序时使用独立暂存目录")
    args = parser.parse_args()

    try:
        import rapidocr
    except ImportError:
        print("未安装 RapidOCR，请先执行：pip install rapidocr onnxruntime")
        return 1

    rapid_dir = Path(rapidocr.__file__).resolve().parent
    for name in ("config.yaml", "default_models.yaml"):
        if not (rapid_dir / name).is_file():
            print(f"RapidOCR 缺少配置文件：{rapid_dir / name}")
            return 1

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        "FunctionMouse",
        "--icon",
        "assets/icons.ico",
        "--add-data",
        "assets;assets",
        "--add-data",
        f"{rapid_dir / 'config.yaml'};rapidocr",
        "--add-data",
        f"{rapid_dir / 'default_models.yaml'};rapidocr",
        "--hidden-import",
        "rapidocr",
        "--hidden-import",
        "onnxruntime",
        "--collect-binaries",
        "onnxruntime",
    ]

    # 可选 OCR 后端和开发依赖体积很大，全部排除。
    for module in (
        "easyocr",
        "torch",
        "torchvision",
        "paddle",
        "paddlepaddle",
        "openvino",
        "tensorrt",
        "scipy",
        "numba",
        "llvmlite",
        "tkinter",
        "matplotlib",
        "pytest",
    ):
        cmd.extend(["--exclude-module", module])

    if args.distpath:
        cmd.extend(["--distpath", str(Path(args.distpath).resolve())])
    cmd.append("main.py")

    print("正在打包，请稍候……")
    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode != 0:
        print("打包失败。")
        return result.returncode

    dist_root = Path(args.distpath).resolve() if args.distpath else ROOT / "dist"
    exe = dist_root / "FunctionMouse" / "FunctionMouse.exe"
    if not exe.is_file():
        print(f"打包结束但没有找到 {exe}")
        return 1

    # 附一份面向普通用户的简短说明。
    guide = ROOT / "packaging" / "使用说明.txt"
    if guide.is_file():
        shutil.copy2(guide, exe.parent / "使用说明.txt")

    print(f"打包完成：{exe}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
