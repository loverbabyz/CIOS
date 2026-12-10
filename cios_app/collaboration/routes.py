from django.urls import path

from cios_app.collaboration import missions, native_chat, planning
from cios_app.diagnostics import diagnostic_agents, diagnostic_goals, diagnostic_retests

urlpatterns = [
    path("api/groups/<uuid:space_id>/desktop-chats", native_chat.open_chat),
    path("api/groups/<uuid:space_id>/diagnoses/dispatch", diagnostic_agents.dispatch),
    path("api/groups/<uuid:space_id>/diagnoses/preview", diagnostic_goals.preview),
    path("api/groups/<uuid:space_id>/diagnoses/publish", diagnostic_goals.publish),
    path("api/groups/<uuid:space_id>/missions/<uuid:item_id>/diagnosis/authorize", diagnostic_goals.authorize),
    path("api/groups/<uuid:space_id>/missions/<uuid:item_id>/diagnosis/retest", diagnostic_retests.create),
    path("api/groups/<uuid:space_id>/missions/<uuid:item_id>/diagnosis/request-recheck", diagnostic_goals.request_recheck),
    path("api/spaces/<uuid:space_id>/mission-inbox", missions.inbox),
    path("api/groups/<uuid:space_id>/plans/preview", planning.preview),
    path("api/groups/<uuid:space_id>/plans/publish", planning.publish),
    path("api/groups/<uuid:space_id>/missions/<uuid:item_id>/agent/dispatch", planning.dispatch),
    path("api/groups/<uuid:space_id>/missions/<uuid:item_id>/agent/request-changes", planning.request_changes),
    *[path(f"api/groups/<uuid:space_id>/missions/<uuid:item_id>/agent/{op}", planning.action, {"operation": op})
      for op in ("authorize", "execute", "share", "resume")],
    path("api/groups/<uuid:space_id>/missions", missions.collection),
    path("api/groups/<uuid:space_id>/missions/<uuid:item_id>", missions.report),
    *[path(f"api/groups/<uuid:space_id>/missions/<uuid:item_id>/{action}", missions.change, {"action": action})
      for action in ("contribute", "withdraw", "close", "accept-report")],
]
