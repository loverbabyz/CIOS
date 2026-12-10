"""A workspace's GGUF library. Only the native file chooser or the local operator can add files."""
import argparse
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


MODEL = "Qwen2.5-1.5B-Instruct Q4_K_M"
FILENAME = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
DIGEST = "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
PREFIX = "本机 GGUF · "


def entry(library, digest):
    if not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest):
        return None
    folder = library / digest
    model, label = folder / "model.gguf", folder / "name.txt"
    if folder.is_symlink() or model.is_symlink() or label.is_symlink() or not model.is_file():
        return None
    try:
        name = label.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    if not name.strip() or not name.isprintable() or len(name) > 120:
        return None
    return {"name": f"{PREFIX}{name} · {digest[:8]}", "digest": digest}


def catalog(library):
    if not library.is_dir():
        return []
    return sorted((item for p in library.iterdir() if (item := entry(library, p.name))),
                  key=lambda item: (item["name"].casefold(), item["digest"]))


def worker(interpreter, path, mode, payload, timeout, *, offline_only):
    command = [str(interpreter), "-I", "-B", str(Path(__file__).with_name("model_worker.py")), str(path), mode]
    if offline_only:
        # The local desktop runtime targets macOS. Fail closed when the sandbox cannot be applied.
        command = ["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny network*)", *command]
    result = subprocess.run(command, input=json.dumps(payload, ensure_ascii=False).encode(),
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout, check=True,
                            env={"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"})
    return json.loads(result.stdout)


def import_model(library, source, interpreter, bundled):
    if source.suffix.lower() != ".gguf" or not source.is_file():
        raise ValueError("请选择单文件 GGUF 对话模型。")
    library.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix=".import-", dir=library) as temp:
        folder = Path(temp) / "ready"
        folder.mkdir(mode=0o700)
        model = folder / "model.gguf"
        digest = hashlib.sha256()
        with source.open("rb") as src, model.open("xb") as dst:
            if not stat.S_ISREG(os.fstat(src.fileno()).st_mode) or src.read(4) != b"GGUF":
                raise ValueError("所选文件缺少 GGUF 文件头。")
            src.seek(0)
            while chunk := src.read(2**20):
                digest.update(chunk)
                dst.write(chunk)
        sha = digest.hexdigest()
        if sha == DIGEST:
            if not bundled.is_file():
                raise ValueError("该文件是默认 Qwen 模型。请安装含离线推理运行时和默认模型的完整 CIOS 包。")
            return {"name": MODEL, "digest": sha}
        existing = entry(library, sha)
        if existing:
            with (library / sha / "model.gguf").open("rb") as saved:
                if hashlib.file_digest(saved, "sha256").hexdigest() != sha:
                    raise ValueError("模型库中同版本文件已损坏，请移开损坏的版本后重新导入。")
            return existing
        try:
            tested = worker(interpreter, model, "case-question", {"question": "有多少个事件？"}, 120, offline_only=True)
            if tested not in ({"intent": i} for i in ("rules", "counts", "action", "unsupported")):
                raise ValueError
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            raise ValueError("模型未通过本机试运行。请使用随附 llama.cpp 支持的单文件 GGUF 对话模型。") from error
        name = "".join(c for c in source.stem if c.isprintable()).strip()[:120] or "GGUF"
        (folder / "name.txt").write_text(name, encoding="utf-8")
        model.chmod(0o400)
        try:
            folder.rename(library / sha)
        except OSError as error:
            if error.errno not in (errno.ENOTEMPTY, errno.EEXIST) or not entry(library, sha):
                raise
        return entry(library, sha)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="导入并离线试运行一个 GGUF 模型")
    parser.add_argument("state", type=Path, help="CIOS 工作区状态目录")
    parser.add_argument("file", type=Path)
    parser.add_argument("--bundled-dir", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        print(json.dumps(import_model(args.state / "offline-models", args.file, sys.executable,
                                      args.bundled_dir / FILENAME), ensure_ascii=False))
    except (OSError, ValueError) as error:
        sys.exit(str(error))
