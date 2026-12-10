from django.urls import path

from cios import api
from cios_app.accounts import identity
from cios_app.spaces import sharing

urlpatterns = [
    path("api/groups/<uuid:space_id>/members/<uuid:member_id>/role", identity.assign_role),
    path("api/groups", sharing.groups),
    path("api/invitations", sharing.invitations),
    path("api/groups/<uuid:space_id>/members", sharing.members),
    path("api/groups/<uuid:space_id>/members/<uuid:member_id>/accept", sharing.accept),
    path("api/groups/<uuid:space_id>/members/<uuid:member_id>/remove", sharing.remove),
    path("api/groups/<uuid:space_id>/grants", sharing.grants),
    path("api/groups/<uuid:space_id>/grants/<uuid:grant_id>", sharing.shared_read),
    path("api/groups/<uuid:space_id>/grants/<uuid:grant_id>/revoke", sharing.revoke),
    path("api/spaces/<uuid:space_id>/resources", api.resources),
    path("api/spaces/<uuid:space_id>/resources/<uuid:resource_id>", api.resource),
]
