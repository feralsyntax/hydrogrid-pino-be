from decimal import Decimal

from django.contrib.gis.geos import Point
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from apps.cascade.models import Reservoir, Station
from apps.observations.models import (
    GenerationObservation,
    ReservoirObservation,
)
from apps.observations.services.csv_import import import_observations


class ObservationCSVImportTests(TestCase):
    def setUp(self):
        self.station = Station.objects.create(
            name="Test Station",
            cascade_order=1,
            installed_capacity_mw=Decimal("100.000"),
            location=Point(37.000, -0.500, srid=4326),
        )

        self.reservoir = Reservoir.objects.create(
            station=self.station,
            min_operating_level_m=Decimal("100.000"),
            max_operating_level_m=Decimal("200.000"),
            full_supply_level_m=Decimal("190.000"),
            dead_storage_m3=Decimal("100000.000"),
            live_storage_capacity_m3=Decimal("500000.000"),
        )

    def upload(self, content):
        return SimpleUploadedFile(
            "observations.csv",
            content.encode("utf-8"),
            content_type="text/csv",
        )

    def test_imports_generation_observation(self):
        csv_content = (
            "observation_type,station_id,timestamp,source,"
            "energy_mwh,turbine_discharge_m3s\n"
            f"generation,{self.station.pk},2026-01-01T10:00:00Z,"
            "test,25.500,12.000\n"
        )

        result = import_observations(self.upload(csv_content))

        self.assertEqual(result["created"], 1)
        self.assertEqual(result["updated"], 0)
        self.assertEqual(result["rejected"], 0)

        observation = GenerationObservation.objects.get()

        self.assertEqual(observation.station, self.station)
        self.assertEqual(observation.energy_mwh, Decimal("25.500"))
        self.assertEqual(
            observation.turbine_discharge_m3s,
            Decimal("12.000"),
        )

    def test_imports_reservoir_observation(self):
        csv_content = (
            "observation_type,station_id,timestamp,source,"
            "water_level_m,storage_m3,inflow_m3s,outflow_m3s,spill_m3s\n"
            f"reservoir,{self.station.pk},2026-01-01T10:00:00Z,"
            "test,150.000,300000.000,20.000,15.000,0.000\n"
        )

        result = import_observations(self.upload(csv_content))

        self.assertEqual(result["created"], 1)
        self.assertEqual(result["rejected"], 0)

        observation = ReservoirObservation.objects.get()

        self.assertEqual(observation.reservoir, self.reservoir)
        self.assertEqual(observation.water_level_m, Decimal("150.000"))
        self.assertEqual(observation.storage_m3, Decimal("300000.000"))

    def test_reimport_updates_existing_observation(self):
        csv_content = (
            "observation_type,station_id,timestamp,source,energy_mwh\n"
            f"generation,{self.station.pk},2026-01-01T10:00:00Z,"
            "test,25.000\n"
        )

        first_result = import_observations(self.upload(csv_content))

        updated_csv = csv_content.replace("25.000", "30.000")
        second_result = import_observations(self.upload(updated_csv))

        self.assertEqual(first_result["created"], 1)
        self.assertEqual(second_result["created"], 0)
        self.assertEqual(second_result["updated"], 1)
        self.assertEqual(GenerationObservation.objects.count(), 1)

        observation = GenerationObservation.objects.get()
        self.assertEqual(observation.energy_mwh, Decimal("30.000"))

    def test_invalid_row_does_not_stop_later_rows(self):
        csv_content = (
            "observation_type,station_id,timestamp,source,energy_mwh\n"
            "generation,99999,2026-01-01T10:00:00Z,test,25.000\n"
            f"generation,{self.station.pk},2026-01-01T11:00:00Z,"
            "test,30.000\n"
        )

        result = import_observations(self.upload(csv_content))

        self.assertEqual(result["created"], 1)
        self.assertEqual(result["rejected"], 1)
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(result["errors"][0]["row"], 2)

    def test_negative_generation_energy_is_rejected(self):
        csv_content = (
            "observation_type,station_id,timestamp,source,energy_mwh\n"
            f"generation,{self.station.pk},2026-01-01T10:00:00Z,"
            "test,-25.000\n"
        )

        result = import_observations(self.upload(csv_content))

        self.assertEqual(result["created"], 0)
        self.assertEqual(result["rejected"], 1)
        self.assertEqual(GenerationObservation.objects.count(), 0)

    def test_invalid_timestamp_is_rejected(self):
        csv_content = (
            "observation_type,station_id,timestamp,source,energy_mwh\n"
            f"generation,{self.station.pk},invalid,test,25.000\n"
        )

        result = import_observations(self.upload(csv_content))

        self.assertEqual(result["rejected"], 1)
        self.assertEqual(GenerationObservation.objects.count(), 0)

    def test_missing_generation_energy_is_rejected(self):
        csv_content = (
            "observation_type,station_id,timestamp,source,energy_mwh\n"
            f"generation,{self.station.pk},2026-01-01T10:00:00Z,"
            "test,\n"
        )

        result = import_observations(self.upload(csv_content))

        self.assertEqual(result["rejected"], 1)
        self.assertEqual(GenerationObservation.objects.count(), 0)

    def test_missing_required_columns_returns_error(self):
        csv_content = "station_id,timestamp,source\n1,2026-01-01,test\n"

        result = import_observations(self.upload(csv_content))

        self.assertEqual(result["created"], 0)
        self.assertEqual(result["rejected"], 0)
        self.assertEqual(len(result["errors"]), 1)
