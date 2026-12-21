import math

from django.contrib.gis.db import models
from django.core.exceptions import ValidationError
from django.db.models import F, Q


class Station(models.Model):
    name = models.CharField(max_length=150, unique=True)
    cascade_order = models.PositiveSmallIntegerField(unique=True)
    installed_capacity_mw = models.DecimalField(
        max_digits=10,
        decimal_places=3,
    )
    location = models.PointField(
        srid=4326,
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["cascade_order"]
        constraints = [
            models.CheckConstraint(
                condition=Q(cascade_order__gt=0),
                name="station_cascade_order_positive",
            ),
            models.CheckConstraint(
                condition=Q(installed_capacity_mw__gt=0),
                name="station_capacity_positive",
            ),
        ]

    def __str__(self):
        return self.name


class Reservoir(models.Model):
    station = models.OneToOneField(
        Station,
        on_delete=models.CASCADE,
        related_name="reservoir",
    )
    min_operating_level_m = models.DecimalField(
        max_digits=10,
        decimal_places=3,
        null=True,
        blank=True,
    )
    max_operating_level_m = models.DecimalField(
        max_digits=10,
        decimal_places=3,
        null=True,
        blank=True,
    )
    full_supply_level_m = models.DecimalField(
        max_digits=10,
        decimal_places=3,
        null=True,
        blank=True,
    )
    dead_storage_m3 = models.DecimalField(
        max_digits=18,
        decimal_places=3,
        null=True,
        blank=True,
    )
    live_storage_capacity_m3 = models.DecimalField(
        max_digits=18,
        decimal_places=3,
        null=True,
        blank=True,
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(min_operating_level_m__lt=F("max_operating_level_m")),
                name="reservoir_min_level_below_max",
            ),
            models.CheckConstraint(
                condition=(
                    Q(full_supply_level_m__gte=F("min_operating_level_m"))
                    & Q(full_supply_level_m__lte=F("max_operating_level_m"))
                ),
                name="reservoir_full_supply_within_range",
            ),
            models.CheckConstraint(
                condition=Q(dead_storage_m3__gte=0),
                name="reservoir_dead_storage_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(live_storage_capacity_m3__gt=0),
                name="reservoir_live_storage_positive",
            ),
        ]

    def clean(self):
        super().clean()

        if (
            self.min_operating_level_m is not None
            and self.max_operating_level_m is not None
            and self.min_operating_level_m >= self.max_operating_level_m
        ):
            raise ValidationError(
                {
                    "max_operating_level_m": (
                        "Maximum operating level must exceed minimum operating level."
                    )
                }
            )

        if (
            self.full_supply_level_m is not None
            and self.min_operating_level_m is not None
            and self.max_operating_level_m is not None
            and not (
                self.min_operating_level_m
                <= self.full_supply_level_m
                <= self.max_operating_level_m
            )
        ):
            raise ValidationError(
                {
                    "full_supply_level_m": (
                        "Full supply level must be within the operating range."
                    )
                }
            )

    def __str__(self):
        return f"{self.station.name} Reservoir"


class ElevationStorageCurve(models.Model):
    reservoir = models.ForeignKey(
        Reservoir,
        on_delete=models.CASCADE,
        related_name="elevation_storage_points",
    )
    elevation_m = models.DecimalField(
        max_digits=10,
        decimal_places=3,
    )
    storage_m3 = models.DecimalField(
        max_digits=18,
        decimal_places=3,
    )
    surface_area_m2 = models.DecimalField(
        max_digits=18,
        decimal_places=3,
    )

    class Meta:
        ordering = ["reservoir", "elevation_m"]
        constraints = [
            models.UniqueConstraint(
                fields=["reservoir", "elevation_m"],
                name="unique_reservoir_curve_elevation",
            ),
            models.CheckConstraint(
                condition=Q(storage_m3__gte=0),
                name="curve_storage_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(surface_area_m2__gt=0),
                name="curve_surface_area_positive",
            ),
        ]

    def clean(self):
        super().clean()

        if not self.reservoir_id or self.elevation_m is None:
            return

        points = ElevationStorageCurve.objects.filter(
            reservoir_id=self.reservoir_id,
        )

        if self.pk:
            points = points.exclude(pk=self.pk)

        lower = (
            points.filter(elevation_m__lt=self.elevation_m)
            .order_by("-elevation_m")
            .first()
        )
        upper = (
            points.filter(elevation_m__gt=self.elevation_m)
            .order_by("elevation_m")
            .first()
        )

        if lower and self.storage_m3 is not None:
            if self.storage_m3 <= lower.storage_m3:
                raise ValidationError(
                    {"storage_m3": ("Storage must increase with elevation.")}
                )

        if upper and self.storage_m3 is not None:
            if self.storage_m3 >= upper.storage_m3:
                raise ValidationError(
                    {"storage_m3": ("Storage must increase with elevation.")}
                )

    def __str__(self):
        return f"{self.reservoir} - {self.elevation_m} m"


class RiverReach(models.Model):
    upstream_station = models.ForeignKey(
        Station,
        on_delete=models.PROTECT,
        related_name="downstream_reaches",
    )
    downstream_station = models.ForeignKey(
        Station,
        on_delete=models.PROTECT,
        related_name="upstream_reaches",
    )
    length_km = models.DecimalField(
        max_digits=10,
        decimal_places=3,
        null=True,
        blank=True,
    )
    travel_time_hours = models.DecimalField(
        max_digits=10,
        decimal_places=3,
        null=True,
        blank=True,
    )
    geometry = models.LineStringField(
        srid=4326,
        null=True,
        blank=True,
    )
    manning_roughness = models.DecimalField(
        max_digits=8,
        decimal_places=5,
        null=True,
        blank=True,
    )
    slope = models.DecimalField(
        max_digits=10,
        decimal_places=7,
        null=True,
        blank=True,
    )
    mean_channel_width_m = models.DecimalField(
        max_digits=10,
        decimal_places=3,
        null=True,
        blank=True,
    )
    reach_type = models.CharField(
        max_length=20,
        choices=[
            ("river", "River"),
            ("tunnel", "Tunnel"),
        ],
        default="river",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(upstream_station=F("downstream_station")),
                name="reach_stations_different",
            ),
            models.CheckConstraint(
                condition=Q(length_km__gt=0),
                name="reach_length_positive",
            ),
            models.CheckConstraint(
                condition=Q(travel_time_hours__gt=0),
                name="reach_travel_time_positive",
            ),
            models.CheckConstraint(
                condition=Q(manning_roughness__gt=0),
                name="reach_manning_positive",
            ),
            models.CheckConstraint(
                condition=Q(slope__gt=0),
                name="reach_slope_positive",
            ),
            models.CheckConstraint(
                condition=Q(mean_channel_width_m__gt=0),
                name="reach_width_positive",
            ),
        ]

    def clean(self):
        super().clean()

        if (
            self.upstream_station_id
            and self.downstream_station_id
            and self.upstream_station_id == self.downstream_station_id
        ):
            raise ValidationError(
                {
                    "downstream_station": (
                        "Upstream and downstream stations must be different."
                    )
                }
            )

    def __str__(self):
        return f"{self.upstream_station} → {self.downstream_station}"


class TurbineUnit(models.Model):
    station = models.ForeignKey(
        Station,
        on_delete=models.CASCADE,
        related_name="turbine_units",
    )
    rated_capacity_mw = models.DecimalField(
        max_digits=10,
        decimal_places=3,
    )
    rated_head_m = models.DecimalField(
        max_digits=10,
        decimal_places=3,
    )
    min_flow_m3s = models.DecimalField(
        max_digits=12,
        decimal_places=3,
    )
    max_flow_m3s = models.DecimalField(
        max_digits=12,
        decimal_places=3,
    )
    efficiency_curve = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(rated_capacity_mw__gt=0),
                name="turbine_capacity_positive",
            ),
            models.CheckConstraint(
                condition=Q(rated_head_m__gt=0),
                name="turbine_head_positive",
            ),
            models.CheckConstraint(
                condition=Q(min_flow_m3s__gte=0),
                name="turbine_min_flow_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(max_flow_m3s__gt=F("min_flow_m3s")),
                name="turbine_max_flow_above_min",
            ),
        ]

    def clean(self):
        super().clean()

        errors = {}

        if (
            self.min_flow_m3s is not None
            and self.max_flow_m3s is not None
            and self.min_flow_m3s >= self.max_flow_m3s
        ):
            errors["max_flow_m3s"] = "Maximum flow must exceed minimum flow."

        curve = self.efficiency_curve

        if not isinstance(curve, list):
            errors["efficiency_curve"] = (
                "Efficiency curve must be a list of data points."
            )
        else:
            previous_flow = None

            for index, point in enumerate(curve):
                if not isinstance(point, dict):
                    errors["efficiency_curve"] = f"Point {index} must be an object."
                    break

                flow = point.get("flow_m3s")
                efficiency = point.get("efficiency")

                if (
                    isinstance(flow, bool)
                    or not isinstance(flow, (int, float))
                    or isinstance(efficiency, bool)
                    or not isinstance(efficiency, (int, float))
                ):
                    errors["efficiency_curve"] = (
                        f"Point {index} requires numeric flow_m3s "
                        "and efficiency values."
                    )
                    break

                if not math.isfinite(flow) or not math.isfinite(efficiency):
                    errors["efficiency_curve"] = (
                        f"Point {index} contains a non-finite value."
                    )
                    break

                if not 0 < efficiency <= 1:
                    errors["efficiency_curve"] = (
                        f"Point {index} efficiency must be greater "
                        "than 0 and at most 1."
                    )
                    break

                if previous_flow is not None and flow <= previous_flow:
                    errors["efficiency_curve"] = (
                        "Efficiency curve flow values must increase."
                    )
                    break

                if (
                    self.min_flow_m3s is not None
                    and self.max_flow_m3s is not None
                    and not self.min_flow_m3s <= flow <= self.max_flow_m3s
                ):
                    errors["efficiency_curve"] = (
                        f"Point {index} flow must be within the "
                        "turbine operating range."
                    )
                    break

                previous_flow = flow

        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.station.name} Turbine"
