import hashlib
import json
import re
from pathlib import Path
from uuid import UUID

import wasmtime
from django.conf import settings

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from cios.models import AuditEvent, ComponentVersion, InvocationPermit
from cios.wasm_worker import MAX_MODULE, PROFILE, compile_module
from cios import dkra


def read_file(path, limit):
    with Path(path).open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise CommandError("File exceeds profile size limit")
    return data


def validate_manifest(manifest):
    try:
        name = manifest["metadata"]["id"]
        version = manifest["metadata"]["version"]
        capability = manifest["spec"]["capabilities"][0]["id"]
        for label in (name, capability):
            if not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", label):
                raise ValueError
        if not re.fullmatch(r"(0|[1-9][0-9]{0,8})(\.(0|[1-9][0-9]{0,8})){2}", version):
            raise ValueError
    except (TypeError, KeyError, IndexError, ValueError):
        raise CommandError("Invalid component metadata or capability") from None
    expected = {
        "apiVersion": "cios/v1alpha1", "kind": "Component", "metadata": {"id": name, "version": version},
        "spec": {"adapter": "wasm-text-i32/v1", "trustDomain": "local", "execution": PROFILE,
                 "capabilities": [{"id": capability, "inputSchema": "cios.private-text/v1",
                                   "outputSchema": "cios.signed-integer/v1",
                                   "permissions": ["resource.read.input", "artifact.write.output"]}]},
    }
    if json.dumps(manifest, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise CommandError("Unsupported component profile or permissions")
    return name, version


class Command(BaseCommand):
    help = "Register a local immutable component version or manage a user's invocation permit."

    def add_arguments(self, parser):
        commands = parser.add_subparsers(dest="operation", required=True)
        register = commands.add_parser("register")
        register.add_argument("manifest")
        register.add_argument("module")
        for action in ("allow", "revoke"):
            target = commands.add_parser(action)
            target.add_argument("component", type=UUID)
            target.add_argument("username")

    def handle(self, operation, **options):
        if operation == "register":
            try:
                manifest = json.loads(read_file(options["manifest"], 8192))
                if settings.CIOS_TRUST_DOMAIN == "enterprise":
                    expected = dkra.reviewed_manifest(manifest)
                    if expected is None:
                        raise CommandError("Unsupported enterprise component profile")
                    wheel = read_file(options["module"], dkra.MAX_WHEEL)
                    digest = hashlib.sha256(wheel).hexdigest()
                    if digest != expected["spec"]["packageSha256"]:
                        raise CommandError("Wheel digest does not match the reviewed release")
                    name, version = expected["metadata"]["id"], expected["metadata"]["version"]
                    binary = b""
                else:
                    name, version = validate_manifest(manifest)
                    binary = read_file(options["module"], MAX_MODULE)
                    if not binary.startswith(b"\0asm"):
                        binary = bytes(wasmtime.wat2wasm(binary.decode("utf-8")))
                    compile_module(binary)
                    digest = hashlib.sha256(binary).hexdigest()
            except (OSError, ValueError, RecursionError, wasmtime.WasmtimeError) as exc:
                raise CommandError("Invalid manifest or WebAssembly module") from exc
            with transaction.atomic():
                item, created = ComponentVersion.objects.get_or_create(
                    name=name, version=version, defaults={"manifest": manifest, "wasm": binary, "digest": digest})
                if item.digest != digest or item.manifest != manifest:
                    raise CommandError("This name and version already identify different content")
                AuditEvent.objects.create(action="component.register", component_ref=item.pk,
                                          status=201 if created else 200)
            self.stdout.write(str(item.pk))
            return
        with transaction.atomic():
            user = get_user_model().objects.filter(username=options["username"]).first()
            item = ComponentVersion.objects.filter(pk=options["component"],
                                                   manifest__spec__trustDomain=settings.CIOS_TRUST_DOMAIN).first()
            if user is None or item is None:
                raise CommandError("Unknown local account or component")
            permits = InvocationPermit.objects.filter(component=item, user=user, revoked_at=None)
            if operation == "allow":
                permit, _ = permits.get_or_create(component=item, user=user, revoked_at=None)
            else:
                permit = permits.first()
                if permit:
                    permit.revoked_at = timezone.now()
                    permit.save(update_fields=["revoked_at"])
            AuditEvent.objects.create(action="permit." + operation, component_ref=item.pk,
                                      grant_ref=permit.pk if permit else None, status=200)
        self.stdout.write("ok")
