from django.db import models
from django.db.models import Q


class RainfallDataset(models.Model):
    class Source(models.TextChoices):
        CHIRPS = "chirps", "CHIRPS"
        IMERG = "imerg", "NASA GPM IMERG"

    source = models.CharField(
        max_length=20,
        choices=Source.choices,
        db_index=True,
    )
    start_time = models.DateTimeField(db_index=True)
    end_time = models.DateTimeField(db_index=True)

    file_path = models.TextField(unique=True)
    checksum = models.CharField(max_length=64, db_index=True)

    bbox = models.JSONField(
        help_text="Bounding box in west, south, east, north order.",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-start_time"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_time__gt=models.F("start_time")),
                name="rainfall_dataset_valid_time_range",
            ),
        ]
        indexes = [
            models.Index(
                fields=["source", "start_time", "end_time"],
                name="rainfall_source_time_idx",
            ),
        ]

    def __str__(self):
        return (
            f"{self.get_source_display()} "
            f"{self.start_time.isoformat()} – {self.end_time.isoformat()}"
        )


class ForecastRun(models.Model):
    class Source(models.TextChoices):
        ECMWF_IFS = "ecmwf_ifs", "ECMWF IFS Open Data"
        NOAA_GEFS = "noaa_gefs", "NOAA GEFS"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    task_id = models.UUIDField(
        null=True,
        blank=True,
        unique=True,
        editable=False,
        help_text="Celery task ID responsible for this forecast run.",
    )

    source = models.CharField(
        max_length=20,
        choices=Source.choices,
        db_index=True,
    )

    issue_time = models.DateTimeField(
        db_index=True,
        help_text="UTC time when the forecast was initialized.",
    )
    horizon_hours = models.PositiveSmallIntegerField(
        help_text="Forecast horizon in hours.",
    )
    spatial_resolution = models.CharField(
        max_length=30,
        help_text="Native or processed spatial resolution, e.g. 0.25 degrees.",
    )

    file_path = models.TextField(
        blank=True,
        help_text="Path to the processed forecast NetCDF file.",
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )

    error = models.TextField(blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-issue_time"]
        constraints = [
            models.CheckConstraint(
                condition=Q(horizon_hours__gt=0),
                name="forecast_run_positive_horizon",
            ),
        ]
        indexes = [
            models.Index(
                fields=["source", "issue_time"],
                name="forecast_source_issue_idx",
            ),
            models.Index(
                fields=["status", "issue_time"],
                name="forecast_status_issue_idx",
            ),
        ]

    def __str__(self):
        return (
            f"{self.get_source_display()} "
            f"{self.issue_time.isoformat()} "
            f"({self.horizon_hours}h)"
        )
