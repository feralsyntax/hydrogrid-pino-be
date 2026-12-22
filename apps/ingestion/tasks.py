from datetime import datetime
from pathlib import Path

from django.conf import settings

from apps.core.tasks import TrackedTask
from celery import shared_task

from .models import RainfallDataset
from .services.rainfall_processor import RainfallProcessor
from .sources import CHIRPSSource, IMERGSource
from .sources.base import RainfallDownloadError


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
