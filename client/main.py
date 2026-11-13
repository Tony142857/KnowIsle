"""知屿桌面客户端（pywebview 联网薄壳，§6.4 / §15.2.1）。

壳只负责窗口与加载服务端页面，业务逻辑全在服务端。
打包命令与安装包流程见 client/README.md（PyInstaller spec → NSIS）。
"""

import argparse
import json
import sys
from pathlib import Path

import webview

__version__ = "1.4.0"

# 冻结（PyInstaller one-folder）时 settings.json 与 exe 同级；源码运行时与 main.py 同级
_BASE_DIR = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
SETTINGS_PATH = _BASE_DIR / "settings.json"


def load_settings() -> dict:
    if not SETTINGS_PATH.is_file():
        raise SystemExit(
            f"找不到配置文件：{SETTINGS_PATH}\n"
            "请确认 settings.json 与 知屿.exe 位于同一目录。"
        )
    return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))


def main() -> None:
    # Windows 控制台默认代码页可能不是 UTF-8；显式设置输出编码，避免中文帮助/版本信息崩溃。
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="知屿 KnowIsle 桌面客户端")
    parser.add_argument("--version", action="version", version=f"知屿 KnowIsle {__version__}")
    parser.add_argument(
        "--check", action="store_true", help="校验配置与运行时依赖后退出（不打开窗口）"
    )
    args = parser.parse_args()
    settings = load_settings()
    if args.check:
        print(
            json.dumps(
                {
                    "version": __version__,
                    "settings_path": str(SETTINGS_PATH),
                    "pywebview": "ok",
                    **settings,
                },
                ensure_ascii=False,
            )
        )
        return
    webview.create_window(
        "知屿 KnowIsle",
        settings["server_url"],
        width=settings.get("width", 1280),
        height=settings.get("height", 800),
        min_size=(960, 600),
    )
    webview.start()


if __name__ == "__main__":
    main()
