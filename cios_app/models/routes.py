from django.urls import path

from cios import host_model

urlpatterns = [
    path("api/spaces/<uuid:space_id>/model-preference", host_model.preference),
    path("api/spaces/<uuid:space_id>/offline-models", host_model.offline_catalog),
]
