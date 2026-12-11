"""Initialize, run or exercise the persistent local enterprise demo."""
import argparse
import hashlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "components/digital-key/0.5.0/manifest.json"
WHEEL = "digital_key_reliability-0.5.0-py3-none-any.whl"
ACCOUNT = "synthetic-analyst"


def server_environment(state):
    domain = state / "enterprise"
    key = (domain / "config/django.key").read_text().strip()
    return dict(os.environ, CIOS_STATE_DIR=str(state), CIOS_TRUST_DOMAIN="enterprise",
                CIOS_ENTERPRISE_SECRET_KEY=key, CIOS_DKRA_WHEEL=str(domain / "packages" / WHEEL),
                DJANGO_SETTINGS_MODULE="cios.settings")


def initialize(state, package):
    target = state / "enterprise"
    if target.exists() or target.is_symlink():
        raise SystemExit("企业域目录已存在。初始化只用于新实例。")
    with package.open("rb") as stream:
        wheel = stream.read(131073)
    digest = json.loads(PROFILE.read_text())["spec"]["packageSha256"]
    if hashlib.sha256(wheel).hexdigest() != digest:
        raise SystemExit("发行包摘要与 0.5.0 清单不符。")
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Finish the DB, credentials and grant before publishing the new directory.
    with tempfile.TemporaryDirectory(dir=state) as staging:
        stage = Path(staging)
        domain = stage / "enterprise"
        config = domain / "config"
        config.mkdir(parents=True)
        (domain / "packages").mkdir()
        installed = domain / "packages" / WHEEL
        installed.write_bytes(wheel)
        password = secrets.token_urlsafe(28)
        (config / "analyst.password").write_text(password + "\n")
        (config / "django.key").write_text(secrets.token_urlsafe(48) + "\n")
        env = server_environment(stage)

        def manage(*args, stdin=None):
            result = subprocess.run([sys.executable, "manage.py", *args], cwd=ROOT, env=env, input=stdin,
                                    text=True, capture_output=True, start_new_session=True, timeout=60)
            if result.returncode:
                raise SystemExit(result.stderr.strip() or f"manage.py {args[0]} failed")
            return result.stdout.strip()

        manage("migrate", "--noinput")
        manage("provision", ACCOUNT, stdin=f"{password}\n{password}\n")
        component = manage("component", "register", str(PROFILE), str(installed))
        manage("component", "allow", component, ACCOUNT)
        domain.rename(target)
    print(f"企业域已初始化 · {ACCOUNT} · Digital Key 0.5.0")


def demo(domain):
    from cios.loopback import demo_server

    fixture = ROOT / "components/digital-key/example.jsonl"
    # Bind our own socket before sending the demo credential.
    with demo_server() as port:
        result = subprocess.run(
            [sys.executable, "examples/dkra_demo.py", ACCOUNT, "--version", "0.5.0",
             "--port", str(port), "--input", str(fixture)],
            cwd=ROOT, input=(domain / "config/analyst.password").read_text(), start_new_session=True,
            capture_output=True, text=True, timeout=30, env={"PYTHONIOENCODING": "utf-8"},
        )
    if result.returncode:
        raise SystemExit(result.stdout.strip() or result.stderr.strip() or "诊断失败")
    run = json.loads(result.stdout)
    output = run["output"]
    if (run["status"] != "succeeded" or run["version"] != "0.5.0"
            or output["logSha256"] != hashlib.sha256(fixture.read_bytes()).hexdigest()):
        raise SystemExit("返回结果与本次版本或输入不符。")
    receipt = domain / "最近一次合成诊断.json"
    with tempfile.NamedTemporaryFile(mode="w", dir=domain, delete=False, encoding="utf-8") as out:
        json.dump(run, out, ensure_ascii=False, indent=2)
        out.write("\n")
    os.replace(out.name, receipt)
    print(f"Digital Key {run['version']} · 诊断成功 · {ACCOUNT}")
    print(f"事件 {output['eventCount']} 个，会话 {output['sessionCount']} 个，证据行 {', '.join(output['evidenceLines'])}")
    for rule in output["candidateRules"]:
        print(f"候选规则 {rule['id']}，证据等级 {rule['level']}")
    print(f"运行编号 {run['id']}\n产物编号 {run['artifact']}\n完整回执 {receipt}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("init").add_argument("--wheel", type=Path, help="Initialize the Digital Key diagnostic demo")
    commands.add_parser("serve").add_argument("--port", type=int, default=8001)
    commands.add_parser("demo")
    commands.add_parser("migrate", help="Upgrade the selected enterprise database after backup")
    args = parser.parse_args()
    os.umask(0o077)
    state = Path(os.environ.get("CIOS_STATE_DIR", ROOT / ".local")).resolve()
    if args.action == "init":
        if args.wheel is None:
            os.execv(sys.executable, [sys.executable, "-I", "-B", str(ROOT / "desktop/host.py"), "init", "enterprise", str(state)])
        initialize(state, args.wheel)
        return
    domain = state / "enterprise"
    if not (domain / "cios.sqlite3").is_file() or not (domain / "config/django.key").is_file():
        parser.exit(1, "未找到企业实例。首次创建请参阅《开始使用.md》。\n")
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    os.environ.update(server_environment(state))
    if args.action == "migrate":
        os.execv(sys.executable, [sys.executable, "manage.py", "migrate", "--noinput"])
    if args.action == "serve":
        if not 1 <= args.port <= 65535:
            parser.error("端口须在 1 到 65535 之间。")
        if subprocess.run([sys.executable, "manage.py", "migrate", "--check"]).returncode:
            raise SystemExit("请先备份企业实例，再运行 examples/enterprise_instance.py migrate。")
        os.execv(sys.executable, [sys.executable, "manage.py", "runserver", f"127.0.0.1:{args.port}", "--noreload"])
    demo(domain)


if __name__ == "__main__":
    main()
