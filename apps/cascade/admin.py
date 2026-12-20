from django.contrib import admin

from apps.cascade.models import (
    ElevationStorageCurve,
    Reservoir,
    RiverReach,
    Station,
    TurbineUnit,
)


@admin.register(Station)
class StationAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "cascade_order",
        "installed_capacity_mw",
    )
    list_display_links = ("name",)
    ordering = ("cascade_order",)
    search_fields = ("name",)


@admin.register(Reservoir)
class ReservoirAdmin(admin.ModelAdmin):
    list_display = (
        "station",
        "min_operating_level_m",
        "max_operating_level_m",
        "full_supply_level_m",
    )
    search_fields = ("station__name",)


@admin.register(ElevationStorageCurve)
class ElevationStorageCurveAdmin(admin.ModelAdmin):
    list_display = (
        "reservoir",
        "elevation_m",
        "storage_m3",
        "surface_area_m2",
    )
    list_filter = ("reservoir",)
    ordering = ("reservoir", "elevation_m")


@admin.register(RiverReach)
class RiverReachAdmin(admin.ModelAdmin):
    list_display = (
        "upstream_station",
        "downstream_station",
        "length_km",
        "travel_time_hours",
    )
    list_filter = ("upstream_station", "downstream_station")


@admin.register(TurbineUnit)
class TurbineUnitAdmin(admin.ModelAdmin):
    list_display = (
        "station",
        "rated_capacity_mw",
        "rated_head_m",
        "min_flow_m3s",
        "max_flow_m3s",
    )
    list_filter = ("station",)
