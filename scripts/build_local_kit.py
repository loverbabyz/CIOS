"""Assemble the offline macOS arm64 kit from project files and four verified dependency wheels."""
import argparse
import hashlib
import os
import stat
import shutil
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from install_model import ASSETS, check
from dist_artifacts import KIT_COMMENT, PART_PREFIX, archive_order, clean, managed_output


ROOT = Path(__file__).resolve().parents[1]
WHEELS = {
    "asgiref-3.13.0-py3-none-any.whl": "f9596a2434512686473d50f96ff6207fbba49ae1a785dfac614df4aeb085674d",
    "django-5.2.20-py3-none-any.whl": "3b06f7a4843dea6bc14e33daf2044a40dc6df8c2105765ea03a29c64b61be0e0",
    "sqlparse-0.6.1-py3-none-any.whl": "3be5a72d04c873d690d7c6dedd33d6fae2ef82759881ceec02fc2efd0cba564f",
    "wasmtime-51.0.0-py3-none-macosx_11_0_arm64.whl": "ace48412f269c8f29eb9f160b5259c7895720f986f99a8e84a625bba2d457913",
}
ROOT_FILES = ("manage.py", "requirements.txt", ".gitignore", "AGENTS.md", "README.md", "ROADMAP.md",
              "PROGRESS.md", "IMPOSSIBLE.md", "体验 Digital Key.command", "启动企业域.command",
              "启动家庭域服务.command", "启动 CIOS.command", "体验双项目进展.command", "体验协作工作台.command", "体验模型协作.command", "体验验收补正.command", "体验三人会签.command",
              "体验议案任务.command", "体验并行子任务.command", "体验议案漏项补正.command", "体验企业诊断协作.command", "体验自然语言诊断.command", "开始使用.md")
PATTERNS = ("cios/**/*.py", "cios_app/**/*.py", "cios_app/diagnostics/replay_timeline.css", "desktop/host.py", "desktop/dsh-plugin/assets/*.js",
            "desktop/dsh-plugin/assets/*.css", "desktop/accounts/assets/*.js", "desktop/test_identity_desktop.cjs", "desktop/test_file_desktop.cjs", "desktop/test_project_review.cjs", "desktop/test_optional_diagnosis.cjs", "desktop/acceptance.cjs", "desktop/test_service.py", "desktop/base-conversation-check.cjs",
            "desktop/features/*/descriptor.json", "desktop/features/*/assets/*.js", "desktop/distribution.json",
            "examples/*.py", "tests/*.py", "components/**/manifest.json", "components/diagnostic-scenarios/*/normal-synthetic.log.txt",
            "components/line-count/**/module.wat", "components/digital-key/example.jsonl", "components/digital-key/synthetic-bluetoothkit.log.txt", "components/digital-key/retest.jsonl",
            "docs/*.md", "docs/adr/*.md", "docs/GENESIS_ACCEPTANCE.html", "docs/LOCAL_ACCEPTANCE.html", "docs/PRODUCT_PLAN.html",
            "docs/WEB_LOGIN_403.html", "docs/adr/0012-dkra-050.html", "docs/adr/0013-personal-agent-delegation.html",
            "docs/WORKBENCH_ACCEPTANCE.html", "docs/adr/0027-three-diagnostic-agents.html", "docs/adr/0028-desktop-workbench.html",
            "docs/adr/0029-native-conversation.html", "docs/adr/0030-capabilities-and-models.html", "docs/adr/0031-agent-scheduler.html",
            "docs/adr/0032-scheduler-plugin.html", "docs/adr/0033-app-feature-plugins.html", "docs/adr/0034-desktop-identity.html", "docs/adr/0035-file-diagnosis.html", "docs/adr/0036-optional-enterprise.html",
            "scripts/build_local_kit.py", "scripts/dist_artifacts.py", "scripts/verify_local.py", "scripts/open_desktop_profile.zsh",
            "scripts/install_model.py", "tests/ios_member.m", "docs/MODEL_ACCEPTANCE.html")


def add(archive, name, data, executable=False):
    member = ZipInfo("CIOS/" + name, date_time=(1980, 1, 1, 0, 0, 0))
    member.create_system = 3
    member.external_attr = (stat.S_IFREG | (0o755 if executable else 0o644)) << 16
    archive.writestr(member, data, compress_type=ZIP_DEFLATED)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--model-assets", type=Path, help="Also bundle the verified GGUF and six inference wheels")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with managed_output(args.output.parent) as managed:
        if os.path.lexists(args.output):
            order = archive_order(args.output) if managed and not args.output.is_symlink() and args.output.is_file() else None
            if not order or order[0] != "local":
                raise FileExistsError(f"输出文件已存在：{args.output}")
        if managed:
            clean(args.output.parent, replacing=args.output)
        assemble(args, managed)
        if managed:
            clean(args.output.parent)


def assemble(args, managed):
    files = {ROOT / name for name in ROOT_FILES}
    for pattern in PATTERNS:
        files.update(ROOT.glob(pattern))
    with tempfile.NamedTemporaryFile(dir=args.output.parent, prefix=PART_PREFIX, suffix=".part", delete=False) as temp:
        partial = Path(temp.name)
    try:
        with ZipFile(partial, "w") as archive:
            archive.comment = KIT_COMMENT
            sums = []
            for path in sorted(files):
                if path.is_symlink() or path.resolve() != path:
                    raise SystemExit(f"Unexpected source link: {path.name}")
                name = path.relative_to(ROOT).as_posix()
                data = path.read_bytes()
                add(archive, name, data, path.suffix == ".command")
                sums.append(f"{hashlib.sha256(data).hexdigest()}  {name}")
            for wheel, digest in WHEELS.items():
                data = (args.wheelhouse / wheel).read_bytes()
                if hashlib.sha256(data).hexdigest() != digest:
                    raise SystemExit(f"Wheel digest mismatch: {wheel}")
                add(archive, "wheels/" + wheel, data)
                sums.append(f"{digest}  wheels/{wheel}")
            if args.model_assets:
                for filename, digest in sorted(ASSETS.items()):
                    source = args.model_assets / filename
                    check(source, digest)
                    name = "model-assets/" + filename
                    entry = ZipInfo("CIOS/" + name, date_time=(1980, 1, 1, 0, 0, 0))
                    entry.create_system = 3
                    entry.external_attr = (stat.S_IFREG | 0o644) << 16
                    entry.compress_type = ZIP_STORED
                    with source.open("rb") as reader, archive.open(entry, "w") as dest:
                        shutil.copyfileobj(reader, dest, 1024 * 1024)
                    sums.append(f"{digest}  {name}")
            add(archive, "SHA256SUMS", ("\n".join(sums) + "\n").encode())
        if managed:
            with ZipFile(partial) as archive:
                if archive.testzip() is not None:
                    raise ValueError("新离线套件校验失败")
            os.replace(partial, args.output)
        else:
            os.link(partial, args.output)  # External delivery paths retain their no-overwrite contract.
    finally:
        partial.unlink(missing_ok=True)
    print(args.output)


if __name__ == "__main__":
    main()
