"""Local binding to an explicitly configured, reviewed Digital Key release wheel."""
import hashlib
import io
import json
import os
import stat
import sys
from pathlib import Path
from zipfile import ZipFile

from django.conf import settings

ADAPTER = "dkra-events-macos/v1"
MAX_WHEEL = 131072
MANIFEST_PATH = Path(__file__).resolve().parents[1] / "components" / "digital-key" / "manifest.json"
MANIFESTS = {"0.2.0": MANIFEST_PATH, "0.5.0": MANIFEST_PATH.parent / "0.5.0" / "manifest.json"}
SAMPLE_NAMES = {"example": "synthetic-ble", "example-start": "synthetic-ble-start"}


def sample_text(name):
    filename = "retest.jsonl" if name == "synthetic-ble-start" else "example.jsonl"
    return (MANIFEST_PATH.parent / filename).read_text(encoding="utf-8")


def reviewed_manifest(candidate):
    if not isinstance(candidate, dict) or not isinstance(candidate.get("metadata"), dict):
        return None
    version = candidate["metadata"].get("version")
    if not isinstance(version, str) or version not in MANIFESTS:
        return None
    expected = json.loads(MANIFESTS[version].read_text(encoding="utf-8"))
    if json.dumps(candidate, sort_keys=True) == json.dumps(expected, sort_keys=True):
        return expected
    return None


def package_bytes(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise OSError("Expected a regular wheel file")
        return stream.read(MAX_WHEEL + 1)


def checked_wheel(component):
    contract = reviewed_manifest(component.manifest)
    if (settings.CIOS_TRUST_DOMAIN != "enterprise" or sys.platform != "darwin"
            or contract is None or component.digest != contract["spec"]["packageSha256"]):
        return {"error": "PROFILE_UNAVAILABLE"}
    if not settings.CIOS_DKRA_WHEEL:
        return {"error": "PACKAGE_UNAVAILABLE"}
    try:
        path = Path(settings.CIOS_DKRA_WHEEL)
        if path.is_dir():
            version = contract["metadata"]["version"]
            path = path / f"digital_key_reliability-{version}-py3-none-any.whl"
        wheel = package_bytes(path)
    except OSError:
        return {"error": "PACKAGE_UNAVAILABLE"}
    if hashlib.sha256(wheel).hexdigest() != component.digest:
        return {"error": "INTEGRITY_FAILURE"}
    return wheel


def unpack(directory, wheel):
    with ZipFile(io.BytesIO(wheel)) as archive:
        archive.extractall(directory / "package", [n for n in archive.namelist() if n.startswith("dkra/")])


def run(component, text, authorized, supervise):
    wheel = checked_wheel(component)
    if isinstance(wheel, dict):
        return wheel
    if len(text) > 2000 or not text.strip():
        return {"error": "INVALID_INPUT"}

    def prepare(directory):
        # Extract only the reviewed package from the exact bytes whose digest was checked.
        unpack(directory, wheel)
        (directory / "input.jsonl").write_bytes(text.encode("utf-8"))

    result = supervise(Path(__file__).with_name("dkra_worker.py"), b"", authorized, prepare)
    if "error" in result:
        return result
    if (result.get("schema") != "cios.dkra-summary/v1" or result.get("reportSchema") != 1
            or result.get("logSha256") != hashlib.sha256(text.encode("utf-8")).hexdigest()
            or len(json.dumps(result)) > 2000):
        return {"error": "INVALID_OUTPUT"}
    return result


def shared_metrics(payload):
    return {k: payload[k] for k in ("eventCount", "sessionCount") if type(payload.get(k)) is int}
