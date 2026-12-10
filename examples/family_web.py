"""Start the personal web app, provisioning two ordinary users on a fresh installation."""
import argparse
import fcntl
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def configure(state):
    database = state / "cios.sqlite3"
    keyfile = state / "personal.key"
    if (state / "config/django.key").exists() or state.name == "enterprise":
        raise SystemExit("当前路径指向企业域。请用 CIOS_STATE_DIR 指定个人实例的状态目录。")
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Serialize first-launch prompts. Publish the DB only after both provisions succeed.
    with (state / ".family-start.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("另一个家庭启动器正在配置此实例，请在该窗口完成操作。") from None
        key = keyfile.read_text().strip() if keyfile.exists() else None
        if database.exists():
            if key is None:
                key = os.environ.get("CIOS_SECRET_KEY")
            if not key:
                raise SystemExit("已有个人数据库。请提供原 personal.key 或通过 CIOS_SECRET_KEY 提供原签名密钥。")
            return key
        if keyfile.exists() and not key:
            raise SystemExit("personal.key 为空，请检查个人域配置。")
        fresh_key = not key
        key = key or secrets.token_urlsafe(48)
        with tempfile.TemporaryDirectory(dir=state) as folder:
            staging = Path(folder)
            os.environ.update(CIOS_STATE_DIR=folder, CIOS_SECRET_KEY=key, DJANGO_SETTINGS_MODULE="cios.settings")
            import django
            django.setup()
            from django.core.management import call_command
            from django.core.management.base import CommandError
            from django.db import connections
            try:
                call_command("migrate", interactive=False, verbosity=0)
                for username in ("synthetic-alice", "synthetic-bob"):
                    print(f"首次开户 · {username}。请设置至少 12 个字符的密码，再次输入确认。", flush=True)
                    call_command("provision", username)
            except CommandError as exc:
                raise SystemExit(f"开户未完成。请重新启动并设置两个账户。{exc}") from None
            except (EOFError, KeyboardInterrupt):
                raise SystemExit("开户未完成。可重新启动并设置两个账户。") from None
            finally:
                connections.close_all()
            if fresh_key:
                staged_key = staging / "personal.key"
                staged_key.write_text(key + "\n")
                os.link(staged_key, keyfile)
            os.link(staging / "cios.sqlite3", database)
        return key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0, help="Loopback port; 0 selects an available port")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("端口须为 0 到 65535 之间的整数。")
    os.umask(0o077)
    state = Path(os.environ.get("CIOS_STATE_DIR", ROOT / ".local")).resolve()
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    os.environ["CIOS_TRUST_DOMAIN"] = "local"
    key = configure(state)
    os.environ.update(CIOS_STATE_DIR=str(state), CIOS_SECRET_KEY=key)
    if subprocess.run([sys.executable, "manage.py", "migrate", "--check"]).returncode:
        raise SystemExit("请按 README 中的升级步骤备份个人实例并完成迁移。")
    print("请在浏览器打开下方 Starting development server at 显示的地址。按 Control-C 停止服务。", flush=True)
    os.execv(sys.executable, [sys.executable, "manage.py", "runfamily", f"127.0.0.1:{args.port}", "--noreload"])


if __name__ == "__main__":
    main()
