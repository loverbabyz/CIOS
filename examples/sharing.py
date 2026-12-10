"""Use the CIOS sharing API from a local terminal."""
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
    actions = parser.add_subparsers(dest="command", required=True)
    group = "/api/groups/{group}"
    membership = group + "/members/{member}"
    grant = group + "/grants/{grant}"
    task = group + "/tasks/{task}"
    # Each entry describes the validated positional arguments, path, and JSON body.
    # None selects GET. An empty tuple sends POST with an empty object.
    routes = {
        "address": ((), "/api/me", None),
        "groups": ((), "/api/groups", None),
        "group-create": (("name",), "/api/groups", ("name",)),
        "members": (("group",), group + "/members", None),
        "invite": (("group", "address"), group + "/members", ("address",)),
        "invitations": ((), "/api/invitations", None),
        "accept": (("group", "member"), membership + "/accept", ()),
        "remove": (("group", "member"), membership + "/remove", ()),
        "grants": (("group",), group + "/grants", None),
        "share": (("group", "resource", "recipient"), group + "/grants", ("resource", "recipient")),
        "read": (("group", "grant"), grant, None),
        "revoke": (("group", "grant"), grant + "/revoke", ()),
        "task-new": (("group",), group + "/tasks", ()),
        "task-list": (("group",), group + "/tasks", None),
        "task-read": (("group", "task"), task, None),
        "task-assign": (("group", "task", "revision", "member"), task + "/assign", ("revision", "member")),
        "task-accept": (("group", "task", "revision"), task + "/accept", ("revision",)),
        "task-return": (("group", "task", "revision"), task + "/return", ("revision",)),
        "task-complete": (("group", "task", "revision"), task + "/complete", ("revision",)),
        "task-archive": (("group", "task", "revision"), task + "/archive", ("revision",)),
    }
    for name, (arguments, _, _) in routes.items():
        command = actions.add_parser(name)
        for arg in arguments:
            command.add_argument(arg, type={"name": str, "revision": int}.get(arg, UUID))
        if name == "task-new":
            command.add_argument("--request-id", type=UUID, help="Reuse this UUID when retrying a creation request")
    args = parser.parse_args()
    _, route, fields = routes[args.command]
    values = {k: str(v) for k, v in vars(args).items()}
    body = None if fields is None else {k: values[k] for k in fields}
    client = LocalClient(args.port)
    try:
        client.login(args.username, getpass("Password: "))
        try:
            if args.command == "task-new":
                key = str(args.request_id or uuid4())
                print(f"Request ID: {key}\nTask title: ", end="", file=sys.stderr, flush=True)
                body = {"requestId": key, "title": input()}
            result = client.request(route.format_map(values), body)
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
