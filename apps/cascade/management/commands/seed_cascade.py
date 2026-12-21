from decimal import Decimal
from pathlib import Path

import yaml
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.cascade.models import Reservoir, RiverReach, Station

FIXTURE_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "kenya_cascade.yaml"

RESERVOIR_FIELDS = (
    "min_operating_level_m",
    "max_operating_level_m",
    "full_supply_level_m",
    "dead_storage_m3",
    "live_storage_capacity_m3",
)

REACH_FIELDS = (
    "length_km",
    "travel_time_hours",
    "manning_roughness",
    "slope",
    "mean_channel_width_m",
)


def fixture_value(entry):
    """Extract a value from a fixture metadata entry."""
    if isinstance(entry, dict) and "value" in entry:
        return entry["value"]
    return entry


def decimal_value(entry):
    """Convert a fixture value to Decimal without float precision loss."""
    value = fixture_value(entry)
    return Decimal(str(value)) if value is not None else None


class Command(BaseCommand):
    help = "Seed the five-station Kenya cascade reference data."

    def handle(self, *args, **options):
        if not FIXTURE_PATH.exists():
            raise CommandError(f"Cascade fixture not found: {FIXTURE_PATH}")

        try:
            with FIXTURE_PATH.open(encoding="utf-8") as fixture_file:
                data = yaml.safe_load(fixture_file)
        except yaml.YAMLError as exc:
            raise CommandError(f"Invalid cascade fixture YAML: {exc}") from exc

        if not isinstance(data, dict):
            raise CommandError("Cascade fixture must contain a YAML mapping.")

        stations_data = data.get("stations", [])
        reaches_data = data.get("reaches", [])

        if not stations_data or not reaches_data:
            raise CommandError("Cascade fixture must define stations and reaches.")

        with transaction.atomic():
            stations_by_name = {}

            for station_data in stations_data:
                name = station_data["name"]

                station, _ = Station.objects.update_or_create(
                    name=name,
                    defaults={
                        "cascade_order": station_data["cascade_order"],
                        "installed_capacity_mw": decimal_value(
                            station_data["installed_capacity_mw"]
                        ),
                        "location": None,
                    },
                )
                stations_by_name[name] = station

                reservoir_data = station_data.get("reservoir", {})
                reservoir_defaults = {
                    field: decimal_value(reservoir_data.get(field))
                    for field in RESERVOIR_FIELDS
                }

                Reservoir.objects.update_or_create(
                    station=station,
                    defaults=reservoir_defaults,
                )

            for reach_data in reaches_data:
                upstream_name = reach_data["upstream"]
                downstream_name = reach_data["downstream"]

                try:
                    upstream = stations_by_name[upstream_name]
                    downstream = stations_by_name[downstream_name]
                except KeyError as exc:
                    raise CommandError(
                        f"Reach references an unknown station: {exc.args[0]}"
                    ) from exc

                reach_defaults = {
                    field: decimal_value(reach_data.get(field))
                    for field in REACH_FIELDS
                }
                reach_defaults.update(
                    {
                        "reach_type": fixture_value(
                            reach_data.get("reach_type", "river")
                        ),
                        "geometry": None,
                    }
                )

                RiverReach.objects.update_or_create(
                    upstream_station=upstream,
                    downstream_station=downstream,
                    defaults=reach_defaults,
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {len(stations_data)} stations and {len(reaches_data)} reaches."
            )
        )
