"""Read-only sharing. Every shared read checks both memberships and the live grant."""
from datetime import timedelta
from uuid import UUID

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from cios.api import endpoint, fields, reply
from cios.models import AuditEvent, AvailabilityActivity, GroupTask, Membership, MissionSeat, ReadGrant, Resource, SharedWorkspace, Space


def identifier(value):
    try:
        return UUID(value)
    except ValueError:
        return None


def active_members():
    return Membership.objects.filter(accepted_at__isnull=False, ended_at__isnull=True,
                                     user__is_active=True)


def accessible_grants(user):
    return ReadGrant.objects.filter(
        issuer__workspace_id=F("recipient__workspace_id"), resource__deleted_at=None,
        issuer__ended_at__isnull=True, recipient__ended_at__isnull=True,
        issuer__accepted_at__isnull=False, recipient__accepted_at__isnull=False,
        issuer__user__is_active=True, recipient__user__is_active=True,
        resource__space__owner_id=F("issuer__user_id"),
        revoked_at__isnull=True, expires_at__gt=timezone.now(),
    ).filter(Q(issuer__user=user) | Q(recipient__user=user))


def live_grants(space_id, user):
    return accessible_grants(user).filter(issuer__workspace_id=space_id)


def grant_info(grant):
    return {"id": grant.pk, "resource": grant.resource_id, "issuer": grant.issuer_id,
            "recipient": grant.recipient_id, "expires": grant.expires_at}


@endpoint("group", ["GET", "POST"])
@transaction.atomic
def groups(request):
    if request.method == "GET":
        rows = active_members().filter(user=request.user).order_by("workspace_id").values(
            "workspace_id", "workspace__name", "workspace__owner_id", "id")
        return reply(request, "group.list", 200, {"groups": [
            {"id": row["workspace_id"], "name": row["workspace__name"], "membership": row["id"],
             "isOwner": row["workspace__owner_id"] == request.user.pk}
            for row in rows]})
    data = fields(request, ("name",))
    if not data or not data["name"].strip() or len(data["name"]) > 100:
        return reply(request, "group.create", 400)
    group = SharedWorkspace.objects.create(owner=request.user, name=data["name"].strip())
    member = Membership.objects.create(workspace=group, user=request.user, accepted_at=timezone.now())
    return reply(request, "group.create", 201, {"id": group.pk, "membership": member.pk},
                 space_id=group.pk, member_id=member.pk)


@endpoint("invite.list", ["GET"])
def invitations(request):
    pending = Membership.objects.filter(user=request.user, ended_at__isnull=True,
                                        accepted_at__isnull=True).select_related("workspace__owner")
    return reply(request, "invite.list", 200, {"invitations": [
        {"membership": m.pk, "group": m.workspace_id, "name": m.workspace.name,
         "inviter": m.workspace.owner.username} for m in pending]})


@endpoint("group.members", ["GET", "POST"])
@transaction.atomic
def members(request, space_id):
    caller = active_members().select_related("workspace").filter(workspace_id=space_id,
                                                                user=request.user).first()
    if caller is None:
        return reply(request, "group.members", 404)
    group = caller.workspace
    if request.method == "GET":
        roster = Membership.objects.filter(workspace=group, ended_at__isnull=True)
        if "members.invite" not in caller.permissions:
            roster = roster.filter(accepted_at__isnull=False)
        return reply(request, "member.list", 200, {"canAssignRoles": "roles.assign" in caller.permissions, "members": [
            {"id": m.pk, "username": m.user.username, "accepted": m.accepted_at is not None, "role": m.effective_role}
            for m in roster.select_related("user", "workspace").order_by("id")]})
    if "members.invite" not in caller.permissions:
        return reply(request, "member.invite", 403)
    data = fields(request, ("address",))
    if not data:
        return reply(request, "member.invite", 400)
    target = Space.objects.filter(pk=identifier(data["address"]), owner__is_active=True).first()
    if target is None:
        return reply(request, "member.invite", 404)
    member, created = Membership.objects.get_or_create(
        workspace=group, user_id=target.owner_id, ended_at=None)
    return reply(request, "member.invite", 201 if created else 200, {"membership": member.pk},
                 member_id=member.pk)


@endpoint("member.accept", ["POST"])
@transaction.atomic
def accept(request, space_id, member_id):
    member = Membership.objects.filter(pk=member_id, workspace_id=space_id, user=request.user,
                                       ended_at__isnull=True).first()
    if member is None:
        return reply(request, "member.accept", 404)
    if member.accepted_at is None:
        member.accepted_at = timezone.now()
        member.save(update_fields=["accepted_at"])
    return reply(request, "member.accept", 200, {"membership": member.pk})


@endpoint("member.remove", ["POST"])
@transaction.atomic
def remove(request, space_id, member_id):
    member = Membership.objects.filter(pk=member_id, workspace_id=space_id).filter(
        Q(user=request.user) | Q(workspace__owner=request.user)).select_related("workspace").first()
    if member is None:
        return reply(request, "member.remove", 404)
    if member.workspace.owner_id == member.user_id:
        return reply(request, "member.remove", 403)
    if member.ended_at is None:
        member.ended_at = timezone.now()
        member.save(update_fields=["ended_at"])
        ReadGrant.objects.filter(Q(issuer=member) | Q(recipient=member),
                                 revoked_at__isnull=True).update(revoked_at=member.ended_at)
        AvailabilityActivity.objects.filter(Q(creator=member) | Q(partner=member)).delete()
        MissionSeat.withdraw_where(Q(member=member) | Q(mission__creator=member))
        pending = GroupTask.objects.filter(workspace_id=space_id, assignee=member, state__in=["offered", "accepted"])
        ids = list(pending.values_list("pk", flat=True))
        pending.update(assignee=None, state="open", revision=F("revision") + 1)
        AuditEvent.objects.bulk_create([
            AuditEvent(actor=request.user, action="group.task.unassign", method="POST", status=200,
                       space_ref=space_id, member_ref=member_id, item_ref=task_id) for task_id in ids
        ])
    return reply(request, "member.remove", 200, {"ok": True})


@endpoint("group.grants", ["GET", "POST"])
@transaction.atomic
def grants(request, space_id):
    issuer = active_members().filter(workspace_id=space_id, user=request.user).first()
    if issuer is None:
        return reply(request, "group.grants", 404)
    if request.method == "GET":
        return reply(request, "grant.list", 200, {"grants": [
            grant_info(g) for g in live_grants(space_id, request.user).order_by("pk")]})
    data = fields(request, ("resource", "recipient"))
    if not data:
        return reply(request, "grant.create", 400)
    item = Resource.objects.filter(pk=identifier(data["resource"]), space__owner=request.user,
                                   deleted_at=None).first()
    receiver = active_members().filter(
        pk=identifier(data["recipient"]), workspace_id=space_id,
    ).exclude(pk=issuer.pk).first()
    if item is None or receiver is None:
        return reply(request, "grant.create", 404)
    now = timezone.now()
    ReadGrant.objects.filter(resource=item, recipient=receiver, revoked_at=None,
                             expires_at__lte=now).update(revoked_at=now)
    grant, created = ReadGrant.objects.get_or_create(
        resource=item, recipient=receiver, revoked_at=None,
        defaults={"issuer": issuer, "expires_at": now + timedelta(days=30)},
    )
    return reply(request, "grant.create", 201 if created else 200, grant_info(grant),
                 resource_id=item.pk, member_id=receiver.pk, grant_id=grant.pk)


@endpoint("grant.read", ["GET"])
@transaction.atomic
def shared_read(request, space_id, grant_id):
    grant = live_grants(space_id, request.user).filter(pk=grant_id).select_related("resource").first()
    if grant is None:
        return reply(request, "grant.read", 404)
    return reply(request, "grant.read", 200, {"id": grant.resource_id, "text": grant.resource.text},
                 resource_id=grant.resource_id)


@endpoint("grant.revoke", ["POST"])
@transaction.atomic
def revoke(request, space_id, grant_id):
    grant = ReadGrant.objects.filter(pk=grant_id, issuer__workspace_id=space_id,
                                     issuer__user=request.user, issuer__ended_at__isnull=True).first()
    if grant is None:
        return reply(request, "grant.revoke", 404)
    if grant.revoked_at is None:
        grant.revoked_at = timezone.now()
        grant.save(update_fields=["revoked_at"])
    return reply(request, "grant.revoke", 200, {"ok": True},
                 resource_id=grant.resource_id, member_id=grant.recipient_id)
