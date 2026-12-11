"""Read one private file in the DKRA sandbox. Only a replay-checked report leaves it."""
import html  # Preload the wheel renderer's stdlib dependencies before confine().
import json
import re
import resource
import secrets
import sys
import tempfile  # Used by dkra.evidence after the stdlib directory is inaccessible.
from pathlib import Path

# -I excludes the script directory. Import only the trusted sibling before confinement.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from dkra_worker import confine
from file_evidence import file_evidence
from mobile_file_evidence import mobile_evidence
from scenario_replay import scan
sys.path.pop(0)


def main():
    job = Path.cwd().resolve()
    key = secrets.token_bytes(32)
    resource.setrlimit(resource.RLIMIT_CPU, (25, 25))
    resource.setrlimit(resource.RLIMIT_FSIZE, (8 << 20, 8 << 20))
    try:
        confine(job)
    except (RuntimeError, OSError):
        return {"error": "ISOLATION_UNAVAILABLE"}
    sys.path.insert(0, str(job / "package"))
    from dkra.engine import analyze
    from dkra.evidence import verify
    from dkra.html_report import html_report
    from dkra.render import markdown_body

    source = next(job.glob("input.*"))
    try:
        report = analyze(source, key)
        evidence = file_evidence(source, report)
        mobile = mobile_evidence(source) if source.suffix == ".log" else None
        flow_file = job / "scenarios.json"
        flows = json.loads(flow_file.read_bytes()) if flow_file.is_file() else []
        replay = scan(source, flows) if flows and source.suffix == ".log" else {}
        if replay:
            if scan(source, flows) != replay:
                return {"state":"mismatch"}
            evidence["scenarioMatches"] = replay
        if not report["event_count"] and not evidence["observations"] and not mobile and not replay:
            return {"state": "unmatched"}
        if not verify(report, source, key)["ok"]:
            return {"state": "mismatch"}
        if mobile:
            if mobile_evidence(source) != mobile:
                return {"state": "mismatch"}
            evidence["mobile"] = mobile
            first = next((row for row in mobile["findings"] if row["kind"] in ("异常", "非零返回", "业务状态")), None)
            if first and (not evidence["first"] or first["line"] < evidence["first"]["line"]):
                evidence["first"] = first
        document = html_report(report, markdown_body(report))
        # DKRA's directory layout has three companion links. This deliverable is a single offline file.
        document = re.sub(r'<nav aria-label="报告文件">.*?</nav>', '<p>重放核验通过 · Digital Key 0.5.0</p>',
                          document, count=1, flags=re.DOTALL)
        rules = sorted({rule["id"] for session in report["sessions"] for rule in session["candidates"]})
        return {"state": "complete", "digest": report["log_sha256"], "events": report["event_count"],
                "sessions": len(report["sessions"]), "rules": rules, "html": document, "evidence": evidence}
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        return {"error": "INVALID_INPUT"}


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False))
