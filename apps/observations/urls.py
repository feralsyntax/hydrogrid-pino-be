from django.urls import path

from apps.observations import views

urlpatterns = [
    path("import/", views.ObservationImportView.as_view(), name="observation-import"),
    path(
        "reservoir/",
        views.ReservoirObservationListView.as_view(),
        name="reservoir-observation-list",
    ),
    path(
        "generation/",
        views.GenerationObservationListView.as_view(),
        name="generation-observation-list",
    ),
]
