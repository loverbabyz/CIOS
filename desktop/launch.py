"""Compose an isolated DSH profile and enter its original Desktop main process."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import tempfile

PROFILE = "cios"
PLUGIN = "cios-workbench"
BUNDLES = ["@deepseek-ai/dsh-base", "@deepseek-ai/dsh-web-app"]
DEFAULT_PLUGINS = ["dsh-ui-codex-style", "@copylee/dsh-remote-control"]


def write(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(data)
    os.replace(out.name, path)


def save(path, value):
    write(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())


def configure_plugins(profile, resources):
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
    install = not dsh.get("ciosDefaultPlugins")
    for name in DEFAULT_PLUGINS:
        spec = f"link:.cios-defaults/{name}"
        if install and name not in deps:
            deps[name] = spec
            if name not in bundles:
                bundles.append(name)
        if deps.get(name) == spec:
            if not (source / name / "package.json").is_file():
                raise ValueError(f"应用内缺少默认插件 {name}")
            entry = profile / "node_modules" / name
            if not os.path.lexists(entry):
                entry.parent.mkdir(parents=True, exist_ok=True)
                entry.symlink_to(os.path.relpath(alias / name, entry.parent), target_is_directory=True)
    if install:
        dsh["ciosDefaultPlugins"] = 1
        save(manifest, config)


def setup(home, resources, state, plugin, wheel):
    home.mkdir(exist_ok=True, parents=True, mode=0o700)
    profile = home / "profiles" / PROFILE
    package = profile / "node_modules" / PLUGIN
    python = resources / "python/bin/python3.12"
    host = resources / "engine/desktop/host.py"
    with (home / ".cios-setup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not (state / "cios.sqlite3").exists() and not (state / "enterprise/cios.sqlite3").exists():
            subprocess.run([python, "-I", "-B", host, "init", "family", state], check=True)
        if wheel and not (state / "enterprise/cios.sqlite3").exists():
            subprocess.run([python, "-I", "-B", host, "init", "enterprise", state, "--wheel", wheel], check=True)
        for file in ["package.json", "host.cjs", "client.js"]:
            write(package / file, (plugin / file).read_bytes())
        configure_plugins(profile, resources)
        # Keep CIOS configuration in its own bundle layer. A person's profile patch remains theirs.
        patch = profile / "cordis.patch.yml"
        if not patch.exists():
            save(patch, [{"insert":[{"id":"cios-workbench","name":PLUGIN}]}])
        save(package / "local.json", {"resources":str(resources), "state":str(state)})
        if not (home / "desktop-next.json").exists():
            save(home / "desktop-next.json", {"version":1,"active":PROFILE})


def main():
    parser = argparse.ArgumentParser()
    resources = Path(__file__).resolve().parents[2]
    parser.add_argument("--resources", type=Path, default=resources)
    parser.add_argument("--plugin", type=Path, default=resources/"dsh-plugin")
    parser.add_argument("--cios-profile", type=Path, default=Path.home()/"Library/Application Support/CIOS/DSH")
    parser.add_argument("--cios-workspace", type=Path)
    parser.add_argument("--cios-wheel", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    home = args.cios_profile.resolve()
    preference = home / "cios-workspace.json"
    selected = args.cios_workspace
    if selected is None and preference.exists():
        selected = Path(json.loads(preference.read_text())["state"])
    state = (selected or home/"workspace").resolve()
    if selected and not any((state/name).is_file() for name in ("cios.sqlite3","enterprise/cios.sqlite3")):
        raise ValueError("所选目录缺少 CIOS 数据库。请选择已有状态目录。")
    setup(home,args.resources.resolve(),state,args.plugin.resolve(),args.cios_wheel)
    save(preference,{"state":str(state)})


if __name__ == "__main__":
    main()
