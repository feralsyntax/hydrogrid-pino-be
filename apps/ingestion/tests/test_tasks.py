from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from celery.exceptions import Retry
from django.test import TestCase

from apps.ingestion.models import RainfallDataset
from apps.ingestion.sources.base import (
    RainfallAuthenticationError,
    RainfallDownloadError,
)
from apps.ingestion.tasks import ingest_rainfall


class IngestRainfallTaskTests(TestCase):
    def setUp(self):
        self.start = "2026-01-01T00:00:00Z"
        self.end = "2026-01-02T00:00:00Z"
        self.bbox = [38.0, -3.0, 40.0, -1.0]

        self.raw_file = Path("/tmp/chirps-v2.0.2026.01.01.tif")
        self.output_file = Path("/tmp/rainfall/processed/chirps/dataset.nc")

        self.start_time = datetime(2026, 1, 1, tzinfo=UTC)
        self.end_time = self.start_time + timedelta(days=1)

        self.processed_result = SimpleNamespace(
            source="chirps",
            start_time=self.start_time,
            end_time=self.end_time,
            file_path=self.output_file,
            checksum="a" * 64,
            bbox=tuple(self.bbox),
        )

    def _run_with_mocks(self):
        source_patcher = patch("apps.ingestion.tasks.CHIRPSSource")
        processor_patcher = patch("apps.ingestion.tasks.RainfallProcessor")

        source_class = source_patcher.start()
        processor_class = processor_patcher.start()

        self.addCleanup(source_patcher.stop)
        self.addCleanup(processor_patcher.stop)

        source_instance = source_class.return_value
        source_instance.fetch.return_value = [self.raw_file]

        processor_instance = processor_class.return_value
        processor_instance.process_file.return_value = self.processed_result

        result = ingest_rainfall.run(
            source="chirps",
            start=self.start,
            end=self.end,
            bbox=self.bbox,
        )

        return result, source_instance, processor_instance

    def test_creates_dataset_record(self):
        result, source, processor = self._run_with_mocks()

        dataset = RainfallDataset.objects.get(file_path=str(self.output_file))

        self.assertEqual(dataset.source, "chirps")
        self.assertEqual(dataset.checksum, "a" * 64)
        self.assertEqual(dataset.bbox, self.bbox)

        self.assertEqual(result["created_datasets"], 1)
        self.assertEqual(result["updated_datasets"], 0)
        self.assertEqual(result["skipped_datasets"], 0)

        source.fetch.assert_called_once()
        processor.process_file.assert_called_once()

    def test_skips_unchanged_existing_dataset(self):
        RainfallDataset.objects.create(
            source="chirps",
            start_time=self.start_time,
            end_time=self.end_time,
            file_path=str(self.output_file),
            checksum="a" * 64,
            bbox=self.bbox,
        )

        result, _, _ = self._run_with_mocks()

        self.assertEqual(RainfallDataset.objects.count(), 1)
        self.assertEqual(result["created_datasets"], 0)
        self.assertEqual(result["updated_datasets"], 0)
        self.assertEqual(result["skipped_datasets"], 1)

    def test_updates_existing_dataset_when_checksum_changes(self):
        RainfallDataset.objects.create(
            source="chirps",
            start_time=self.start_time,
            end_time=self.end_time,
            file_path=str(self.output_file),
            checksum="b" * 64,
            bbox=self.bbox,
        )

        result, _, _ = self._run_with_mocks()

        dataset = RainfallDataset.objects.get(file_path=str(self.output_file))

        self.assertEqual(dataset.checksum, "a" * 64)
        self.assertEqual(result["created_datasets"], 0)
        self.assertEqual(result["updated_datasets"], 1)
        self.assertEqual(result["skipped_datasets"], 0)

    def test_transient_download_failure_requests_retry(self):
        with (
            patch("apps.ingestion.tasks.CHIRPSSource") as source_class,
            patch.object(
                ingest_rainfall,
                "retry",
                side_effect=Retry(),
            ) as retry,
        ):
            source_class.return_value.fetch.side_effect = RainfallDownloadError(
                "Temporary network failure"
            )

            with self.assertRaises(Retry):
                ingest_rainfall.run(
                    source="chirps",
                    start=self.start,
                    end=self.end,
                    bbox=self.bbox,
                )

            retry.assert_called_once()

    def test_authentication_failure_does_not_request_retry(self):
        with (
            patch("apps.ingestion.tasks.CHIRPSSource") as source_class,
            patch.object(ingest_rainfall, "retry") as retry,
        ):
            source_class.return_value.fetch.side_effect = RainfallAuthenticationError(
                "Invalid credentials"
            )

            with self.assertRaises(RainfallAuthenticationError):
                ingest_rainfall.run(
                    source="chirps",
                    start=self.start,
                    end=self.end,
                    bbox=self.bbox,
                )

            retry.assert_not_called()

    def test_rejects_naive_datetime(self):
        with self.assertRaisesMessage(
            ValueError,
            "Rainfall ingestion dates must include a timezone.",
        ):
            ingest_rainfall.run(
                source="chirps",
                start="2026-01-01T00:00:00",
                end=self.end,
                bbox=self.bbox,
            )

    def test_rejects_unsupported_source(self):
        with self.assertRaisesMessage(
            ValueError,
            "Unsupported rainfall source: unknown",
        ):
            ingest_rainfall.run(
                source="unknown",
                start=self.start,
                end=self.end,
                bbox=self.bbox,
            )
