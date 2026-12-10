from django.urls import path

from cios_app.agent_manager import agent_plugins, capability_router

urlpatterns = [
    path("api/groups/<uuid:space_id>/capabilities/dispatch", capability_router.dispatch),
    path("api/groups/<uuid:space_id>/agent-plugins", agent_plugins.catalog),
]
