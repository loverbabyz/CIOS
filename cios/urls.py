from django.urls import path
from django.conf import settings

from . import agent_plugins, capability_router, release_checks
from . import api, host_model, native_chat, decision_plans, decision_tasks, decisions, diagnostic_agents, diagnostic_cases, diagnostic_goals, diagnostic_retests, execution, group_tasks, missions, personal, planning, releases, reminders, sharing, web

urlpatterns = [
    path("api/spaces/<uuid:space_id>/model-preference", host_model.preference),
    path("api/spaces/<uuid:space_id>/offline-models", host_model.offline_catalog),
    path("api/groups/<uuid:space_id>/desktop-chats", native_chat.open_chat),
    path("api/groups/<uuid:space_id>/diagnoses/dispatch", diagnostic_agents.dispatch),
    path("api/groups/<uuid:space_id>/diagnoses/cases/search", diagnostic_cases.search),
    path("api/groups/<uuid:space_id>/diagnoses/cases/<uuid:item_id>/<slug:citation>", diagnostic_cases.source),
    path("api/groups/<uuid:space_id>/capabilities/dispatch", capability_router.dispatch),
    path("api/groups/<uuid:space_id>/agent-plugins", agent_plugins.catalog),
    path("api/groups/<uuid:space_id>/release-role", release_checks.role),
    path("api/groups/<uuid:space_id>/missions/<uuid:item_id>/release/authorize", release_checks.authorize),
    path("api/groups/<uuid:space_id>/diagnoses/preview", diagnostic_goals.preview),
    path("api/groups/<uuid:space_id>/diagnoses/publish", diagnostic_goals.publish),
    path("api/groups/<uuid:space_id>/missions/<uuid:item_id>/diagnosis/authorize", diagnostic_goals.authorize),
    path("api/groups/<uuid:space_id>/missions/<uuid:item_id>/diagnosis/retest", diagnostic_retests.create),
    path("api/groups/<uuid:space_id>/missions/<uuid:item_id>/diagnosis/request-recheck", diagnostic_goals.request_recheck),
    *[path(f"api/groups/<uuid:space_id>/missions/<uuid:item_id>/decision/parallel/{op}", view)
      for op, view in (("preview", decision_plans.preview), ("recheck", decision_plans.recheck),
                       ("publish", decision_plans.publish), ("review", decision_plans.review))],
    path("api/groups/<uuid:space_id>/missions/<uuid:item_id>/decision/parallel/<uuid:task_id>/evidence", decision_tasks.evidence),
    *[path(f"api/groups/<uuid:space_id>/missions/<uuid:item_id>/decision/parallel/<uuid:task_id>/{op}", decision_tasks.change,
           {"operation": op}) for op in ("claim", "start", "release", "submit")],
    path("api/groups/<uuid:space_id>/missions/<uuid:item_id>/decision/task/evidence", decision_tasks.evidence),
    *[path(f"api/groups/<uuid:space_id>/missions/<uuid:item_id>/decision/task/{op}", decision_tasks.change,
           {"operation": op}) for op in ("convert", "claim", "start", "release", "submit", "accept")],
    *[path(f"api/groups/<uuid:space_id>/missions/<uuid:item_id>/decision/{op}", decisions.change,
           {"operation": op}) for op in ("propose", "vote")],
    path("workbench/", web.home, {"workbench": True}),
    path("workbench/style.css", web.asset, {"name": "workbench.css", "mime": "text/css"}),
    path("workbench/session.js", web.asset, {"name": "session.js", "mime": "text/javascript"}),
    path("workbench/app.js", web.asset, {"name": "workbench.js", "mime": "text/javascript"}),
    path("workbench/cases.js", web.asset, {"name": "cases.js", "mime": "text/javascript"}),
    path("api/spaces/<uuid:space_id>/mission-inbox", missions.inbox),
    path("api/spaces/<uuid:space_id>/evidence", missions.evidence),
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
    path("api/session", api.session),
    path("api/login", api.sign_in),
    path("api/logout", api.sign_out),
    path("api/me", api.me),
    path("api/components", execution.catalog),
    path("api/releases", releases.catalog),
    path("api/spaces/<uuid:space_id>/releases/<slug:release_name>/runs", execution.invoke),
    path("api/spaces/<uuid:space_id>/components/<uuid:component_id>/runs", execution.invoke),
    path("api/spaces/<uuid:space_id>/runs/<uuid:run_id>", execution.inspect_run),
    path("api/groups", sharing.groups),
    path("api/invitations", sharing.invitations),
    path("api/groups/<uuid:space_id>/members", sharing.members),
    path("api/groups/<uuid:space_id>/members/<uuid:member_id>/accept", sharing.accept),
    path("api/groups/<uuid:space_id>/members/<uuid:member_id>/remove", sharing.remove),
    path("api/groups/<uuid:space_id>/tasks", group_tasks.collection),
    path("api/groups/<uuid:space_id>/tasks/<uuid:item_id>", group_tasks.detail),
    *[path(f"api/groups/<uuid:space_id>/tasks/<uuid:item_id>/{action}", group_tasks.transition,
           {"action": action}) for action in group_tasks.TRANSITIONS],
    path("api/groups/<uuid:space_id>/grants", sharing.grants),
    path("api/groups/<uuid:space_id>/grants/<uuid:grant_id>", sharing.shared_read),
    path("api/groups/<uuid:space_id>/grants/<uuid:grant_id>/revoke", sharing.revoke),
    path("api/spaces/<uuid:space_id>/resources", api.resources),
    path("api/spaces/<uuid:space_id>/resources/<uuid:resource_id>", api.resource),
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
    from . import availability, personal_agents
    urlpatterns += [
        path("api/groups/<uuid:space_id>/activities", availability.collection),
        path("api/groups/<uuid:space_id>/activities/<uuid:item_id>", availability.detail),
        *[path(f"api/groups/<uuid:space_id>/activities/<uuid:item_id>/{action}", availability.change,
               {"action": action}) for action in ("select", "consent", "withdraw", "compute")],
        *[path(f"api/groups/<uuid:space_id>/activities/<uuid:item_id>/first-slot/{action}",
               personal_agents.exchange, {"action": action}) for action in ("offer", "accept", "result", "revoke")],
        path("", web.home),
        path("web/personal.js", web.asset, {"name": "personal.js", "mime": "text/javascript"}),
        path("web/availability.js", web.asset, {"name": "availability.js", "mime": "text/javascript"}),
        path("web/style.css", web.asset, {"name": "style.css", "mime": "text/css"}),
        path("web/app.js", web.asset, {"name": "app.js", "mime": "text/javascript"}),
    ]

else:
    urlpatterns.append(path("", web.home, {"workbench": True}))

handler404 = "cios.api.not_found"
