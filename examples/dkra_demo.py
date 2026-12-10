"""Analyze a DKRA event JSONL file on an enterprise loopback instance."""
import argparse
import json
from getpass import getpass
from pathlib import Path
from urllib.error import HTTPError, URLError
from uuid import uuid4

from private_note import LocalClient


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--version", help="Select an exact version (default: newest permitted version)")
    parser.add_argument("--input", type=Path, default=Path(__file__).resolve().parents[1] /
                        "components/digital-key/example.jsonl",
                        help="UTF-8 dkra-event/1 JSONL (default: bundled synthetic example)")
    args = parser.parse_args()
    client = LocalClient(args.port)
    try:
        if client.request("/api/session").get("trustDomain") != "enterprise":
            parser.exit(1, "Select the enterprise service port.\n")
        client.login(args.username, getpass("Enterprise account password: "))
        try:
            components = client.request("/api/components")["components"]
            permitted = [c for c in components if c["manifest"]["spec"]["adapter"] == "dkra-events-macos/v1"
                         and (args.version is None or c["manifest"]["metadata"]["version"] == args.version)]
            item = max(permitted, key=lambda c: tuple(map(int, c["manifest"]["metadata"]["version"].split("."))),
                       default=None)
            if item is None:
                parser.exit(1, "No permitted DKRA component.\n")
            try:
                with args.input.open("rb") as stream:
                    # Up to 2,000 Unicode characters; preserve line endings for the evidence digest.
                    raw = stream.read(8001)
                text = raw.decode("utf-8")
            except (OSError, UnicodeDecodeError):
                parser.exit(1, "Cannot read a UTF-8 JSONL file.\n")
            if not text.strip() or len(text) > 2000:
                parser.exit(1, "Supply a nonempty JSONL file of at most 2,000 characters.\n")
            space = client.request("/api/me")["space"]
            root = f"/api/spaces/{space}"
            resource = client.request(root + "/resources", {"text": text})["id"]
            run = client.request(f"{root}/components/{item['id']}/runs",
                                 {"resource": resource, "requestId": str(uuid4())})
            if run["artifact"]:
                artifact = client.request(f"{root}/resources/{run['artifact']}")
                run["output"] = json.loads(artifact["text"])
            print(json.dumps(run, indent=2))
            return 0 if run["status"] == "succeeded" else 1
        finally:
            client.request("/api/logout", {})
    except HTTPError as exc:
        with exc:
            parser.exit(1, f"CIOS returned HTTP {exc.code}\n")
    except URLError:
        parser.exit(1, "Cannot connect to the enterprise loopback service.\n")


if __name__ == "__main__":
    raise SystemExit(main())
