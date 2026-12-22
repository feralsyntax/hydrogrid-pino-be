from config.celery import app
from django.test import SimpleTestCase


class ForecastBeatScheduleTests(SimpleTestCase):
    def test_forecast_ingestion_schedule(self):
        entry = app.conf.beat_schedule["ingest-weather-forecast"]

        self.assertEqual(
            entry["task"],
            "ingestion.ingest_weather_forecast",
        )
        self.assertEqual(entry["schedule"].minute, {15})
        self.assertEqual(entry["schedule"].hour, {2, 8, 14, 20})
        self.assertEqual(entry["kwargs"], {"horizon_hours": 168})

    def test_forecast_cleanup_schedule(self):
        entry = app.conf.beat_schedule["cleanup-forecast-data"]

        self.assertEqual(
            entry["task"],
            "ingestion.cleanup_forecast_data",
        )
        self.assertEqual(entry["schedule"].minute, {30})
        self.assertEqual(entry["schedule"].hour, {3})

    def test_celery_uses_nairobi_timezone(self):
        self.assertEqual(app.conf.timezone, "Africa/Nairobi")
        self.assertTrue(app.conf.enable_utc)

    def test_stale_forecast_recovery_schedule(self):
        schedule = app.conf.beat_schedule

        entry = schedule["recover-stale-forecast-runs"]

        self.assertEqual(
            entry["task"],
            "ingestion.recover_stale_forecast_runs",
        )
        self.assertEqual(
            entry["schedule"].minute,
            {0, 10, 20, 30, 40, 50},
        )
        self.assertEqual(entry["schedule"].hour, set(range(24)))
