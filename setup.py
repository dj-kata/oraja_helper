"""
cx_Freeze
"""

import sys
from cx_Freeze import setup, Executable
import os
from pathlib import Path

include_files = []

# OBSブラウザソース用HTML
for html_file in Path(".").glob("*.html"):
    include_files.append((str(html_file), str(html_file)))

# HTMLから参照する静的素材
for asset_file in [
    Path("src/random_pattern.png"),
    Path("src/lane_invalid.png"),
]:
    if asset_file.exists():
        include_files.append((str(asset_file), str(asset_file)))

# 発狂BMSリコメンドのWalkureモデル
walkure_model = Path("static/walkure-recommendation-model.json.gz")
if walkure_model.exists():
    include_files.append((str(walkure_model), str(walkure_model)))

third_party_notices = Path("THIRD_PARTY_NOTICES.md")
if third_party_notices.exists():
    include_files.append((str(third_party_notices), str(third_party_notices)))

# アイコンファイル
if os.path.exists("src/icon.ico"):
    include_files.append(("src/icon.ico", "src/icon.ico"))

# ビルドオプション
build_exe_options = {
    # 含めるパッケージ
    "packages": [
        "obsws_python",  # OBS WebSocket連携に必要
        "websocket",  # obsws_pythonの依存関係（websocket-client）
        "http",
        "PIL",
        "numpy",
        "imagehash",
        "pickle",
        "bz2",
        "json",
        "traceback",
        "logging",
        "logging.handlers",
        "hashlib",
        "math",
        "datetime",
        "time",
        "threading",
        "os",
        "sys",
        "enum",
        "bs4",
        "html",
        "typing",
        "ctypes",
        "ctypes.wintypes",
        "tkinter",  # GUIに必要
        "winsound",  # サウンド再生に必要
    ],
    # 含めるモジュール
    "includes": [
        "icon",
        "config",
        "bmz_paths",
        "dataclass",
        "named_pipe_receiver",
        "pipe_events",
        "walkure_core",
        "obs_control",
        "pickle_converter",
        "settings",
        # ctypes関連（Windows APIアクセスに必要）
        "ctypes",
        "ctypes.wintypes",
        "ctypes.util",
        # GUI/サウンド関連
        "tkinter",
        "winsound",
        # obsws_pythonはpackagesで指定
        "obsws_python.events",
        "obsws_python.subs",
        # "obsws_python.base"
        # 認識用
    ],
    # 除外するパッケージ（サイズ削減のため）
    "excludes": [
        # 認証情報の平文版は除外（暗号化版を使用）
        "src.credentials",
        "credentials",
        # 以下既存の除外設定
        # tkinterとwinsoundは必要なので除外しない
        "matplotlib",
        # "scipy",
        # "pandas",
        "test",
        "unittest",
        "email",
        "html",
        "http",
        # "urllib",
        # "xml",
        # "pydoc",
        "distutils",
        "setuptools",
        "pip",
        # obsws_pythonの存在しないサブモジュール（エラー回避）
        "obsws_python.requests",
        "obsws_python.events",
    ],
    # 含めるファイル
    "include_files": include_files,
    # MSVCランタイムを含める
    "include_msvcr": True,
    # zip圧縮の設定
    # zip圧縮を完全に無効化
    "zip_include_packages": [],  # 全て展開
    "zip_exclude_packages": ["obsws_python"],
    # 最適化レベル（2が最大）
    "optimize": 2,
    # ビルドディレクトリ名
    "build_exe": "oraja_helper",
}

# ベースの設定
base = None
if sys.platform == "win32":
    # Windowsの場合、コンソールを非表示にする
    base = "Win32GUI"
elif sys.platform == "darwin":
    # macOSの場合
    base = None

# 実行ファイルの設定
executables = [
    Executable(
        script="oraja_helper.pyw",
        base=base,
        target_name="oraja_helper.exe" if sys.platform == "win32" else "oraja_helper",
        icon="src/icon.ico",  # アイコンファイルがあれば指定: "resources/icon.ico"
        shortcut_name="oraja_helper",
        shortcut_dir="DesktopFolder",
    ),
    Executable(
        script="update.py",
        base=base,
        target_name="update.exe" if sys.platform == "win32" else "update",
        icon="src/icon.ico",
    ),
]

# セットアップ
setup(
    name="oraja helper",
    version="1.0.0",
    description="OBS連携による自動リザルト保存アプリケーション",
    options={
        "build_exe": build_exe_options,
    },
    executables=executables,
)
