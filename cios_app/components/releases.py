"""The release history is local to one instance. Only exact-version permits allow invocation."""
from django.conf import settings
from django.db.models import F, OuterRef, Subquery

from cios.api import endpoint, reply
from cios.models import ComponentRelease


def history():
    return ComponentRelease.objects.filter(
        name=F("component__name"), component__manifest__spec__trustDomain=settings.CIOS_TRUST_DOMAIN,
    ).select_related("component").defer("component__wasm")


def release_info(release):
    component = release.component
    return {"id": release.pk, "name": release.name, "revision": release.revision, "component": component.pk,
            "version": component.version, "sha256": component.digest, "publishedAt": release.created_at,
            "restoredFrom": release.restored_from_id}


def compatible(current, target):
    def contract(item):
        manifest = item.manifest
        # The package digest identifies the binary; all profile and permission fields still have to match.
        spec = {k: v for k, v in manifest["spec"].items() if k != "packageSha256"}
        return (item.name, item.version.split(".")[0], manifest["apiVersion"], manifest["kind"], spec)
    return contract(current) == contract(target)


@endpoint("release.list", ["GET"])
def catalog(request):
    latest = history().filter(name=OuterRef("name")).order_by("-revision").values("pk")[:1]
    releases = history().filter(pk=Subquery(latest), component__invocationpermit__user=request.user,
                                component__invocationpermit__revoked_at=None).order_by("name")
    return reply(request, "release.list", 200, {"releases": [release_info(r) for r in releases]})
