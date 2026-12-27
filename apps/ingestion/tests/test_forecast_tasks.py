import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.ingestion.models import ForecastRun
from apps.ingestion.sources.forecast_base import ForecastSourceError
from apps.ingestion.tasks import (
    _forecast_issue_time,
    cleanup_forecast_data,
    ingest_weather_forecast,
    recover_stale_forecast_runs,
)


class ForecastTaskTests(TestCase):
    def setUp(self):
        self.issue_time = datetime(2026, 12, 22, 12, tzinfo=UTC)

        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.data_dir = Path(self.temp_dir.name)

        self.raw_file = self.data_dir / "raw.grib2"
        self.raw_file.write_bytes(b"GRIB")

        self.output_file = self.data_dir / "forecast.nc"
        self.output_file.write_bytes(b"netcdf")

        self.settings = override_settings(
            FORECAST_DATA_DIR=self.data_dir,
            FORECAST_RETENTION_DAYS=30,
        )
        self.settings.enable()
        self.addCleanup(self.settings.disable)

    def _mock_successful_provider(self, provider_class):
        provider = provider_class.return_value
        provider.fetch.return_value = self.raw_file
        return provider

    @patch("apps.ingestion.tasks._tana_basin_bbox")
    @patch("apps.ingestion.tasks._forecast_spatial_resolution")
    @patch("apps.ingestion.tasks.ForecastProcessor")
    @patch("apps.ingestion.tasks.NOAAGEFSForecastSource")
    @patch("apps.ingestion.tasks.ECMWFForecastSource")
    def test_ecmwf_success(
        self,
        ecmwf_class,
        noaa_class,
        processor_class,
        resolution,
        bbox,
    ):
        ecmwf = self._mock_successful_provider(ecmwf_class)
        processor_class.return_value.process.return_value = self.output_file
        resolution.return_value = "0.25°"
        bbox.return_value = (36.5, -3.2, 40.6, 0.5)

        result = ingest_weather_forecast.run(
            issue_time=self.issue_time.isoformat(),
            horizon_hours=168,
        )

        run = ForecastRun.objects.get(pk=result["run_id"])

        self.assertEqual(run.source, ForecastRun.Source.ECMWF_IFS)
        self.assertEqual(run.status, ForecastRun.Status.COMPLETED)
        self.assertEqual(run.file_path, str(self.output_file))
        self.assertEqual(run.spatial_resolution, "0.25°")

        ecmwf.fetch.assert_called_once()
        noaa_class.assert_not_called()

    @patch("apps.ingestion.tasks._tana_basin_bbox")
    @patch("apps.ingestion.tasks._forecast_spatial_resolution")
    @patch("apps.ingestion.tasks.ForecastProcessor")
    @patch("apps.ingestion.tasks.NOAAGEFSForecastSource")
    @patch("apps.ingestion.tasks.ECMWFForecastSource")
    def test_falls_back_when_ecmwf_processing_fails(
        self,
        ecmwf_class,
        noaa_class,
        processor_class,
        resolution,
        bbox,
    ):
        ecmwf = self._mock_successful_provider(ecmwf_class)
        noaa = self._mock_successful_provider(noaa_class)

        processor_class.return_value.process.side_effect = [
            ValueError("Invalid ECMWF data"),
            self.output_file,
        ]

        resolution.return_value = "0.5°"
        bbox.return_value = (36.5, -3.2, 40.6, 0.5)

        result = ingest_weather_forecast.run(
            issue_time=self.issue_time.isoformat(),
            horizon_hours=168,
        )

        run = ForecastRun.objects.get(pk=result["run_id"])

        self.assertEqual(run.source, ForecastRun.Source.NOAA_GEFS)
        self.assertEqual(run.status, ForecastRun.Status.COMPLETED)
        self.assertEqual(result["source"], "noaa_gefs")

        ecmwf.fetch.assert_called_once()
        noaa.fetch.assert_called_once()
        self.assertEqual(
            processor_class.return_value.process.call_count,
            2,
        )

    @patch("apps.ingestion.tasks._tana_basin_bbox")
    @patch("apps.ingestion.tasks.ForecastProcessor")
    @patch("apps.ingestion.tasks.NOAAGEFSForecastSource")
    @patch("apps.ingestion.tasks.ECMWFForecastSource")
    def test_marks_run_failed_when_both_providers_fail(
        self,
        ecmwf_class,
        noaa_class,
        processor_class,
        bbox,
    ):
        ecmwf_class.return_value.fetch.side_effect = OSError("ECMWF unavailable")
        noaa_class.return_value.fetch.side_effect = OSError("NOAA unavailable")
        bbox.return_value = (36.5, -3.2, 40.6, 0.5)

        with self.assertRaises(ForecastSourceError):
            ingest_weather_forecast.run(
                issue_time=self.issue_time.isoformat(),
                horizon_hours=168,
            )

        run = ForecastRun.objects.get()

        self.assertEqual(run.status, ForecastRun.Status.FAILED)
        self.assertIn("ecmwf_ifs", run.error)
        self.assertIn("noaa_gefs", run.error)

    def test_rejects_naive_issue_time(self):
        with self.assertRaisesMessage(
            ValueError,
            "Forecast issue_time must include a timezone.",
        ):
            _forecast_issue_time("2026-12-22T12:00:00")

    def test_rejects_nonstandard_cycle(self):
        with self.assertRaisesMessage(
            ValueError,
            "aligned to a UTC",
        ):
            _forecast_issue_time("2026-12-22T13:00:00Z")

    def test_defaults_to_latest_six_hour_cycle(self):
        with patch(
            "apps.ingestion.tasks.timezone.now",
            return_value=datetime(2026, 12, 22, 16, 45, tzinfo=UTC),
        ):
            result = _forecast_issue_time()

        self.assertEqual(
            result,
            datetime(2026, 12, 22, 12, tzinfo=UTC),
        )

    def test_cleanup_removes_expired_files_and_records(self):
        expired_file = self.data_dir / "expired.grib2"
        expired_file.write_bytes(b"old forecast")

        old_time = timezone.now() - timedelta(days=40)

        import os

        os.utime(
            expired_file,
            (old_time.timestamp(), old_time.timestamp()),
        )

        expired_run = ForecastRun.objects.create(
            source=ForecastRun.Source.ECMWF_IFS,
            issue_time=self.issue_time - timedelta(days=40),
            horizon_hours=168,
            spatial_resolution="0.25°",
            status=ForecastRun.Status.COMPLETED,
            file_path=str(expired_file),
        )

        ForecastRun.objects.filter(pk=expired_run.pk).update(
            created_at=old_time,
        )

        result = cleanup_forecast_data.run()

        self.assertFalse(expired_file.exists())
        self.assertFalse(ForecastRun.objects.filter(pk=expired_run.pk).exists())
        self.assertEqual(result["deleted_runs"], 1)
        self.assertEqual(result["deleted_files"], 1)

    def test_task_failure_marks_associated_forecast_run_failed(self):
        task_id = uuid.uuid4()

        run = ForecastRun.objects.create(
            task_id=task_id,
            source=ForecastRun.Source.ECMWF_IFS,
            issue_time=self.issue_time,
            horizon_hours=168,
            spatial_resolution="pending",
            status=ForecastRun.Status.PROCESSING,
        )

        error = RuntimeError("Worker lost during forecast ingestion")

        ingest_weather_forecast.on_failure(
            error,
            str(task_id),
            (),
            {},
            None,
        )

        run.refresh_from_db()

        self.assertEqual(run.status, ForecastRun.Status.FAILED)
        self.assertEqual(
            run.error,
            "Celery task failed: Worker lost during forecast ingestion",
        )

    def test_task_failure_does_not_overwrite_completed_forecast_run(self):
        task_id = uuid.uuid4()

        run = ForecastRun.objects.create(
            task_id=task_id,
            source=ForecastRun.Source.ECMWF_IFS,
            issue_time=self.issue_time,
            horizon_hours=168,
            spatial_resolution="0.25°",
            status=ForecastRun.Status.COMPLETED,
        )

        ingest_weather_forecast.on_failure(
            RuntimeError("Late failure"),
            str(task_id),
            (),
            {},
            None,
        )

        run.refresh_from_db()

        self.assertEqual(run.status, ForecastRun.Status.COMPLETED)
        self.assertEqual(run.error, "")

    @override_settings(FORECAST_STALE_TIMEOUT_MINUTES=30)
    def test_recovery_marks_stale_processing_runs_failed(self):
        run = ForecastRun.objects.create(
            source=ForecastRun.Source.ECMWF_IFS,
            issue_time=self.issue_time,
            horizon_hours=168,
            spatial_resolution="pending",
            status=ForecastRun.Status.PROCESSING,
        )

        ForecastRun.objects.filter(pk=run.pk).update(
            created_at=timezone.now() - timedelta(minutes=31),
        )

        result = recover_stale_forecast_runs()

        run.refresh_from_db()

        self.assertEqual(result["marked_failed"], 1)
        self.assertEqual(run.status, ForecastRun.Status.FAILED)
        self.assertIn("30-minute", run.error)

    @override_settings(FORECAST_STALE_TIMEOUT_MINUTES=30)
    def test_recovery_does_not_fail_recent_processing_runs(self):
        run = ForecastRun.objects.create(
            source=ForecastRun.Source.ECMWF_IFS,
            issue_time=self.issue_time,
            horizon_hours=168,
            spatial_resolution="pending",
            status=ForecastRun.Status.PROCESSING,
        )

        result = recover_stale_forecast_runs()

        run.refresh_from_db()

        self.assertEqual(result["marked_failed"], 0)
        self.assertEqual(run.status, ForecastRun.Status.PROCESSING)

    @override_settings(FORECAST_STALE_TIMEOUT_MINUTES=30)
    def test_recovery_does_not_modify_completed_runs(self):
        run = ForecastRun.objects.create(
            source=ForecastRun.Source.ECMWF_IFS,
            issue_time=self.issue_time,
            horizon_hours=168,
            spatial_resolution="0.25 degrees",
            status=ForecastRun.Status.COMPLETED,
        )

        ForecastRun.objects.filter(pk=run.pk).update(
            created_at=timezone.now() - timedelta(minutes=31),
        )

        result = recover_stale_forecast_runs()

        run.refresh_from_db()

        self.assertEqual(result["marked_failed"], 0)
        self.assertEqual(run.status, ForecastRun.Status.COMPLETED)

    @patch("apps.ingestion.tasks._tana_basin_bbox")
    def test_skips_already_completed_forecast_cycle(self, bbox):
        run = ForecastRun.objects.create(
            source=ForecastRun.Source.ECMWF_IFS,
            issue_time=self.issue_time,
            horizon_hours=168,
            spatial_resolution="0.25°",
            status=ForecastRun.Status.COMPLETED,
        )

        result = ingest_weather_forecast.run(
            issue_time=self.issue_time.isoformat(),
            horizon_hours=168,
        )

        self.assertEqual(result["status"], "skipped")
        self.assertEqual(result["run_id"], run.pk)
        self.assertEqual(
            result["reason"],
            "Forecast cycle already completed.",
        )
        bbox.assert_not_called()

    @patch("apps.ingestion.tasks._tana_basin_bbox")
    def test_skips_forecast_cycle_already_processing(self, bbox):
        run = ForecastRun.objects.create(
            source=ForecastRun.Source.ECMWF_IFS,
            issue_time=self.issue_time,
            horizon_hours=168,
            spatial_resolution="pending",
            status=ForecastRun.Status.PROCESSING,
        )

        result = ingest_weather_forecast.run(
            issue_time=self.issue_time.isoformat(),
            horizon_hours=168,
        )

        self.assertEqual(result["status"], "skipped")
        self.assertEqual(result["run_id"], run.pk)
        self.assertEqual(
            result["reason"],
            "Forecast cycle is already being processed.",
        )
        bbox.assert_not_called()

    @patch("apps.ingestion.tasks._tana_basin_bbox")
    @patch("apps.ingestion.tasks._forecast_spatial_resolution")
    @patch("apps.ingestion.tasks.ForecastProcessor")
    @patch("apps.ingestion.tasks.NOAAGEFSForecastSource")
    @patch("apps.ingestion.tasks.ECMWFForecastSource")
    def test_retries_failed_forecast_cycle(
        self,
        ecmwf_class,
        noaa_class,
        processor_class,
        resolution,
        bbox,
    ):
        failed_run = ForecastRun.objects.create(
            source=ForecastRun.Source.ECMWF_IFS,
            issue_time=self.issue_time,
            horizon_hours=168,
            spatial_resolution="pending",
            status=ForecastRun.Status.FAILED,
            error="Previous download failed.",
        )

        self._mock_successful_provider(ecmwf_class)
        processor_class.return_value.process.return_value = self.output_file
        resolution.return_value = "0.25°"
        bbox.return_value = (36.5, -3.2, 40.6, 0.5)

        result = ingest_weather_forecast.run(
            issue_time=self.issue_time.isoformat(),
            horizon_hours=168,
        )

        self.assertEqual(result["status"], ForecastRun.Status.COMPLETED)
        self.assertEqual(ForecastRun.objects.count(), 2)
        self.assertEqual(
            ForecastRun.objects.get(pk=failed_run.pk).status,
            ForecastRun.Status.FAILED,
        )
        ecmwf_class.return_value.fetch.assert_called_once()
        noaa_class.assert_not_called()
