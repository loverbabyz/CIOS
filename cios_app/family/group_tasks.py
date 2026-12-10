"""Group-owned tasks with private offers bound to accepted memberships."""
from django.db import transaction
from django.db.models import Q

from cios.api import endpoint, fields, reply
from cios.models import GroupTask
from cios_app.spaces.sharing import active_members, identifier


def caller_in(user, space_id):
    return active_members().select_related("workspace").filter(user=user, workspace_id=space_id).first()


def visible_tasks(member):
    tasks = GroupTask.objects.filter(workspace_id=member.workspace_id)
    if member.user_id == member.workspace.owner_id:
        return tasks.filter(Q(assignee_id=None) | Q(assignee__workspace_id=member.workspace_id))
    return tasks.filter(assignee=member).exclude(state="archived")


def info(task):
    return {"id": task.pk, "title": task.title, "state": task.state,
            "assignee": task.assignee_id, "revision": str(task.revision)}


@endpoint("group.tasks", ["GET", "POST"])
@transaction.atomic
def collection(request, space_id):
    member = caller_in(request.user, space_id)
    if member is None:
        return reply(request, "group.tasks", 404)
    if request.method == "GET":
        tasks = visible_tasks(member).order_by("pk")
        return reply(request, "group.task.list", 200, {"tasks": [info(t) for t in tasks]})
    if member.user_id != member.workspace.owner_id:
        return reply(request, "group.task.create", 403)
    data = fields(request, ("title", "requestId"))
    if not data or not data["title"].strip() or len(data["title"]) > 200:
        return reply(request, "group.task.create", 400)
    key = identifier(data["requestId"])
    if key is None:
        return reply(request, "group.task.create", 400)
    title = data["title"].strip()
    task, created = GroupTask.objects.get_or_create(
        workspace=member.workspace, request_key=key, defaults={"title": title})
    if task.title != title:
        return reply(request, "group.task.create", 409)
    return reply(request, "group.task.create", 201 if created else 200, info(task), item_id=task.pk)


@endpoint("group.task.read", ["GET"])
@transaction.atomic
def detail(request, space_id, item_id):
    member = caller_in(request.user, space_id)
    task = visible_tasks(member).filter(pk=item_id).first() if member else None
    if task is None:
        return reply(request, "group.task.read", 404)
    return reply(request, "group.task.read", 200, info(task), member_id=task.assignee_id)


# The URL dispatcher admits only these actions. All state changes serialize with
# membership removal in SQLite IMMEDIATE transactions.
TRANSITIONS = {
    "assign": ({"open"}, "offered"),
    "accept": ({"offered"}, "accepted"),
    "return": ({"offered", "accepted"}, "open"),
    "complete": ({"accepted"}, "done"),
    "archive": ({"done"}, "archived"),
}


@endpoint("group.task.change", ["POST"])
@transaction.atomic
def transition(request, space_id, item_id, action):
    event = "group.task." + action
    member = caller_in(request.user, space_id)
    task = visible_tasks(member).filter(pk=item_id).first() if member else None
    if task is None:
        return reply(request, event, 404)
    if action in {"assign", "archive"} and member.user_id != member.workspace.owner_id:
        return reply(request, event, 403)
    if action in {"accept", "complete"} and member.pk != task.assignee_id:
        return reply(request, event, 403)
    data = fields(request, ("revision", "member") if action == "assign" else ("revision",))
    if not data:
        return reply(request, event, 400)
    from_states, next_state = TRANSITIONS[action]
    if str(task.revision) != data["revision"] or task.state not in from_states:
        return reply(request, event, 409)
    previous_assignee = task.assignee_id
    if action == "assign":
        target = active_members().filter(workspace_id=space_id, pk=identifier(data["member"])).first()
        if target is None:
            return reply(request, event, 404)
        task.assignee = target
    elif action == "return":
        task.assignee = None
    task.state = next_state
    task.revision += 1
    task.save(update_fields=["state", "assignee", "revision"])
    payload = {"ok": True} if action == "return" else info(task)
    return reply(request, event, 200, payload, member_id=task.assignee_id or previous_assignee)
