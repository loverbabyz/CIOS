"""Effective permissions of an authenticated user, scoped to each current membership."""
from django.conf import settings
from django.db import transaction

from cios.api import endpoint, fields, reply
from cios.models import Membership, Space
from cios.execution import permitted_components
from cios_app.spaces.sharing import active_members


@endpoint("identity.read", ["GET"])
def identity(request):
    memberships = active_members().filter(user=request.user).select_related("workspace").order_by("workspace__name", "pk")
    personal = Space.objects.filter(owner=request.user).exists()
    return reply(request, "identity.read", 200, {
        "username": request.user.get_username(),
        "domain": "enterprise" if settings.ENTERPRISE else "family",
        "roles": [{"id": "authenticated", "label": "已认证用户"}],
        "permissions": ["space.create", *(["private.read", "private.write"] if personal else [])],
        "spaces": [{"id": m.workspace_id, "name": m.workspace.name, "role": m.effective_role,
                    "permissions": sorted(m.permissions)} for m in memberships],
        "tools": [{"name": p.component.name, "version": p.component.version} for p in permitted_components(request.user)]
    })


@endpoint("member.role", ["POST"])
@transaction.atomic
def assign_role(request, space_id, member_id):
    caller = active_members().filter(workspace_id=space_id, user=request.user).select_related("workspace").first()
    if not caller:
        return reply(request, "member.role", 404)
    if "roles.assign" not in caller.permissions:
        return reply(request, "member.role", 403, member_id=caller.pk)
    target = active_members().filter(workspace_id=space_id, pk=member_id).select_related("workspace").first()
    if not target:
        return reply(request, "member.role", 404)
    if target.effective_role == "owner":
        return reply(request, "member.role", 403, member_id=target.pk)
    data = fields(request, ("role",))
    if not data or data["role"] not in Membership.Role.values:
        return reply(request, "member.role", 400, member_id=target.pk)
    target.workspace_role = data["role"]
    target.save(update_fields=["workspace_role"])
    action = "member.role.delegate" if target.workspace_role == Membership.Role.AGENT_MANAGER else "member.role.revoke"
    return reply(request, action, 200, {"id": target.pk, "role": target.effective_role}, member_id=target.pk)
