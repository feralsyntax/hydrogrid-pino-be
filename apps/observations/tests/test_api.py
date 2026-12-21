from decimal import Decimal

from django.contrib.gis.geos import Point
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.cascade.models import Reservoir, Station
from apps.observations.models import (
    GenerationObservation,
    ReservoirObservation,
)


class ObservationAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()

        self.station = Station.objects.create(
            name="Test Station",
            cascade_order=1,
            installed_capacity_mw=Decimal("100.000"),
            location=Point(37.000, -0.500, srid=4326),
        )

        self.other_station = Station.objects.create(
            name="Other Station",
            cascade_order=2,
            installed_capacity_mw=Decimal("150.000"),
            location=Point(37.100, -0.600, srid=4326),
        )

        self.reservoir = Reservoir.objects.create(
            station=self.station,
            min_operating_level_m=Decimal("100.000"),
            max_operating_level_m=Decimal("200.000"),
            full_supply_level_m=Decimal("190.000"),
            dead_storage_m3=Decimal("100000.000"),
            live_storage_capacity_m3=Decimal("500000.000"),
        )

        self.first_timestamp = timezone.datetime(
            2026,
            1,
            10,
            10,
            0,
            tzinfo=timezone.get_current_timezone(),
        )
        self.second_timestamp = timezone.datetime(
            2026,
            2,
            10,
            10,
            0,
            tzinfo=timezone.get_current_timezone(),
        )

        GenerationObservation.objects.create(
            station=self.station,
            timestamp=self.first_timestamp,
            energy_mwh=Decimal("20.000"),
            source="test",
        )

        GenerationObservation.objects.create(
            station=self.other_station,
            timestamp=self.second_timestamp,
            energy_mwh=Decimal("30.000"),
            source="test",
        )

        ReservoirObservation.objects.create(
            reservoir=self.reservoir,
            timestamp=self.first_timestamp,
            water_level_m=Decimal("150.000"),
            source="test",
        )

    def test_generation_list_returns_observations(self):
        response = self.client.get(reverse("generation-observation-list"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 2)

    def test_generation_list_filters_by_station(self):
        response = self.client.get(
            reverse("generation-observation-list"),
            {"station_id": self.station.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(
            response.data[0]["station"],
            self.station.pk,
        )

    def test_generation_list_filters_by_date_range(self):
        response = self.client.get(
            reverse("generation-observation-list"),
            {
                "start": "2026-01-01",
                "end": "2026-01-31",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)

    def test_reservoir_list_filters_by_station(self):
        response = self.client.get(
            reverse("reservoir-observation-list"),
            {"station_id": self.station.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)

    def test_invalid_station_filter_returns_400(self):
        response = self.client.get(
            reverse("generation-observation-list"),
            {"station_id": "invalid"},
        )

        self.assertEqual(response.status_code, 400)

    def test_invalid_date_filter_returns_400(self):
        response = self.client.get(
            reverse("generation-observation-list"),
            {"start": "not-a-date"},
        )

        self.assertEqual(response.status_code, 400)
