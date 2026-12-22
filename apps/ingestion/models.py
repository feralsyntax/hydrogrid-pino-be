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
