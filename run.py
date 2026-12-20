import importlib.util
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "fieldbeat.db"
SEED_PATH = BASE_DIR / "seed.py"
URL = "http://127.0.0.1:8000"
REQUIRED_PACKAGES = ["fastapi", "uvicorn", "pydantic"]


def ensure_dependencies() -> None:
    missing = [pkg for pkg in REQUIRED_PACKAGES if importlib.util.find_spec(pkg) is None]
    if missing:
        print(f"[FieldBeat] Installing missing packages: {', '.join(missing)}")
        subprocess.check_call([sys.executable, "-m", "pip", "install", *missing])


def ensure_database() -> None:
    if not DB_PATH.exists():
        if not SEED_PATH.exists():
            print("[FieldBeat] ERROR: seed.py not found in project folder.")
            sys.exit(1)
        print("[FieldBeat] fieldbeat.db not found — running seed.py...")
        subprocess.check_call([sys.executable, str(SEED_PATH)], cwd=str(BASE_DIR))
    else:
        print("[FieldBeat] Using existing fieldbeat.db")


def open_browser() -> None:
    time.sleep(1.5)
    webbrowser.open(URL)


def main() -> None:
    print("=== FieldBeat Launcher ===")
    ensure_dependencies()
    ensure_database()
    threading.Thread(target=open_browser, daemon=True).start()
    print(f"[FieldBeat] Starting server at {URL} (Press Ctrl+C to stop)")
    subprocess.check_call(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8000"],
        cwd=str(BASE_DIR),
    )


if __name__ == "__main__":
    main()