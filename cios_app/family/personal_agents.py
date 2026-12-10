"""In-process personal-agent messages for one capability, the first common half-hour."""
from django.db import transaction

from cios.api import endpoint, fields, reply
from cios_app.family.availability import delegation_message, lookup, today
from cios.models import FirstSlotDelegation


def answer_first_slot(delegation, activity):
    # Called only on delivery accepted by the addressed member, inside the same transaction.
    overlap = activity.creator_slots & activity.partner_slots
    # Midnight is the highest bit in the existing 48-slot wire format.
    delegation.answer_slot = 48 - overlap.bit_length() if overlap else None
    delegation.state = "answered"
    delegation.save(update_fields=["state", "answer_slot"])


@endpoint("agent.delegation", ["POST"])
@transaction.atomic
def exchange(request, space_id, item_id, action):
    member, activity = lookup(request, space_id, item_id)
    event = "agent." + action
    if activity is None:
        return reply(request, event, 404)
    delegation = FirstSlotDelegation.objects.filter(activity=activity, revision=activity.revision).first()

    def respond(status, data=None):
        return reply(request, event, status, data, member_id=member.pk, activity_revision=activity.revision,
                     grant_id=delegation.pk if delegation else None)

    data = fields(request, ("revision",))
    if not data:
        return respond(400)
    if data["revision"] != str(activity.revision) or (activity.day < today() and action != "revoke"):
        return respond(409)
    creator = member.pk == activity.creator_id
    if action == "offer":
        if activity.creator_slots is None or activity.partner_slots is None:
            return respond(409)
        if delegation is None:
            delegation = FirstSlotDelegation.objects.create(activity=activity, revision=activity.revision,
                                                           from_creator=creator)
            return respond(201, delegation_message(activity, delegation, member))
        if delegation.from_creator != creator or delegation.state == "revoked":
            return respond(409)
    elif delegation is None:
        return respond(404)
    elif action == "accept":
        if creator == delegation.from_creator:
            return respond(403)
        if delegation.state == "revoked":
            return respond(409)
        if delegation.state == "offered":
            answer_first_slot(delegation, activity)
            return respond(201, delegation_message(activity, delegation, member))
    elif action == "result":
        if delegation.state != "answered":
            return respond(409)
        return respond(200, {"id": delegation.pk, "firstSlot": delegation.answer_slot})
    elif action == "revoke" and delegation.state != "revoked":
        delegation.state = "revoked"
        delegation.answer_slot = None
        delegation.save(update_fields=["state", "answer_slot"])
    return respond(200, delegation_message(activity, delegation, member))
