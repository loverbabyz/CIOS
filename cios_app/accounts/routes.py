from django.urls import path

from cios import api
from cios_app.accounts import identity, sessions

urlpatterns = [
    path("api/identity", identity.identity),
    path("api/session", sessions.session),
    path("api/login", sessions.sign_in),
    path("api/logout", sessions.sign_out),
    path("api/me", api.me),
]
