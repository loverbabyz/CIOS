"""Assemble only reviewed source, portable CPython and hash-checked dependencies."""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from build_local_kit import WHEELS
from install_model import ASSETS, FILENAME, WHEELS as MODEL_WHEELS, check


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--wheelhouse", type=Path)
    parser.add_argument("--model-assets", type=Path, default=ROOT / ".local/inference")
    parser.add_argument("--without-model", action="store_true", help="Build the workbench without offline inference assets")
    args = parser.parse_args()
    if not args.without_model:
        for name, digest in ASSETS.items():
            check(args.model_assets / name, digest)
    cache = ROOT / "desktop/.build"
    wheels = args.wheelhouse or cache / "wheels"
    if args.wheelhouse is None and not all((wheels / n).exists() for n in WHEELS):
        subprocess.run([sys.executable, "-m", "pip", "download", "--only-binary=:all:", "--no-deps",
                        "-r", str(ROOT / "requirements.txt"), "-d", str(wheels)], check=True)
    for name, digest in WHEELS.items():
        check(wheels / name, digest)
    runtime = cache / "python/cpython-3.12.13-macos-aarch64-none"
    if not runtime.is_dir():
        subprocess.run(["uv", "python", "install", "3.12.13", "--install-dir", str(cache / "python"), "--no-bin"], check=True)
    python = args.output / "python"
    shutil.copytree(runtime, python, symlinks=True)
    target = python / "lib/python3.12/site-packages"
    archives = [str(wheels / name) for name in WHEELS]
    if not args.without_model:
        archives.extend(str(args.model_assets / "wheels" / name) for name in MODEL_WHEELS)
    subprocess.run([sys.executable, "-m", "pip", "--isolated", "install", "--disable-pip-version-check",
        "--no-compile", "--no-index", "--no-deps", "--target", str(target), *archives], check=True)
    imports = "import django, wasmtime" if args.without_model else "import django, wasmtime, llama_cpp"
    subprocess.run([str(python / "bin/python3.12"), "-I", "-B", "-c", imports], check=True)
    inference = args.output / "inference"
    inference.mkdir()
    if not args.without_model:
        for name in (FILENAME, "Qwen-LICENSE.txt"):
            subprocess.run(["cp", "-c", args.model_assets / name, inference / name], check=True)
    engine = args.output / "engine"
    for folder in ("cios", "cios_app", "components"):
        exclude = ["__pycache__", "*.pyc", ".DS_Store"]
        if folder == "cios":
            exclude += ["test_*.py", "tests.py"]
        shutil.copytree(ROOT / folder, engine / folder, ignore=shutil.ignore_patterns(*exclude))
    (engine / "desktop").mkdir()
    renderer = Path.home() / ".codex/skills/answer-me-with-html/scripts/am.mjs"
    check(renderer, "fbd0f63f68bd036a199f277f2c9f4599f9849d0e7d6df78bcd2738504f37fded")
    (engine / "desktop/report-renderer").mkdir()
    shutil.copyfile(renderer, engine / "desktop/report-renderer/am.mjs")
    shutil.copyfile(ROOT / "desktop/host.py", engine / "desktop/host.py")
    for name in ("launch.py", "distribution.json"):
        shutil.copyfile(ROOT / "desktop" / name, engine / "desktop" / name)


if __name__ == "__main__":
    main()
