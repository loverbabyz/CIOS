from django.conf import settings
from django.urls import path

from cios_app.family import availability, group_tasks, personal, personal_agents, reminders

urlpatterns = [
    path("api/groups/<uuid:space_id>/tasks", group_tasks.collection),
    path("api/groups/<uuid:space_id>/tasks/<uuid:item_id>", group_tasks.detail),
    *[path(f"api/groups/<uuid:space_id>/tasks/<uuid:item_id>/{action}", group_tasks.transition,
           {"action": action}) for action in group_tasks.TRANSITIONS],
    path("api/spaces/<uuid:space_id>/resources/<uuid:resource_id>/delete", personal.delete_source),
    path("api/spaces/<uuid:space_id>/tasks", personal.tasks),
    path("api/spaces/<uuid:space_id>/tasks/<uuid:item_id>/reminders", reminders.draft),
    path("api/spaces/<uuid:space_id>/reminders", reminders.collection),
    path("api/spaces/<uuid:space_id>/reminders/inbox", reminders.inbox),
    path("api/spaces/<uuid:space_id>/reminders/<uuid:reminder_id>", reminders.detail),
    *[path(f"api/spaces/<uuid:space_id>/reminders/<uuid:reminder_id>/{action}", reminders.change,
           {"action": action}) for action in ("confirm", "pause", "resume", "revoke")],
    path("api/spaces/<uuid:space_id>/tasks/<uuid:item_id>/complete", personal.complete_task),
    path("api/spaces/<uuid:space_id>/tasks/<uuid:item_id>/forget", personal.forget_task),
    path("api/spaces/<uuid:space_id>/library", personal.library),
    path("api/spaces/<uuid:space_id>/library/search", personal.search),
    path("api/spaces/<uuid:space_id>/library/<uuid:item_id>", personal.read_entry),
    path("api/spaces/<uuid:space_id>/library/<uuid:item_id>/forget", personal.forget_entry),
]

if not settings.ENTERPRISE:
    urlpatterns += [
        path("api/groups/<uuid:space_id>/activities", availability.collection),
        path("api/groups/<uuid:space_id>/activities/<uuid:item_id>", availability.detail),
        *[path(f"api/groups/<uuid:space_id>/activities/<uuid:item_id>/{action}", availability.change,
               {"action": action}) for action in ("select", "consent", "withdraw", "compute")],
        *[path(f"api/groups/<uuid:space_id>/activities/<uuid:item_id>/first-slot/{action}",
               personal_agents.exchange, {"action": action}) for action in ("offer", "accept", "result", "revoke")],
    ]
