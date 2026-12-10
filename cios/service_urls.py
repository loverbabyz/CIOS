"""Mount the JSON service contracts shipped by the CIOS application plugins."""
import json

from django.conf import settings
from django.urls import include, path

distribution = json.loads((settings.BASE_DIR / "desktop/distribution.json").read_text(encoding="utf-8"))
urlpatterns = [path("", include(plugin["service"])) for plugin in distribution if "service" in plugin]
handler404 = "cios.api.not_found"
