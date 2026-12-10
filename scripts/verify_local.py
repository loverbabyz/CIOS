"""Run the complete local release gate using only disposable synthetic state."""
import argparse
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path, help="Reviewed Digital Key 0.5.0 wheel")
    parser.add_argument("--previous-wheel", required=True, type=Path, help="Reviewed Digital Key 0.2.0 wheel")
    parser.add_argument("--with-model", action="store_true", help="Include real GGUF inference and browser model workflow")
    args = parser.parse_args()
    current, prior = (str(p.resolve(strict=True)) for p in (args.wheel, args.previous_wheel))
    python = str(ROOT / ".venv/bin/python")
    commands = [[python, "manage.py", *args] for args in (["check"], ["makemigrations", "--check", "--dry-run"],
                                                          ["test", "cios", "-v", "1"])]
    commands += [[python, f"tests/{name}.py"] for name in (
        "smoke", "smoke_personal", "smoke_groups", "smoke_releases", "smoke_reminders", "smoke_family_install")]
    commands += [[python, "tests/smoke_dkra.py", "--wheel", current, "--previous-wheel", prior],
                 [python, "tests/smoke_enterprise_install.py", "--wheel", current],
                 [str(ROOT / "体验协作工作台.command"), "--verify"], ["node", "tests/browser_family.cjs"]]
    if args.with_model:
        commands.extend([[str(ROOT / "体验验收补正.command"), "--verify"], [str(ROOT / "体验三人会签.command"), "--verify"],
                         ["node", "tests/browser_decision.cjs"],
                         [str(ROOT / "体验议案任务.command"), "--verify"], ["node", "tests/browser_decision.cjs", "--action"],
                         [str(ROOT / "体验并行子任务.command"), "--verify"], ["node", "tests/browser_decision.cjs", "--parallel"],
                         [str(ROOT / "体验议案漏项补正.command"), "--verify"], ["node", "tests/browser_decision.cjs", "--coverage"],
                         [str(ROOT / "体验企业诊断协作.command"), "--wheel", current, "--verify"],
                         ["node", "tests/browser_decision.cjs", "--diagnostic", "--wheel", current],
                         [str(ROOT / "体验自然语言诊断.command"), "--wheel", current, "--verify"],
                         ["node", "tests/browser_decision.cjs", "--diagnostic-goal", "--wheel", current],
                         ["node", "tests/browser_decision.cjs", "--diagnostic-agents", "--wheel", current],
                         ["node", "tests/browser_decision.cjs", "--scheduler", "--wheel", current],
                         [python, "tests/smoke_agent_recovery.py"]])
    with tempfile.TemporaryDirectory(prefix="cios-release-check-") as state:
        env = dict(os.environ, CIOS_STATE_DIR=state, CIOS_SECRET_KEY=secrets.token_urlsafe(40),
                   CIOS_TEST_MODEL="1" if args.with_model else "0", CIOS_TRUST_DOMAIN="local", CIOS_TEST_PYTHON=python, PYTHONDONTWRITEBYTECODE="1")
        for command in commands:
            print("检查", " ".join(command), flush=True)
            result = subprocess.run(command, cwd=ROOT, env=env)
            if result.returncode:
                sys.exit(result.returncode)
    print(f"本机验收通过，共 {len(commands)} 组检查。")


if __name__ == "__main__":
    main()
