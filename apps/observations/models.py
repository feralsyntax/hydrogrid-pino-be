from django.contrib.gis.db import models
from django.db.models import Q


class ReservoirObservation(models.Model):
    reservoir = models.ForeignKey(
        "cascade.Reservoir",
        on_delete=models.CASCADE,
        related_name="observations",
    )
    timestamp = models.DateTimeField()
    water_level_m = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        null=True,
        blank=True,
    )
    storage_m3 = models.DecimalField(
        max_digits=18,
        decimal_places=3,
        null=True,
        blank=True,
    )
    inflow_m3s = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        null=True,
        blank=True,
    )
    outflow_m3s = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        null=True,
        blank=True,
    )
    spill_m3s = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        null=True,
        blank=True,
    )
    source = models.CharField(max_length=150)

    class Meta:
        ordering = ["timestamp"]
        constraints = [
            models.UniqueConstraint(
                fields=["reservoir", "timestamp", "source"],
                name="unique_reservoir_observation_source",
            ),
            models.CheckConstraint(
                condition=(Q(storage_m3__isnull=True) | Q(storage_m3__gte=0)),
                name="reservoir_obs_storage_nonnegative",
            ),
            models.CheckConstraint(
                condition=(Q(inflow_m3s__isnull=True) | Q(inflow_m3s__gte=0)),
                name="reservoir_obs_inflow_nonnegative",
            ),
            models.CheckConstraint(
                condition=(Q(outflow_m3s__isnull=True) | Q(outflow_m3s__gte=0)),
                name="reservoir_obs_outflow_nonnegative",
            ),
            models.CheckConstraint(
                condition=(Q(spill_m3s__isnull=True) | Q(spill_m3s__gte=0)),
                name="reservoir_obs_spill_nonnegative",
            ),
        ]
        indexes = [
            models.Index(
                fields=["reservoir", "timestamp"],
                name="reservoir_obs_time_idx",
            ),
            models.Index(
                fields=["timestamp"],
                name="reservoir_obs_timestamp_idx",
            ),
        ]

    def __str__(self):
        return f"{self.reservoir} - {self.timestamp}"


class GenerationObservation(models.Model):
    station = models.ForeignKey(
        "cascade.Station",
        on_delete=models.CASCADE,
        related_name="generation_observations",
    )
    timestamp = models.DateTimeField()
    energy_mwh = models.DecimalField(
        max_digits=14,
        decimal_places=3,
    )
    turbine_discharge_m3s = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        null=True,
        blank=True,
    )
    source = models.CharField(max_length=150)

    class Meta:
        ordering = ["timestamp"]
        constraints = [
            models.UniqueConstraint(
                fields=["station", "timestamp", "source"],
                name="unique_generation_observation_source",
            ),
            models.CheckConstraint(
                condition=Q(energy_mwh__gte=0),
                name="generation_obs_energy_nonnegative",
            ),
            models.CheckConstraint(
                condition=(
                    Q(turbine_discharge_m3s__isnull=True)
                    | Q(turbine_discharge_m3s__gte=0)
                ),
                name="generation_obs_discharge_nonnegative",
            ),
        ]
        indexes = [
            models.Index(
                fields=["station", "timestamp"],
                name="generation_obs_time_idx",
            ),
            models.Index(
                fields=["timestamp"],
                name="generation_obs_timestamp_idx",
            ),
        ]

    def __str__(self):
        return f"{self.station} - {self.timestamp}"
