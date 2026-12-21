from apps.core.views import task_run_detail
from django.urls import include, path

from .views import health_check

urlpatterns = [
    path("health/", health_check, name="health-check"),
    path(
        "tasks/<uuid:task_id>/",
        task_run_detail,
        name="task-run-detail",
    ),
    path("observations/", include("apps.observations.urls")),
]
