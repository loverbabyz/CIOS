"""Install the verified model kit on Apple Silicon without network access."""
import argparse
import fcntl
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cios.local_model import DIGEST, FILENAME, directory

WHEELS = {
    "diskcache-5.6.3-py3-none-any.whl": "5e31b2d5fbad117cc363ebaf6b689474db18a1f6438bc82358b024abd4c2ca19",
    "jinja2-3.1.6-py3-none-any.whl": "85ece4451f492d0c13c5dd7c13a64681a86afae63a5f347908daf103ce6d2f67",
    "llama_cpp_python-0.3.16-cp312-cp312-macosx_26_0_arm64.whl": "ea11c9574de21279fdaef7e20210dfe1708c4bcbe2857e0ef3a79f3798c1ba35",
    "markupsafe-3.0.4-cp312-cp312-macosx_11_0_arm64.whl": "0930db9bdc62d22944e10b066448bb65dc9abe9112880c7cab8da54db4284d5f",
    "numpy-2.5.5-cp312-cp312-macosx_14_0_arm64.whl": "a3856a97e48ed8371c680fb04120b99fbcc29f2076ebe6dc3deb34f77947c5ca",
    "typing_extensions-4.16.0-py3-none-any.whl": "481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8",
}
ASSETS = {FILENAME: DIGEST, "Qwen-LICENSE.txt": "832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e",
          **{"wheels/" + name: digest for name, digest in WHEELS.items()}}


def check(path, expected):
    if path.is_symlink() or not path.is_file():
        raise SystemExit(f"缺少常规文件 {path.name}")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise SystemExit(f"文件校验失败 {path.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, default=ROOT / "model-assets")
    args = parser.parse_args()
    if (sys.version_info[:2] != (3, 12) or platform.system() != "Darwin" or platform.machine() != "arm64"
            or int(platform.mac_ver()[0].split(".")[0]) < 26):
        parser.exit(1, "此模型套件需要 macOS 26 或更高版本、Apple Silicon 和原生 Python 3.12。\n")
    for name, digest in ASSETS.items():
        check(args.assets / name, digest)
    os.umask(0o077)
    base = directory()
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (base / ".install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        model = base / FILENAME
        if model.exists():
            check(model, DIGEST)
        runtime = base / "venv"
        subprocess.run([sys.executable, "-m", "venv", str(runtime)], check=True)
        python = str(runtime / "bin/python")
        subprocess.run([python, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check", "install",
                        "--no-index", "--no-deps", *(str(args.assets / "wheels" / name) for name in WHEELS)], check=True)
        subprocess.run([python, "-I", "-c", "from llama_cpp import Llama"], check=True)
        if not model.exists():
            with tempfile.NamedTemporaryFile(dir=base) as tmp, (args.assets / FILENAME).open("rb") as source:
                shutil.copyfileobj(source, tmp, 1024 * 1024)
                tmp.flush()
                check(Path(tmp.name), DIGEST)
                os.link(tmp.name, model)
    print("本机模型已安装，可打开「体验模型协作.command」。")


if __name__ == "__main__":
    main()
