"""Browser compatibility entry point. The desktop sidecar uses service_urls directly."""
from django.conf import settings
from django.urls import path

from . import web
from .service_urls import handler404, urlpatterns as services

urlpatterns = [*services,
    path("workbench/", web.home, {"workbench": True}),
    path("workbench/style.css", web.asset, {"name": "workbench.css", "mime": "text/css"}),
    path("workbench/session.js", web.asset, {"name": "session.js", "mime": "text/javascript"}),
    path("workbench/app.js", web.asset, {"name": "workbench.js", "mime": "text/javascript"}),
    path("workbench/cases.js", web.asset, {"name": "cases.js", "mime": "text/javascript"}),
]
if settings.ENTERPRISE:
    urlpatterns.append(path("", web.home, {"workbench": True}))
else:
    urlpatterns += [
        path("", web.home),
        path("web/personal.js", web.asset, {"name": "personal.js", "mime": "text/javascript"}),
        path("web/availability.js", web.asset, {"name": "availability.js", "mime": "text/javascript"}),
        path("web/style.css", web.asset, {"name": "style.css", "mime": "text/css"}),
        path("web/app.js", web.asset, {"name": "app.js", "mime": "text/javascript"}),
    ]
