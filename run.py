#!/usr/bin/env python3
"""Start MediSync AI with one command on Windows, macOS or Linux.

    python run.py

The script creates the backend virtual environment on first use, builds the
frontend, then serves the built files and the API from one FastAPI process.
Everything runs offline after the first dependency install.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
HOST = os.environ.get("MEDISYNC_HOST", "127.0.0.1")
PORT = int(os.environ.get("MEDISYNC_PORT", "8000"))
URL = "http://{}:{}".format(HOST, PORT)


def venv_python() -> Path:
    if os.name == "nt":
        return BACKEND / ".venv" / "Scripts" / "python.exe"
    return BACKEND / ".venv" / "bin" / "python"


def run(command, cwd, check=True, env=None):
    print("+ {}".format(" ".join(str(part) for part in command)), flush=True)
    return subprocess.run(command, cwd=str(cwd), check=check, env=env)


def ensure_backend() -> Path:
    python = venv_python()
    if not python.exists():
        print("Creating the backend virtual environment (first run only)...")
        run([sys.executable, "-m", "venv", str(BACKEND / ".venv")], cwd=ROOT)
        run(
            [str(python), "-m", "pip", "install", "--upgrade", "pip"],
            cwd=BACKEND,
        )
        run(
            [str(python), "-m", "pip", "install", "-r", "requirements.txt"],
            cwd=BACKEND,
        )
    return python


def frontend_tool():
    bun = os.environ.get("FREEBUFF_BUN") or shutil.which("bun")
    if bun and Path(bun).exists():
        return [bun]
    npm = shutil.which("npm")
    if npm:
        return [npm]
    return None


def build_frontend(force: bool) -> None:
    dist = FRONTEND / "dist" / "index.html"
    if dist.exists() and not force:
        return
    tool = frontend_tool()
    if tool is None:
        raise SystemExit(
            "Frontend build needs Bun or npm on PATH. Install Bun from "
            "https://bun.sh, then run `python run.py` again."
        )
    if not (FRONTEND / "node_modules").exists():
        print("Installing frontend dependencies (first run only)...")
        install = tool + ["install"]
        if Path(tool[0]).name.lower().startswith("bun") and (
            FRONTEND / "bun.lock"
        ).exists():
            install.append("--frozen-lockfile")
        run(install, cwd=FRONTEND)
    print("Building the frontend...")
    run(tool + ["run", "build"], cwd=FRONTEND)


def wait_until_ready(process: subprocess.Popen) -> bool:
    deadline = time.time() + 90
    while time.time() < deadline:
        if process.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(URL + "/openapi.json", timeout=2) as response:
                if response.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(0.5)
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the MediSync AI demo")
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="rebuild the frontend even if dist/index.html exists",
    )
    args = parser.parse_args()

    python = ensure_backend()
    build_frontend(force=args.rebuild)

    print()
    print("Starting MediSync AI on {} ...".format(URL))
    process = subprocess.Popen(
        [
            str(python),
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            HOST,
            "--port",
            str(PORT),
        ],
        cwd=str(BACKEND),
    )
    try:
        if not wait_until_ready(process):
            print(
                "\nThe server did not become ready. Check the messages above.",
                file=sys.stderr,
            )
            if process.poll() is None:
                process.terminate()
            return 1
        print()
        print("=" * 64)
        print("  MediSync AI is ready")
        print("  Open: {}".format(URL))
        print("  API docs: {}/docs".format(URL))
        print("  Press Ctrl+C to stop.")
        print("=" * 64)
        print(flush=True)
        return process.wait()
    except KeyboardInterrupt:
        print("\nStopping MediSync AI ...")
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
