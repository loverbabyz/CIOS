"""Manage build-owned archives in this checkout's dist directory."""
import argparse
import fcntl
import os
import plistlib
import re
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.parsers.expat import ExpatError
from zipfile import BadZipFile, ZipFile


DIST = Path(__file__).resolve().parents[1] / "dist"
PART_PREFIX = ".cios-package-"
PART_PATTERN = re.compile(r"\.cios-package-[a-z0-9_]{8}\.part")
DESKTOP = re.compile(r"CIOS-desktop-(\d+\.\d+\.\d+)-macOS-arm64\.zip")
LOCAL = re.compile(r"CIOS-local-macOS-arm64(?:-[\w.-]+)?\.zip")
KIT_COMMENT = b"CIOS build_local_kit/1"


def archive_order(file):
    desktop = DESKTOP.fullmatch(file.name)
    if file.suffix.lower() != ".zip":
        return None
    try:
        with ZipFile(file) as archive:
            if desktop:
                info = plistlib.loads(archive.read("CIOS.app/Contents/Info.plist"))
                if (isinstance(info, dict) and info.get("CFBundleIdentifier") == "org.cios.workbench"
                        and info.get("CFBundleShortVersionString") == desktop[1]):
                    return "desktop", tuple(map(int, desktop[1].split(".")))
            elif ((LOCAL.fullmatch(file.name) or archive.comment == KIT_COMMENT) and
                  {"CIOS/scripts/build_local_kit.py", "CIOS/SHA256SUMS", "CIOS/manage.py"} <= set(archive.namelist())):
                # Scenario and version labels both exist; the kit has no shared version field.
                return "local", file.stat().st_mtime_ns
    except (BadZipFile, KeyError, ExpatError, plistlib.InvalidFileException):
        pass
    return None


def clean(directory, *, preview=False, replacing=None):
    obsolete = []
    groups = {"desktop": [], "local": []}
    for file in directory.iterdir():
        if file.is_symlink() or not file.is_file():
            continue
        if PART_PATTERN.fullmatch(file.name):
            obsolete.append(file)
            continue
        order = archive_order(file)
        if order:
            kind, rank = order
            groups[kind].append((rank, file))
    for candidates in groups.values():
        if len(candidates) < 2:
            continue
        *older, newest = sorted(candidates)
        with ZipFile(newest[1]) as archive:
            if archive.testzip() is not None:
                raise ValueError(f"保留包校验失败，已取消清理：{newest[1].name}")
        obsolete.extend(file for _, file in older if file != replacing)
    total = 0
    for file in sorted(obsolete):
        size = file.stat().st_size
        if not preview:
            file.unlink()
        total += size
        print(f"{'待清理' if preview else '已清理'} {file.name}")
    print(f"{len(obsolete)} 个构建文件，{total / 1024**3:.2f} GiB")


@contextmanager
def managed_output(directory):
    """Serialize archive writers and cleanup so a live partial file cannot be removed."""
    if directory.resolve() != DIST or DIST.is_symlink():
        yield False
        return
    directory.mkdir(exist_ok=True)
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield True
    finally:
        os.close(fd)


def package_desktop(directory):
    bundle = directory / "CIOS-darwin-arm64" / "CIOS.app"
    bundle_info = (bundle / "Contents/Info.plist").read_bytes()
    meta = plistlib.loads(bundle_info)
    version = meta["CFBundleShortVersionString"]
    if meta.get("CFBundleIdentifier") != "org.cios.workbench" or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("无法识别 CIOS 桌面版本")
    subprocess.run(["codesign", "--verify", "--deep", "--strict", bundle], check=True)
    target = directory / f"CIOS-desktop-{version}-macOS-arm64.zip"
    if os.path.lexists(target) and (target.is_symlink() or not target.is_file() or not archive_order(target)):
        raise FileExistsError(f"输出路径已有其他文件：{target}")
    with NamedTemporaryFile(dir=directory, prefix=PART_PREFIX, suffix=".part", delete=False) as temp:
        partial = Path(temp.name)
    try:
        subprocess.run(["ditto", "-c", "-k", "--keepParent", bundle, partial], check=True)
        with ZipFile(partial) as archive:
            if archive.testzip() is not None or archive.read("CIOS.app/Contents/Info.plist") != bundle_info:
                raise ValueError("新桌面 ZIP 校验失败")
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)
    print(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DIST)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--package-desktop", action="store_true")
    args = parser.parse_args()
    if args.dry_run and not args.output_dir.exists():
        print("0 个构建文件，0.00 GiB")
        return
    with managed_output(args.output_dir) as managed:
        if managed:
            clean(args.output_dir, preview=args.dry_run)
        if args.package_desktop:
            package_desktop(args.output_dir)
            if managed:
                clean(args.output_dir)


if __name__ == "__main__":
    main()
