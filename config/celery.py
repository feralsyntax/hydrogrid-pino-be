import os

from celery.schedules import crontab

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

app = Celery("hydrogrid_pino")

app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

app.conf.beat_schedule = {
    "ingest-weather-forecast": {
        "task": "ingestion.ingest_weather_forecast",
        "schedule": crontab(
            minute=15,
            hour="2,8,14,20",
        ),
        "kwargs": {
            "horizon_hours": 168,
        },
    },
    "cleanup-forecast-data": {
        "task": "ingestion.cleanup_forecast_data",
        "schedule": crontab(
            minute=30,
            hour=3,
        ),
    },
    "recover-stale-forecast-runs": {
        "task": "ingestion.recover_stale_forecast_runs",
        "schedule": crontab(minute="*/10"),
    },
}
