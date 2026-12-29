"""ファイルの置き場所をまとめて定義する。

exe / .app 化しても動くように、利用者ごとのデータ（ログイン情報・設定・状態）は
Windows では %LOCALAPPDATA%\\kibaco-sync、Mac では ~/Library/Application Support/kibaco-sync に置き、
同梱リソースはアプリの展開先から読む。
"""
import os
import sys
from pathlib import Path

APP_NAME = "kibaco-sync"
FROZEN = getattr(sys, "frozen", False)
IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

# 同梱リソース（client_secret.json など）の場所
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))

# 利用者ごとのデータの場所
if IS_WINDOWS:
    DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / APP_NAME
elif IS_MAC:
    DATA_DIR = Path.home() / "Library" / "Application Support" / APP_NAME
else:
    DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_NAME
DATA_DIR.mkdir(parents=True, exist_ok=True)

PROFILE_DIR = DATA_DIR / "profile"          # 専用ブラウザプロファイル
STATE_FILE = DATA_DIR / "kibaco_cookies.json"
ACCOUNT_FILE = DATA_DIR / "account.json"   # 自動再ログインで選ぶ大学アカウント
CONFIG_FILE = DATA_DIR / "config.json"
FILES_STATE = DATA_DIR / "files_state.json"
TOKEN_FILE = DATA_DIR / "google_token.json"
CAL_STATE = DATA_DIR / "gcal_state.json"
UPDATE_STATE = DATA_DIR / "update_state.json"  # 新しい版を最後に調べた時刻など
LOG_FILE = DATA_DIR / "sync.log"
LOCK_FILE = DATA_DIR / "sync.lock"

# Windows でコンソール窓を出さずに子プロセスを起動するためのフラグ（他 OS では 0）
NO_WINDOW = getattr(__import__("subprocess"), "CREATE_NO_WINDOW", 0)


def client_secret_path() -> Path:
    """OAuth クライアント情報。利用者が置いたものを優先し、なければ同梱版を使う。"""
    own = DATA_DIR / "client_secret.json"
    return own if own.exists() else RESOURCE_DIR / "client_secret.json"


def launch_command(*args: str) -> list[str]:
    """このアプリ自身を起動するコマンド（自動同期の登録用）。"""
    if FROZEN:
        return [sys.executable, *args]
    # 開発時は Python で app.py を起動する（Windows はコンソールなしの pythonw）
    py = Path(sys.executable)
    if IS_WINDOWS:
        py = py.with_name("pythonw.exe")
    return [str(py), str(Path(__file__).resolve().parent / "app.py"), *args]


def open_folder(path: Path) -> None:
    """フォルダをファイルマネージャーで開く。"""
    import subprocess
    if IS_WINDOWS:
        os.startfile(path)
    elif IS_MAC:
        subprocess.run(["open", str(path)])
    else:
        subprocess.run(["xdg-open", str(path)])
