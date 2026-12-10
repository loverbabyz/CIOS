"""Create and read one synthetic note through the local CIOS HTTP API."""
import argparse
import json
import platform
import sys
from urllib.error import HTTPError
from getpass import getpass
from http.cookiejar import CookieJar
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener


class LocalClient:
    def __init__(self, port=8000, timeout=10):
        self.timeout = timeout
        self.base = f"http://127.0.0.1:{port}"
        self.opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
        self.csrf = ""

    def request(self, path, data=None):
        headers = {"X-CSRFToken": self.csrf, "Content-Type": "application/json"}
        body = None if data is None else json.dumps(data).encode()
        request = Request(self.base + path, data=body, headers=headers)
        with self.opener.open(request, timeout=self.timeout) as response:
            return json.load(response)

    def login(self, username, password):
        self.csrf = self.request("/api/session")["csrfToken"]
        self.csrf = self.request("/api/login", {"username": username, "password": password})["csrfToken"]


def serve_device(port):
    """Read commands on a trusted SSH channel. Session credentials stay in RAM."""
    client = LocalClient(port, timeout=530)
    print(json.dumps({"system": platform.system(), "version": platform.release()}), flush=True)
    for line in sys.stdin:
        msg = json.loads(line)
        if not msg["path"].startswith("/api/"):
            sys.exit(2)
        try:
            reply = client.request(msg["path"], msg.get("body"))
            if "csrfToken" in reply:
                client.csrf = reply["csrfToken"]
            result = {"status": 200, "reply": reply}
        except HTTPError as error:
            result = {"status": error.code, "reply": {}}
        print(json.dumps(result), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("username", nargs="?")
    mode.add_argument("--device-worker", type=int, metavar="PORT")
    args = parser.parse_args()
    if args.device_worker is not None:
        serve_device(args.device_worker)
        sys.exit(0)
    client = LocalClient()
    client.login(args.username, getpass("Password: "))
    try:
        space = client.request("/api/me")["space"]
        collection = f"/api/spaces/{space}/resources"
        resource = client.request(collection, {"text": "Synthetic private note"})["id"]
        print(client.request(f"{collection}/{resource}"))
    finally:
        client.request("/api/logout", {})
