"""Use personal tasks, knowledge and memory in a local CIOS space."""
import argparse
import json
import sys
from getpass import getpass
from urllib.error import HTTPError, URLError
from uuid import UUID

from private_note import LocalClient


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    parser.add_argument("--port", type=int, default=8000)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("tasks")
    commands.add_parser("task-add")
    commands.add_parser("entries")
    commands.add_parser("search")
    for name in ("task-complete", "task-forget", "read", "forget"):
        commands.add_parser(name).add_argument("id", type=UUID)
    save = commands.add_parser("save")
    save.add_argument("kind", choices=("knowledge", "memory"))
    save.add_argument("via", choices=("resource", "grant"))
    save.add_argument("source", type=UUID)
    args = parser.parse_args()
    item = getattr(args, "id", None)
    routes = {"tasks": ("tasks", None), "task-add": ("tasks", {}),
              "task-complete": (f"tasks/{item}/complete", {}), "task-forget": (f"tasks/{item}/forget", {}),
              "entries": ("library", None), "search": ("library/search", {}),
              "save": ("library", {}), "read": (f"library/{item}", None), "forget": (f"library/{item}/forget", {})}
    suffix, body = routes[args.command]
    if args.command == "save":
        body = {"kind": args.kind, "via": args.via, "source": str(args.source)}
    client = LocalClient(args.port)
    try:
        client.login(args.username, getpass("Password: "))
        try:
            root = "/api/spaces/" + client.request("/api/me")["space"]
            if args.command in {"search", "task-add"}:
                field = "query" if args.command == "search" else "title"
                print(f"{field}: ", file=sys.stderr, end="", flush=True)
                body = {field: input()}
            print(json.dumps(client.request(f"{root}/{suffix}", body), ensure_ascii=False, indent=2))
        finally:
            client.request("/api/logout", {})
    except HTTPError as exc:
        with exc:
            parser.exit(1, f"CIOS returned HTTP {exc.code}\n")
    except URLError:
        parser.exit(1, "Cannot connect to the local CIOS server.\n")


if __name__ == "__main__":
    main()
