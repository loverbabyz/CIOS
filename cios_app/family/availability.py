"""Personal-domain, two-person computation for one family activity."""
import re
from datetime import date, timedelta, timezone

from django.db import transaction
from django.db.models import Q
from django.utils.timezone import now

from cios.api import endpoint, fields, reply
from cios.models import AvailabilityActivity, FirstSlotDelegation
from cios_app.spaces.sharing import active_members, identifier


def today():
    return now().astimezone(timezone(timedelta(hours=8))).date()


def visible(member):
    live = active_members().filter(workspace_id=member.workspace_id)
    return AvailabilityActivity.objects.filter(
        Q(creator=member) | Q(partner=member), creator__in=live, partner__in=live,
    ).select_related("creator__user", "partner__user")


def delegation_message(activity, delegation, member):
    sender, recipient = activity.creator_id, activity.partner_id
    if not delegation.from_creator:
        sender, recipient = recipient, sender
    return {"id": delegation.pk, "capability": "availability.first-half-hour/v1",
            "sender": sender, "recipient": recipient, "revision": str(delegation.revision),
            "state": delegation.state, "outgoing": member.pk == sender}


def info(activity, member, *, with_slots=False):
    creator = member.pk == activity.creator_id
    own = activity.creator_slots if creator else activity.partner_slots
    both_saved = activity.creator_slots is not None and activity.partner_slots is not None
    result = {
        "id": activity.pk, "title": activity.title, "day": activity.day,
        "partner": (activity.partner if creator else activity.creator).user.username,
        "revision": str(activity.revision), "bothSaved": both_saved,
        "consented": activity.creator_consent if creator else activity.partner_consent,
        "partnerConsented": activity.partner_consent if creator else activity.creator_consent,
        "expired": activity.day < today(),
    }
    if with_slots:
        result["ownSlots"] = None if own is None else format(own, "048b")
        delegation = FirstSlotDelegation.objects.filter(activity=activity, revision=activity.revision).first()
        result["delegation"] = delegation_message(activity, delegation, member) if delegation else None
    return result


@endpoint("activity.list", ["GET", "POST"])
@transaction.atomic
def collection(request, space_id):
    member = active_members().filter(workspace_id=space_id, user=request.user).first()
    action = "activity.list" if request.method == "GET" else "activity.create"
    if member is None:
        return reply(request, action, 404)
    if request.method == "GET":
        rows = visible(member).order_by("day", "pk")
        return reply(request, action, 200, {"activities": [info(a, member) for a in rows]})
    data = fields(request, ("title", "day", "partner", "requestId"))
    if not data or not data["title"].strip() or len(data["title"]) > 100:
        return reply(request, action, 400)
    key = identifier(data["requestId"])
    try:
        day = date.fromisoformat(data["day"])
    except ValueError:
        return reply(request, action, 400)
    if not key or day.isoformat() != data["day"] or day < today():
        return reply(request, action, 400)
    partner = active_members().filter(pk=identifier(data["partner"]), workspace_id=space_id).exclude(pk=member.pk).first()
    if partner is None:
        return reply(request, action, 404)
    title = data["title"].strip()
    activity, created = AvailabilityActivity.objects.get_or_create(
        creator=member, request_key=key, defaults={"partner": partner, "day": day, "title": title})
    if (activity.partner_id, activity.day, activity.title) != (partner.pk, day, title):
        return reply(request, action, 409)
    return reply(request, action, 201 if created else 200, info(activity, member),
                 item_id=activity.pk, member_id=member.pk, activity_revision=activity.revision)


def lookup(request, space_id, item_id):
    member = active_members().filter(workspace_id=space_id, user=request.user).first()
    return member, visible(member).filter(pk=item_id).first() if member else None


@endpoint("activity.read", ["GET"])
@transaction.atomic
def detail(request, space_id, item_id):
    member, activity = lookup(request, space_id, item_id)
    if activity is None:
        return reply(request, "activity.read", 404)
    return reply(request, "activity.read", 200, info(activity, member, with_slots=True),
                 member_id=member.pk, activity_revision=activity.revision)


@endpoint("activity.change", ["POST"])
@transaction.atomic
def change(request, space_id, item_id, action):
    member, activity = lookup(request, space_id, item_id)
    event = "activity." + action
    if activity is None:
        return reply(request, event, 404)

    def respond(status, payload=None):
        return reply(request, event, status, payload, member_id=member.pk, activity_revision=activity.revision)

    data = fields(request, ("revision", "slots") if action == "select" else ("revision",))
    if not data or (action == "select" and not re.fullmatch("[01]{48}", data["slots"])):
        return respond(400)
    if data["revision"] != str(activity.revision) or (activity.day < today() and action != "withdraw"):
        return respond(409)
    role = "creator" if member.pk == activity.creator_id else "partner"
    own_slots = role + "_slots"
    if action == "compute":
        if not (activity.creator_consent and activity.partner_consent):
            return respond(409, {"error": "authorization_required"})
        return respond(200, {"overlap": format(activity.creator_slots & activity.partner_slots, "048b")})
    if action == "consent":
        if activity.creator_slots is None or activity.partner_slots is None:
            return respond(409)
        setattr(activity, role + "_consent", True)
        activity.save(update_fields=[role + "_consent"])
    else:
        slots = int(data["slots"], 2) if action == "select" else None
        if getattr(activity, own_slots) != slots:
            FirstSlotDelegation.objects.filter(activity=activity).delete()
            setattr(activity, own_slots, slots)
            activity.creator_consent = activity.partner_consent = False
            activity.revision += 1
            activity.save(update_fields=[own_slots, "revision", "creator_consent", "partner_consent"])
    return respond(200, info(activity, member, with_slots=True))
