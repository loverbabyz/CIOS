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
            assert live.execute("SELECT count(*) FROM cios_filescenario").fetchone() == (0,)
            assert live.execute("SELECT count(*) FROM cios_filescenariodraft").fetchone() == (0,)
            records = live.execute("SELECT id, workspace_role FROM cios_membership ORDER BY id").fetchall()
            assert len(before) == 2
            assert records == [(id_, "member") for (id_,) in before]
        with service(args, domain, state):
            assert list((folder / "backups").glob("pre-workspace-roles-*.sqlite3")) == backups
        print("0024 upgraded through 0027: checked pre-migration backup, both memberships and restart idempotence")
    print(f"{domain}: session API available, all six page and asset URLs returned JSON 404")


def check_optional_package(python, host, state, wheel):
    """Start empty, race two creations, then explicitly enroll one analyst on the same database."""
    init = [python, "-I", "-B", host, "init", "enterprise", state]
    wrong = state.parent / "invalid.whl"
    wrong.write_bytes(b"synthetic invalid package")
    rejected = subprocess.run([*init, "--wheel", wrong], capture_output=True, text=True, timeout=60)
    domain = state / "enterprise"
    assert rejected.returncode and "摘要不一致" in rejected.stderr and not domain.exists()
    with subprocess.Popen(init, stderr=subprocess.PIPE) as first:
        other = subprocess.run(init, capture_output=True, timeout=60)
        first.communicate(timeout=60)
        assert sorted((first.returncode, other.returncode)) == [0, 1]
    db = domain / "cios.sqlite3"
    config = domain / "config"
    files = [db, *config.iterdir()]
    before = [f.read_bytes() for f in files]
    assert subprocess.run([*init, "--wheel", wheel], capture_output=True, timeout=60).returncode == 1
    assert [f.read_bytes() for f in files] == before and not (domain / "packages").exists()
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        assert conn.execute("SELECT count(*) FROM cios_componentversion").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM cios_invocationpermit").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM cios_membership").fetchone() == (2,)

    probe = """
import shutil, sys
from pathlib import Path
from io import StringIO
sys.path.insert(0, sys.argv[1])
from host import environment
state, wheel = map(Path, sys.argv[2:])
environment(state, 'enterprise')
import django
django.setup()
from django.core.management import call_command
from cios import dkra
from cios.models import Membership
from cios_app.agent_manager.agent_plugins import describe
from cios_app.diagnostics.diagnostic_goals import available
reviewer = Membership.objects.get(user__username='synthetic-reviewer')
def diagnoses():
    return [p for p in describe(reviewer) if p['id'] == 'digital-key-diagnosis']
assert not diagnoses()
packages = state / 'enterprise/packages'
packages.mkdir(mode=0o700)
installed = packages / 'digital_key_reliability-0.5.0-py3-none-any.whl'
shutil.copyfile(wheel, installed)
out = StringIO()
call_command('component', 'register', str(dkra.MANIFESTS['0.5.0']), str(installed), stdout=out)
component = out.getvalue().strip()
assert diagnoses()[0]['canDispatch'] is False
call_command('component', 'allow', component, 'synthetic-analyst', stdout=StringIO())
assert diagnoses()[0]['canDispatch'] and isinstance(dkra.checked_wheel(available()), bytes)
call_command('component', 'revoke', component, 'synthetic-analyst', stdout=StringIO())
assert diagnoses()[0]['canDispatch'] is False
"""
    subprocess.run([python, "-I", "-B", "-c", probe, host.resolve().parent, state, wheel], check=True, timeout=60)
    print("Empty enterprise: invalid package rolled back, concurrent create and retry preserved both accounts; explicit registration, grant and revocation verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--resources", type=Path, help="Exercise the signed app's engine and interpreter")
    args = parser.parse_args()
    python = args.resources / "python/bin/python3.12" if args.resources else sys.executable
    host = args.resources / "engine/desktop/host.py" if args.resources else Path(__file__).with_name("host.py")
    with tempfile.TemporaryDirectory(prefix="cios-api-only-") as tmp:
        state = Path(tmp) / "workspace"
        check_optional_package(python, host, Path(tmp) / "generic", args.wheel.resolve())
        for domain in ("family", "enterprise"):
            check_domain(python, host, state, domain, args.wheel)
