"""Resolve and initialize the CIOS domains when Cordis activates the workbench."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def prepare(home, resources):
    preference = home / "cios-workspace.json"
    selected = os.environ.get("CIOS_WORKBENCH_WORKSPACE")
    wheel = os.environ.get("CIOS_WORKBENCH_WHEEL")
    with (home / ".cios-setup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        saved = json.loads(preference.read_text())["state"] if preference.exists() else None
        selected = selected or saved
        state = Path(selected or home / "workspace").resolve()
        family = (state / "cios.sqlite3").is_file()
        enterprise = (state / "enterprise/cios.sqlite3").is_file()
        if selected and not (family or enterprise):
            raise ValueError("所选目录缺少 CIOS 数据库，请从 Dock 图标的 CIOS 菜单连接已有工作区。")
        init = [sys.executable, "-I", "-B", resources / "engine/desktop/host.py", "init"]
        if not family and not enterprise:
            subprocess.run([*init, "family", state], check=True)
        if wheel and not enterprise:
            subprocess.run([*init, "enterprise", state, "--wheel", wheel], check=True)
        if saved != str(state):
            with tempfile.NamedTemporaryFile(dir=home, mode="w", delete=False) as tmp:
                json.dump({"state": str(state)}, tmp)
            os.replace(tmp.name, preference)
        return state


if __name__ == "__main__":
    os.umask(0o077)
    print(json.dumps({"state": str(prepare(Path(sys.argv[1]), Path(sys.argv[2])))}))
