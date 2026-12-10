from django.urls import path

from cios_app.decisions import decision_plans, decision_tasks, decisions

urlpatterns = [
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
]
