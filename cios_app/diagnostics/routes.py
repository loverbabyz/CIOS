from django.urls import path

from cios_app.diagnostics import diagnostic_cases

urlpatterns = [
    path("api/groups/<uuid:space_id>/diagnoses/cases/search", diagnostic_cases.search),
    path("api/groups/<uuid:space_id>/diagnoses/cases/<uuid:item_id>/<slug:citation>", diagnostic_cases.source),
]
