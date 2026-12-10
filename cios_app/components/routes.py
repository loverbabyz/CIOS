from django.urls import path

from cios import execution
from cios_app.collaboration import missions
from cios_app.components import release_checks, releases

urlpatterns = [
    path("api/groups/<uuid:space_id>/release-role", release_checks.role),
    path("api/groups/<uuid:space_id>/missions/<uuid:item_id>/release/authorize", release_checks.authorize),
    path("api/spaces/<uuid:space_id>/evidence", missions.evidence),
    path("api/components", execution.catalog),
    path("api/releases", releases.catalog),
    path("api/spaces/<uuid:space_id>/releases/<slug:release_name>/runs", execution.invoke),
    path("api/spaces/<uuid:space_id>/components/<uuid:component_id>/runs", execution.invoke),
    path("api/spaces/<uuid:space_id>/runs/<uuid:run_id>", execution.inspect_run),
]
