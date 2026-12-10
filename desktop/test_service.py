"""Probe both shipped desktop sidecars in a fresh synthetic workspace."""
import argparse
from contextlib import closing, contextmanager
import json
from pathlib import Path
from selectors import DefaultSelector, EVENT_READ
import sqlite3
import subprocess
import sys
import tempfile
from urllib.error import HTTPError
from urllib.request import urlopen


@contextmanager
def service(args, domain, state):
    with subprocess.Popen([*args, "serve", domain, state], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            with DefaultSelector() as selector:
                selector.register(child.stdout, EVENT_READ)
                if not selector.select(30):
                    raise TimeoutError(f"{domain} did not announce a port")
                line = child.stdout.readline()
                if not line:
                    raise RuntimeError(f"{domain} stopped before announcing a port")
                started = json.loads(line)
            assert started["domain"] == domain
            yield f"http://127.0.0.1:{started['port']}"
        finally:
            child.stdin.close()
            try:
                child.wait(10)
            except subprocess.TimeoutExpired:
                child.kill()


def check_domain(python, host, state, domain, wheel):
    args = [python, "-I", "-B", host]
    wheel_args = ["--wheel", wheel] if domain == "enterprise" else []
    subprocess.run([*args, "init", domain, state, *wheel_args], check=True, timeout=60)
    if domain == "enterprise":
        # Only the disposable test database is stepped back, using the same engine that will upgrade it.
        downgrade = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from host import environment
environment(Path(sys.argv[2]), 'enterprise')
import django
django.setup()
from django.core.management import call_command
call_command('migrate', 'cios', '0024', interactive=False, verbosity=0)
"""
        subprocess.run([python, "-I", "-B", "-c", downgrade, host.resolve().parent, state], check=True, timeout=45)
    with service(args, domain, state) as origin:
        with urlopen(origin + "/api/session", timeout=5) as response:
            assert response.status == 200
            data = json.load(response)
            assert data["trustDomain"] == ("local" if domain == "family" else domain)
            assert data["csrfToken"]
        for route in ("/", "/app/", "/family/", "/workbench/", "/workbench/app.js", "/web/app.js"):
            try:
                with urlopen(origin + route, timeout=5):
                    raise AssertionError(f"Desktop sidecar served a UI route: {route}")
            except HTTPError as error:
                with error:
                    assert error.code == 404
                    assert error.headers.get_content_type() == "application/json"
                    assert json.load(error) == {"error": "not_found"}
    if domain == "enterprise":
        folder = state / "enterprise"
        backups = list((folder / "backups").glob("pre-workspace-roles-*.sqlite3"))
        assert len(backups) == 1
        with closing(sqlite3.connect(backups[0].as_uri() + "?mode=ro", uri=True)) as backup:
            assert backup.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert "workspace_role" not in {row[1] for row in backup.execute("PRAGMA table_info(cios_membership)")}
            before = backup.execute("SELECT id FROM cios_membership ORDER BY id").fetchall()
        with closing(sqlite3.connect((folder / "cios.sqlite3").as_uri() + "?mode=ro", uri=True)) as live:
            records = live.execute("SELECT id, workspace_role FROM cios_membership ORDER BY id").fetchall()
            assert len(before) == 2
            assert records == [(id_, "member") for (id_,) in before]
        with service(args, domain, state):
            assert list((folder / "backups").glob("pre-workspace-roles-*.sqlite3")) == backups
        print("0024 upgraded to 0025: checked pre-migration backup, both memberships and restart idempotence")
    print(f"{domain}: session API available, all six page and asset URLs returned JSON 404")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--resources", type=Path, help="Exercise the signed app's engine and interpreter")
    args = parser.parse_args()
    python = args.resources / "python/bin/python3.12" if args.resources else sys.executable
    host = args.resources / "engine/desktop/host.py" if args.resources else Path(__file__).with_name("host.py")
    with tempfile.TemporaryDirectory(prefix="cios-api-only-") as tmp:
        state = Path(tmp) / "workspace"
        for domain in ("family", "enterprise"):
            check_domain(python, host, state, domain, args.wheel)
