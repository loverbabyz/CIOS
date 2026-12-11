"""CIOS desktop sidecar. The main process owns stdin and the bound loopback socket."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import secrets
import signal
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def environment(state, domain):
    enterprise = domain == "enterprise"
    folder = state / "enterprise" if enterprise else state
    key = folder / ("config/django.key" if enterprise else "personal.key")
    if not (folder / "cios.sqlite3").is_file() or not key.is_file():
        raise ValueError("尚未配置该域。可从「工作台」菜单选择已有数据目录或初始化体验空间。")
    os.environ.update(CIOS_API_ONLY="1", CIOS_STATE_DIR=str(state), CIOS_TRUST_DOMAIN="enterprise" if enterprise else "local",
                      DJANGO_SETTINGS_MODULE="cios.settings")
    os.environ["CIOS_ENTERPRISE_SECRET_KEY" if enterprise else "CIOS_SECRET_KEY"] = key.read_text().strip()
    if enterprise:
        os.environ["CIOS_DKRA_WHEEL"] = str(folder / "packages")


def create_workspace(state, domain, wheel):
    """Stage new accounts and database together. Never modify an existing domain."""
    enterprise = domain == "enterprise"
    target = state / "enterprise" if enterprise else state
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (target.parent / (".cios-create-" + target.name + ".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if target.exists():
            raise ValueError("目标目录已存在，请选择已有空间。")
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            root = Path(tmp) / "space"
            folder = root / "enterprise" if enterprise else root
            config = folder / "config"
            config.mkdir(parents=True)
            key = secrets.token_urlsafe(48)
            (config / "django.key" if enterprise else folder / "personal.key").write_text(key)
            (folder / "cios.sqlite3").touch()
            environment(root, domain)
            import django
            django.setup()
            from django.core.management import call_command
            from django.contrib.auth import get_user_model
            from django.db import connections, transaction
            from django.utils import timezone
            from cios.models import AuditEvent, Membership, SharedWorkspace, Space
            call_command("migrate", interactive=False, verbosity=0)
            roles = ["reviewer", "analyst"] if enterprise else ["alice", "bob"]
            team_name = "企业协作体验" if enterprise else "家庭协作体验"
            if enterprise and wheel:
                team_name = "数字钥匙诊断体验"
            with transaction.atomic():
                for role in roles:
                    password = secrets.token_urlsafe(28)
                    user = get_user_model().objects.create_user("synthetic-" + role, password=password)
                    space = Space.objects.create(owner=user)
                    AuditEvent.objects.create(action="account.provision", space_ref=space.pk, status=201)
                    (config / (role + ".password")).write_text(password + "\n")
                    if role == roles[0]:
                        team = SharedWorkspace.objects.create(owner=user, name=team_name)
                    Membership.objects.create(workspace=team, user=user, accepted_at=timezone.now())
                if enterprise and wheel:
                    from cios.dkra import MANIFESTS, package_bytes
                    import hashlib
                    manifest = MANIFESTS["0.5.0"]
                    data = package_bytes(wheel)
                    if hashlib.sha256(data).hexdigest() != json.loads(manifest.read_text())["spec"]["packageSha256"]:
                        raise ValueError("所选文件与 Digital Key 0.5.0 的登记摘要不一致。")
                    packages = folder / "packages"
                    packages.mkdir()
                    installed = packages / "digital_key_reliability-0.5.0-py3-none-any.whl"
                    installed.write_bytes(data)
                    from io import StringIO
                    output = StringIO()
                    call_command("component", "register", str(manifest), str(installed), stdout=output)
                    call_command("component", "allow", output.getvalue().strip(), "synthetic-analyst", stdout=StringIO())
            connections.close_all()
            folder.rename(target)


def check_schema():
    """Apply reviewed additive desktop migrations after an online SQLite backup."""
    import sqlite3
    from contextlib import closing
    from django.conf import settings
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    folder = settings.STATE_DIR
    with (folder / ".desktop-migrate.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        executor = MigrationExecutor(connection)
        targets = executor.loader.graph.leaf_nodes()
        pending = executor.migration_plan(targets)
        if not pending:
            return
        known = [("cios", "0025_membership_workspace_role", False), ("cios", "0026_private_file_scenario", False),
                 ("cios", "0027_file_scenario_draft", False)]
        plan = [(m.app_label, m.name, back) for m, back in pending]
        if plan not in (known, known[1:], known[2:]):
            raise ValueError("已有数据目录需要迁移。请先按 CIOS 安装说明备份并升级。")
        backups = folder / "backups"
        backups.mkdir(mode=0o700, exist_ok=True)
        prefix = "pre-workspace-roles-" if plan == known else "pre-file-scenarios-"
        with tempfile.NamedTemporaryFile(prefix=prefix, suffix=".sqlite3", dir=backups, delete=False) as file:
            with closing(sqlite3.connect(file.name)) as backup:
                connection.ensure_connection()
                connection.connection.backup(backup)
                if backup.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                    raise ValueError("桌面升级前备份校验失败")
        executor.migrate(targets)


def serve(state, domain):
    os.environ["CIOS_DESKTOP_CHAT"] = "1"
    environment(state, domain)
    import django
    django.setup()
    from cios import host_model
    check_schema()
    if domain == "enterprise":
        from cios.management.commands.runserver import Command
    else:
        from cios.management.commands.runfamily import Command
    class DesktopServer(Command):
        def on_bind(self, server_port):
            super().on_bind(server_port)
            print(json.dumps({"port": server_port, "domain": domain}), flush=True)

    def parent_commands():
        from concurrent.futures import ThreadPoolExecutor
        from uuid import UUID
        from django.db import connections
        from cios_app.collaboration.native_chat import dispatch, send_to_host
        running = {}
        lock = threading.Lock()

        def handle(chat, message, goal, cancelled):
            try:
                text = dispatch(chat, message, goal, cancelled)
            except Exception:
                text = "分发未确认，请在工作台核对目标后重试。"
            finally:
                connections.close_all()
                with lock:
                    running.pop(message, None)
            send_to_host({"message": str(message), "text": text})

        with ThreadPoolExecutor(max_workers=1) as pool:
            for line in sys.stdin.buffer:
                try:
                    data = json.loads(line)
                    if "modelReply" in data:
                        host_model.deliver(data)
                        continue
                    message = UUID(data["message"])
                    with lock:
                        if data.get("cancel") is True:
                            if message in running:
                                running[message].set()
                        elif not running:
                            chat = UUID(data["chat"])
                            cancelled = threading.Event()
                            running[message] = cancelled
                            pool.submit(handle, chat, message, data["goal"], cancelled)
                        elif message not in running:
                            send_to_host({"message": str(message), "text": "本机正在处理另一个目标，请稍后重试。"})
                except (KeyError, ValueError, TypeError):
                    continue
            host_model.disconnected()
            with lock:
                for event in running.values():
                    event.set()
            os.kill(os.getpid(), signal.SIGINT)
    if os.getenv("CIOS_DSH_MODEL_BRIDGE") == "1":
        host_model.attached.set()
    threading.Thread(target=parent_commands, daemon=True).start()
    from django.core.management import call_command
    call_command(DesktopServer(stdout=sys.stderr), "127.0.0.1:0", use_reloader=False, verbosity=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["serve", "init"])
    parser.add_argument("domain", choices=["family", "enterprise"])
    parser.add_argument("state", type=Path)
    parser.add_argument("--wheel", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.action == "init":
            create_workspace(args.state.resolve(), args.domain, args.wheel)
        else:
            serve(args.state.resolve(), args.domain)
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
