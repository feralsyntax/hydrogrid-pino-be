from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from apps.cascade.models import Reservoir, RiverReach, Station


class SeedCascadeCommandTests(TestCase):
    def run_seed_command(self):
        output = StringIO()
        call_command("seed_cascade", stdout=output)
        return output.getvalue()

    def test_seeds_stations_in_cascade_order(self):
        self.run_seed_command()

        stations = list(Station.objects.order_by("cascade_order"))

        self.assertEqual(
            [station.name for station in stations],
            ["Masinga", "Kamburu", "Gitaru", "Kindaruma", "Kiambere"],
        )
        self.assertEqual(
            [station.installed_capacity_mw for station in stations],
            [
                Decimal("40"),
                Decimal("91"),
                Decimal("225"),
                Decimal("72"),
                Decimal("168"),
            ],
        )
        self.assertEqual(
            sum(
                (station.installed_capacity_mw for station in stations),
                Decimal("0"),
            ),
            Decimal("596"),
        )

    def test_seeds_masinga_minimum_operating_level(self):
        self.run_seed_command()

        masinga = Station.objects.get(name="Masinga")

        self.assertEqual(
            masinga.reservoir.min_operating_level_m,
            Decimal("1035.5"),
        )

    def test_seeds_four_consecutive_reaches(self):
        self.run_seed_command()

        self.assertEqual(RiverReach.objects.count(), 4)

        tunnel = RiverReach.objects.get(
            upstream_station__name="Kamburu",
            downstream_station__name="Gitaru",
        )
        self.assertEqual(tunnel.reach_type, "tunnel")
        self.assertEqual(tunnel.length_km, Decimal("2.9"))

    def test_creates_one_reservoir_per_station(self):
        self.run_seed_command()

        self.assertEqual(Reservoir.objects.count(), 5)

    def test_command_is_idempotent(self):
        self.run_seed_command()
        self.run_seed_command()

        self.assertEqual(Station.objects.count(), 5)
        self.assertEqual(Reservoir.objects.count(), 5)
        self.assertEqual(RiverReach.objects.count(), 4)
