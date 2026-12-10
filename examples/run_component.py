"""Invoke an approved component on one private resource through the local API."""
import argparse
import json
import re
from getpass import getpass
from urllib.error import HTTPError, URLError
from uuid import UUID, uuid4

from private_note import LocalClient


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    parser.add_argument("component", help="Fixed version UUID or published component name")
    parser.add_argument("--release", action="store_true", help="Use the component's published name")
    parser.add_argument("resource", type=UUID)
    parser.add_argument("--request-id", type=UUID, default=None, help="Reuse this UUID for a retry")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.release:
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", args.component):
            parser.error("Expected a published component name")
        route = f"releases/{args.component}"
    else:
        try:
            route = f"components/{UUID(args.component)}"
        except ValueError:
            parser.error("Use a version UUID, or pass --release to use a published name")
    client = LocalClient(args.port)
    key = args.request_id or uuid4()
    try:
        client.login(args.username, getpass("Password: "))
        try:
            space = client.request("/api/me")["space"]
            root = f"/api/spaces/{space}"
            run = client.request(f"{root}/{route}/runs",
                                 {"resource": str(args.resource), "requestId": str(key)})
            if run["artifact"]:
                note = client.request(f"{root}/resources/{run['artifact']}")
                run["output"] = json.loads(note["text"])
            print(json.dumps(run, indent=2))
            return 0 if run["status"] == "succeeded" else 1
        finally:
            client.request("/api/logout", {})
    except HTTPError as exc:
        with exc:
            parser.exit(1, f"CIOS returned HTTP {exc.code}. Request ID: {key}\n")
    except URLError:
        parser.exit(1, f"Cannot connect to CIOS. Retry with --request-id {key}\n")


if __name__ == "__main__":
    raise SystemExit(main())
