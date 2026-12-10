"""Manage explicit CIOS private task reminders. Run the dispatcher in a separate terminal."""
import argparse
import json
import sys
from getpass import getpass
from urllib.error import HTTPError, URLError
from uuid import UUID, uuid4

from private_note import LocalClient


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    parser.add_argument("--port", type=int, default=8000)
    actions = parser.add_subparsers(dest="action", required=True)
    draft = actions.add_parser("draft")
    draft.add_argument("task", type=UUID)
    draft.add_argument("--first-at", required=True, help="ISO datetime with explicit UTC offset")
    draft.add_argument("--until", required=True, help="Exclusive end time with explicit UTC offset")
    draft.add_argument("--interval-minutes", required=True, type=int)
    draft.add_argument("--max-runs", required=True, type=int)
    draft.add_argument("--request-id", type=UUID)
    for name in ("show", "confirm", "pause", "resume", "revoke"):
        actions.add_parser(name).add_argument("reminder", type=UUID)
    actions.add_parser("list")
    actions.add_parser("inbox")
    args = parser.parse_args()
    client = LocalClient(args.port)
    try:
        client.login(args.username, getpass("Password: "))
        try:
            space = "/api/spaces/" + client.request("/api/me")["space"]
            root = space + "/reminders"
            if args.action == "draft":
                key = str(args.request_id or uuid4())
                print("Request ID:", key, file=sys.stderr)
                result = client.request(f"{space}/tasks/{args.task}/reminders", {
                    "requestId": key, "firstAt": args.first_at, "expiresAt": args.until,
                    "intervalMinutes": str(args.interval_minutes), "maxRuns": str(args.max_runs)})
            elif args.action in {"list", "inbox"}:
                result = client.request(root if args.action == "list" else root + "/inbox")
            else:
                path = f"{root}/{args.reminder}"
                if args.action == "revoke":
                    result = client.request(path + "/revoke", {})
                else:
                    result = client.request(path)
                    if args.action in {"confirm", "resume"}:
                        print(json.dumps(result, ensure_ascii=False, indent=2), file=sys.stderr)
                        print("核对任务、私人收件箱、时间及次数。输入 确认 以启用：", file=sys.stderr, flush=True)
                        if sys.stdin.readline().strip() != "确认":
                            print("未启用。", file=sys.stderr)
                            return
                    if args.action != "show":
                        result = client.request(path + "/" + args.action, {"revision": result["revision"]})
            print(json.dumps(result, ensure_ascii=False, indent=2))
        finally:
            client.request("/api/logout", {})
    except HTTPError as exc:
        with exc:
            parser.exit(1, f"CIOS returned HTTP {exc.code}\n")
    except URLError:
        parser.exit(1, "Cannot connect to the local CIOS server.\n")


if __name__ == "__main__":
    main()
