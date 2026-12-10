"""Open the signed App on the isolated database prepared by a command-line demonstration."""
import os
from pathlib import Path
import subprocess


def open_workspace(root, state, *, enterprise=False):
    app = root / "dist/CIOS-darwin-arm64/CIOS.app"
    if not app.is_dir():
        app = Path("/Applications/CIOS.app")
    if not app.is_dir():
        raise SystemExit("请先安装 CIOS 桌面版。")
    state = Path(state)
    key = state / ("enterprise/config/django.key" if enterprise else "personal.key")
    key.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with key.open("x") as output:
        output.write(os.environ["CIOS_ENTERPRISE_SECRET_KEY" if enterprise else "CIOS_SECRET_KEY"])
    if enterprise:
        import shutil
        packages = state / "enterprise/packages"
        packages.mkdir(mode=0o700,exist_ok=True)
        wheel = Path(os.environ["CIOS_DKRA_WHEEL"])
        shutil.copyfile(wheel,packages / wheel.name)
    subprocess.run(["open", "-n", str(app), "--args", "--cios-profile="+str(state / "desktop"),
                    "--cios-workspace="+str(state)], check=True)
