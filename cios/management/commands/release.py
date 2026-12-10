"""Publish and restore immutable, version-specific local releases."""
import json
from uuid import UUID

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction

from cios.models import AuditEvent, ComponentRelease, ComponentVersion
from cios_app.components.releases import compatible, history, release_info


def version_tuple(component):
    return tuple(map(int, component.version.split(".")))


class Command(BaseCommand):
    help = "Inspect or change the current release of a registered component in this instance."

    def add_arguments(self, parser):
        commands = parser.add_subparsers(dest="operation", required=True)
        commands.add_parser("history").add_argument("name")
        publish = commands.add_parser("publish")
        publish.add_argument("component", type=UUID)
        rollback = commands.add_parser("rollback")
        rollback.add_argument("name")
        rollback.add_argument("--to", required=True, type=int, help="Earlier release revision to restore")
        for cmd in (publish, rollback):
            cmd.add_argument("--expect", required=True, type=int, help="Current revision; zero before first release")

    @transaction.atomic
    def handle(self, operation, **opts):
        if operation == "history":
            rows = history().filter(name=opts["name"]).order_by("revision")
            self.stdout.write(json.dumps([release_info(r) for r in rows], cls=DjangoJSONEncoder))
            return
        restored = None
        if operation == "publish":
            target = ComponentVersion.objects.filter(pk=opts["component"],
                manifest__spec__trustDomain=settings.CIOS_TRUST_DOMAIN).first()
            if target is None:
                raise CommandError("Unknown component in this trust domain")
            name = target.name
        else:
            name = opts["name"]
            restored = history().filter(name=name, revision=opts["to"]).first()
            if restored is None:
                raise CommandError("Unknown rollback revision")
            target = restored.component

        current = history().filter(name=name).order_by("-revision").first()
        revision = current.revision if current else 0
        if opts["expect"] != revision:
            raise CommandError("Release changed; inspect history before retrying")
        if current:
            if not compatible(current.component, target):
                raise CommandError("Incompatible major version, capability or execution contract")
            old, new = version_tuple(current.component), version_tuple(target)
            if operation == "publish" and new <= old:
                raise CommandError("Publish requires a higher version")
            if restored and (restored.revision >= revision or new >= old):
                raise CommandError("Rollback requires an earlier release of a lower version")
        release = ComponentRelease.objects.create(name=name, revision=revision + 1, component=target,
                                                   restored_from=restored)
        AuditEvent.objects.create(action="release." + operation, component_ref=target.pk, item_ref=release.pk, status=201)
        self.stdout.write(json.dumps(release_info(release), cls=DjangoJSONEncoder))
