"""Compose an isolated DSH profile and enter its original Desktop main process."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import tempfile

PROFILE = "cios"
PLUGIN = "cios-workbench"
BUNDLES = ["@deepseek-ai/dsh-base", "@deepseek-ai/dsh-web-app"]
DISTRIBUTION = json.loads(Path(__file__).with_name("distribution.json").read_text())
DEFAULT_PLUGINS = {entry["name"]: entry["since"] for entry in DISTRIBUTION}
REVISION = max(DEFAULT_PLUGINS.values())
LEGACY_PATCH = [{"insert": [{"id": PLUGIN, "name": PLUGIN}]}]


def write(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(data)
    os.replace(out.name, path)


def save(path, value):
    write(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())


def configure_plugins(profile, resources, documents=None):
    manifest = profile / "package.json"
    config = json.loads(manifest.read_text()) if manifest.exists() else {
        "name": "dsh-profile-cios", "private": True, "dependencies": {},
        "dsh": {"profile": {"bundles": BUNDLES.copy()}, "desktopNextPlugins": 1,
                "desktopNextOnboarding": {"version": 1, "outcome": "skipped"}},
    }
    dsh = config["dsh"]
    bundles = dsh["profile"]["bundles"]
    deps = config.setdefault("dependencies", {})
    source = resources / "default-plugins/node_modules"
    alias = profile / ".cios-defaults"
    if not alias.is_symlink() or alias.readlink() != source:
        with tempfile.TemporaryDirectory(dir=profile) as temp:
            link = Path(temp) / "modules"
            link.symlink_to(source, target_is_directory=True)
            os.replace(link, alias)
    revision = dsh.get("ciosDefaultPlugins", 0)
    entry = profile / "node_modules" / PLUGIN
    old_package = entry.is_dir() and not entry.is_symlink() and (entry / "local.json").is_file()
    patch = profile / "cordis.patch.yml"
    try:
        generated = json.loads(patch.read_text()) == LEGACY_PATCH
    except (ValueError, FileNotFoundError):
        generated = False
    backup = profile / ".cios-workbench-0.1"
    if revision < 2 and (old_package or backup.exists()) and patch.exists() and not generated:
        # A hand-edited 0.1 profile owns its registration and overrides.
        dsh["ciosLegacyWorkbenchPatch"] = True
    for name in DEFAULT_PLUGINS:
        spec = f"link:.cios-defaults/{name}"
        first_install = revision < DEFAULT_PLUGINS[name]
        if first_install and name not in deps:
            deps[name] = spec
            legacy = name == PLUGIN and dsh.get("ciosLegacyWorkbenchPatch")
            if not legacy and name not in bundles:
                bundles.append(name)
        if deps.get(name) != spec:
            continue
        if not (source / name / "package.json").is_file():
            raise ValueError(f"应用内缺少默认插件 {name}")
        package = profile / "node_modules" / name
        if name == PLUGIN and old_package:
            if backup.exists():
                raise ValueError("旧工作台备份已存在，请核对配置目录")
            package.rename(backup)
        if not os.path.lexists(package):
            package.parent.mkdir(parents=True, exist_ok=True)
            package.symlink_to(os.path.relpath(alias / name, package.parent), target_is_directory=True)
    if revision < REVISION:
        dsh["ciosDefaultPlugins"] = REVISION
        save(manifest, config)
    if generated and PLUGIN in bundles and not dsh.get("ciosLegacyWorkbenchPatch") or not patch.exists():
        if documents:
            documents.mkdir(mode=0o700, parents=True, exist_ok=True)
        save(patch, [{"id": "workspace-controller", "config": {"documentsDirectory": str(documents)}}] if documents else [])
    legacy = bool(dsh.get("ciosLegacyWorkbenchPatch"))
    return {"workbench": PLUGIN in bundles or legacy, "managed": not legacy}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--resources", type=Path, required=True)
    parser.add_argument("--cios-profile", type=Path, required=True)
    parser.add_argument("--member", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    home = args.cios_profile.resolve()
    profile = home / "profiles" / PROFILE
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (home / ".cios-setup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = configure_plugins(profile, args.resources.resolve(), home / "Documents" if args.member else None)
        if not (home / "desktop-next.json").exists():
            save(home / "desktop-next.json", {"version": 1, "active": PROFILE})
    print(json.dumps(result))


if __name__ == "__main__":
    main()
