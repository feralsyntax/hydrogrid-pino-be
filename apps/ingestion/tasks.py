import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import xarray as xr
from django.conf import settings
from django.contrib.gis.gdal import DataSource
from django.utils import timezone

from apps.core.tasks import TrackedTask
from celery import shared_task

from .models import ForecastRun, RainfallDataset
from .services.forecast_processor import ForecastProcessor
from .services.rainfall_processor import RainfallProcessor
from .sources import CHIRPSSource, IMERGSource
from .sources.base import RainfallDownloadError
from .sources.ecmwf import ECMWFForecastSource
from .sources.forecast_base import ForecastSourceError
from .sources.noaa_gefs import NOAAGEFSForecastSource

logger = logging.getLogger(__name__)


def _parse_datetime(value):
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str):
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        raise ValueError("Dates must be ISO 8601 strings or datetime objects.")

    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("Rainfall ingestion dates must include a timezone.")

    return result


@shared_task(
    bind=True,
    base=TrackedTask,
    name="ingestion.ingest_rainfall",
    autoretry_for=(RainfallDownloadError,),
    retry_backoff=60,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=5,
)
def ingest_rainfall(self, source, start, end, bbox):
    """
    Download and process rainfall data for a geographic bounding box.

    Dates must be timezone-aware ISO 8601 timestamps.
    bbox must be [west, south, east, north].
    """
    source = source.lower()

    if source not in {
        RainfallDataset.Source.CHIRPS,
        RainfallDataset.Source.IMERG,
    }:
        raise ValueError(f"Unsupported rainfall source: {source}")

    start = _parse_datetime(start)
    end = _parse_datetime(end)

    if start > end:
        raise ValueError("Start date must not be after end date.")

    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValueError("bbox must contain west, south, east and north.")

    bbox = tuple(float(value) for value in bbox)

    data_dir = Path(settings.RAINFALL_DATA_DIR)

    if source == RainfallDataset.Source.CHIRPS:
        rainfall_source = CHIRPSSource(data_dir)
    else:
        rainfall_source = IMERGSource(
            data_dir,
            token=settings.NASA_EARTHDATA_TOKEN,
        )

    processor = RainfallProcessor(data_dir / "processed")

    raw_files = rainfall_source.fetch(
        start=start,
        end=end,
        bbox=bbox,
    )

    created_count = 0
    updated_count = 0
    skipped_count = 0
    processed_files = []

    for raw_file in raw_files:
        result = processor.process_file(
            source=source,
            file_path=raw_file,
            bbox=bbox,
        )

        existing = RainfallDataset.objects.filter(
            file_path=str(result.file_path),
        ).first()

        if existing and existing.checksum == result.checksum:
            skipped_count += 1
            processed_files.append(str(result.file_path))
            continue

        _, created = RainfallDataset.objects.update_or_create(
            file_path=str(result.file_path),
            defaults={
                "source": result.source,
                "start_time": result.start_time,
                "end_time": result.end_time,
                "checksum": result.checksum,
                "bbox": list(result.bbox),
            },
        )

        if created:
            created_count += 1
        else:
            updated_count += 1

        processed_files.append(str(result.file_path))

    return {
        "source": source,
        "downloaded_files": len(raw_files),
        "created_datasets": created_count,
        "updated_datasets": updated_count,
        "skipped_datasets": skipped_count,
        "files": processed_files,
    }


def _forecast_issue_time(value=None):
    """Return a validated UTC forecast cycle."""
    if value is None:
        now = timezone.now().astimezone(UTC)
        cycle_hour = (now.hour // 6) * 6
        return now.replace(
            hour=cycle_hour,
            minute=0,
            second=0,
            microsecond=0,
        )

    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str):
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        raise ValueError("issue_time must be an ISO 8601 string or datetime.")

    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("Forecast issue_time must include a timezone.")

    result = result.astimezone(UTC)

    if (
        result.hour not in {0, 6, 12, 18}
        or result.minute != 0
        or result.second != 0
        or result.microsecond != 0
    ):
        raise ValueError(
            "Forecast issue_time must be aligned to a UTC 00Z, 06Z, 12Z or 18Z cycle."
        )

    return result


def _tana_basin_bbox():
    """Read the Tana basin bounding box from its configured shapefile."""
    path = Path(settings.TANA_BASIN_SHP)

    if not path.is_file():
        raise FileNotFoundError(f"Tana basin shapefile not found: {path}")

    source = DataSource(str(path))
    layer = source[0]

    if len(layer) == 0:
        raise ValueError("Tana basin shapefile contains no features.")

    envelope = layer[0].geom.envelope

    return (
        envelope.min_x,
        envelope.min_y,
        envelope.max_x,
        envelope.max_y,
    )


def _forecast_spatial_resolution(file_path):
    """Determine native grid spacing from the processed NetCDF."""
    with xr.open_dataset(file_path) as dataset:
        latitude = dataset["lat"].values
        longitude = dataset["lon"].values

        if len(latitude) < 2 or len(longitude) < 2:
            raise ValueError("Forecast grid is too small to determine resolution.")

        lat_resolution = float(np.median(np.abs(np.diff(latitude))))
        lon_resolution = float(np.median(np.abs(np.diff(longitude))))

    if not np.isclose(lat_resolution, lon_resolution):
        return f"{lat_resolution:g}° x {lon_resolution:g}°"

    return f"{lat_resolution:g}°"


class ForecastTrackedTask(TrackedTask):
    abstract = True

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        super().on_failure(exc, task_id, args, kwargs, einfo)

        ForecastRun.objects.filter(
            task_id=task_id,
            status=ForecastRun.Status.PROCESSING,
        ).update(
            status=ForecastRun.Status.FAILED,
            error=f"Celery task failed: {exc}",
            updated_at=timezone.now(),
        )


@shared_task(
    bind=True,
    base=ForecastTrackedTask,
    name="ingestion.ingest_weather_forecast",
)
def ingest_weather_forecast(
    self,
    issue_time=None,
    horizon_hours=168,
):
    """
    Download and process a Tana basin weather forecast.

    ECMWF IFS is attempted first, followed by NOAA GEFS.
    A run is completed only after successful NetCDF processing.
    """
    issue_time = _forecast_issue_time(issue_time)

    if not isinstance(horizon_hours, int) or isinstance(horizon_hours, bool):
        raise ValueError("horizon_hours must be an integer.")

    if not 0 < horizon_hours <= 32767:
        raise ValueError("horizon_hours must be between 1 and 32767.")

    existing_completed_run = (
        ForecastRun.objects.filter(
            issue_time=issue_time,
            horizon_hours=horizon_hours,
            status=ForecastRun.Status.COMPLETED,
        )
        .order_by("-created_at")
        .first()
    )

    if existing_completed_run:
        logger.info(
            "Skipping forecast ingestion: issue time %s "
            "with horizon %s hours is already completed (run %s).",
            issue_time.isoformat(),
            horizon_hours,
            existing_completed_run.pk,
        )

        return {
            "run_id": existing_completed_run.pk,
            "issue_time": issue_time.isoformat(),
            "horizon_hours": horizon_hours,
            "status": "skipped",
            "reason": "Forecast cycle already completed.",
        }

    existing_processing_run = (
        ForecastRun.objects.filter(
            issue_time=issue_time,
            horizon_hours=horizon_hours,
            status=ForecastRun.Status.PROCESSING,
        )
        .order_by("-created_at")
        .first()
    )

    if existing_processing_run:
        logger.info(
            "Skipping forecast ingestion: issue time %s "
            "is already being processed (run %s).",
            issue_time.isoformat(),
            existing_processing_run.pk,
        )

        return {
            "run_id": existing_processing_run.pk,
            "issue_time": issue_time.isoformat(),
            "horizon_hours": horizon_hours,
            "status": "skipped",
            "reason": "Forecast cycle is already being processed.",
        }

    bbox = _tana_basin_bbox()
    data_dir = Path(settings.FORECAST_DATA_DIR)

    # The initial source is a placeholder until a provider succeeds.
    run = ForecastRun.objects.create(
        task_id=self.request.id,
        source=ForecastRun.Source.ECMWF_IFS,
        issue_time=issue_time,
        horizon_hours=horizon_hours,
        spatial_resolution="pending",
        status=ForecastRun.Status.PROCESSING,
    )

    providers = (
        (ECMWFForecastSource, ForecastRun.Source.ECMWF_IFS),
        (NOAAGEFSForecastSource, ForecastRun.Source.NOAA_GEFS),
    )

    processor = ForecastProcessor(data_dir)
    failures = []

    for provider_class, source_name in providers:
        try:
            provider = provider_class(data_dir)

            raw_path = provider.fetch(
                issue_time=issue_time,
                horizon_hours=horizon_hours,
                bbox=bbox,
            )

            output_path = processor.process(
                source_name=source_name,
                raw_path=raw_path,
                issue_time=issue_time,
                horizon_hours=horizon_hours,
            )

            spatial_resolution = _forecast_spatial_resolution(output_path)

            run.source = source_name
            run.spatial_resolution = spatial_resolution
            run.file_path = str(output_path)
            run.status = ForecastRun.Status.COMPLETED
            run.error = ""
            run.save(
                update_fields=[
                    "source",
                    "spatial_resolution",
                    "file_path",
                    "status",
                    "error",
                    "updated_at",
                ]
            )

            logger.info(
                "Forecast run %s completed using %s.",
                run.pk,
                source_name,
            )

            return {
                "run_id": run.pk,
                "source": source_name,
                "issue_time": issue_time.isoformat(),
                "horizon_hours": horizon_hours,
                "spatial_resolution": spatial_resolution,
                "file_path": str(output_path),
                "status": run.status,
            }

        except Exception as exc:
            message = f"{source_name}: {type(exc).__name__}: {exc}"
            failures.append(message)

            logger.exception(
                "Forecast provider %s failed for run %s.",
                source_name,
                run.pk,
            )

    run.status = ForecastRun.Status.FAILED
    run.error = "\n".join(failures)
    run.save(update_fields=["status", "error", "updated_at"])

    raise ForecastSourceError(
        f"All forecast providers failed for run {run.pk}: " + "; ".join(failures)
    )


@shared_task(
    name="ingestion.recover_stale_forecast_runs",
)
def recover_stale_forecast_runs():
    """
    Mark forecast runs that have remained in PROCESSING too long as failed.
    """
    timeout_minutes = settings.FORECAST_STALE_TIMEOUT_MINUTES

    if not isinstance(timeout_minutes, int) or isinstance(timeout_minutes, bool):
        raise ValueError("FORECAST_STALE_TIMEOUT_MINUTES must be an integer.")

    if timeout_minutes <= 0:
        raise ValueError("FORECAST_STALE_TIMEOUT_MINUTES must be positive.")

    now = timezone.now()
    cutoff = now - timedelta(minutes=timeout_minutes)

    error_message = (
        f"Forecast ingestion exceeded the {timeout_minutes}-minute "
        "processing timeout. The run may have been interrupted by worker loss."
    )

    failed_count = ForecastRun.objects.filter(
        status=ForecastRun.Status.PROCESSING,
        created_at__lt=cutoff,
    ).update(
        status=ForecastRun.Status.FAILED,
        error=error_message,
        updated_at=now,
    )

    if failed_count:
        logger.warning(
            "Marked %s stale forecast run(s) as failed.",
            failed_count,
        )

    return {
        "marked_failed": failed_count,
        "timeout_minutes": timeout_minutes,
    }


@shared_task(
    name="ingestion.cleanup_forecast_data",
)
def cleanup_forecast_data():
    """Remove expired forecast records and raw/processed files."""
    retention_days = settings.FORECAST_RETENTION_DAYS

    if retention_days <= 0:
        raise ValueError("FORECAST_RETENTION_DAYS must be greater than zero.")

    cutoff = timezone.now() - timedelta(days=retention_days)
    data_dir = Path(settings.FORECAST_DATA_DIR)

    deleted_runs, _ = ForecastRun.objects.filter(created_at__lt=cutoff).delete()

    deleted_files = 0

    if data_dir.exists():
        for path in data_dir.rglob("*"):
            if not path.is_file():
                continue

            modified_at = datetime.fromtimestamp(
                path.stat().st_mtime,
                tz=UTC,
            )

            if modified_at < cutoff:
                path.unlink()
                deleted_files += 1

        # Remove empty directories from deepest to shallowest.
        directories = sorted(
            (path for path in data_dir.rglob("*") if path.is_dir()),
            key=lambda path: len(path.parts),
            reverse=True,
        )

        for directory in directories:
            if not any(directory.iterdir()):
                directory.rmdir()

    logger.info(
        "Forecast cleanup removed %s records and %s files.",
        deleted_runs,
        deleted_files,
    )

    return {
        "deleted_runs": deleted_runs,
        "deleted_files": deleted_files,
        "retention_days": retention_days,
    }
