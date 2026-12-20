from django.contrib import admin
from django.contrib.gis.geos import LineString, Point
from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.cascade.models import (
    ElevationStorageCurve,
    Reservoir,
    RiverReach,
    Station,
    TurbineUnit,
)


class CascadeModelTests(TestCase):
    def setUp(self):
        self.station_1 = Station.objects.create(
            name="Upper Dam",
            cascade_order=1,
            installed_capacity_mw=100,
            location=Point(36.8, -1.2, srid=4326),
        )

        self.station_2 = Station.objects.create(
            name="Lower Dam",
            cascade_order=2,
            installed_capacity_mw=80,
            location=Point(36.9, -1.3, srid=4326),
        )

        self.reservoir = Reservoir.objects.create(
            station=self.station_1,
            min_operating_level_m=100,
            max_operating_level_m=150,
            full_supply_level_m=145,
            dead_storage_m3=100000,
            live_storage_capacity_m3=500000,
        )

    def test_station_location_is_saved(self):
        station = Station.objects.get(pk=self.station_1.pk)

        self.assertAlmostEqual(station.location.x, 36.8)
        self.assertAlmostEqual(station.location.y, -1.2)

    def test_station_ordering(self):
        stations = list(Station.objects.all())

        self.assertEqual(
            [station.cascade_order for station in stations],
            [1, 2],
        )

    def test_station_rejects_nonpositive_capacity(self):
        station = Station(
            name="Invalid Dam",
            cascade_order=3,
            installed_capacity_mw=0,
            location=Point(36.7, -1.1, srid=4326),
        )

        with self.assertRaises(ValidationError):
            station.full_clean()

    def test_reservoir_is_linked_to_station(self):
        self.assertEqual(
            self.reservoir.station,
            self.station_1,
        )

        self.assertEqual(
            self.station_1.reservoir,
            self.reservoir,
        )

    def test_reservoir_rejects_invalid_operating_levels(self):
        reservoir = Reservoir(
            station=self.station_2,
            min_operating_level_m=150,
            max_operating_level_m=100,
            full_supply_level_m=120,
            dead_storage_m3=100000,
            live_storage_capacity_m3=500000,
        )

        with self.assertRaises(ValidationError):
            reservoir.full_clean()

    def test_reservoir_rejects_full_supply_outside_operating_range(self):
        reservoir = Reservoir(
            station=self.station_2,
            min_operating_level_m=100,
            max_operating_level_m=150,
            full_supply_level_m=160,
            dead_storage_m3=100000,
            live_storage_capacity_m3=500000,
        )

        with self.assertRaises(ValidationError):
            reservoir.full_clean()

    def test_elevation_storage_curve_relationship(self):
        point = ElevationStorageCurve.objects.create(
            reservoir=self.reservoir,
            elevation_m=120,
            storage_m3=200000,
            surface_area_m2=50000,
        )

        self.assertEqual(
            point.reservoir,
            self.reservoir,
        )

        self.assertEqual(
            self.reservoir.elevation_storage_points.count(),
            1,
        )

    def test_curve_storage_must_increase_with_elevation(self):
        ElevationStorageCurve.objects.create(
            reservoir=self.reservoir,
            elevation_m=120,
            storage_m3=200000,
            surface_area_m2=50000,
        )

        point = ElevationStorageCurve(
            reservoir=self.reservoir,
            elevation_m=130,
            storage_m3=150000,
            surface_area_m2=60000,
        )

        with self.assertRaises(ValidationError):
            point.full_clean()

    def test_river_reach_relationship_and_geometry(self):
        reach = RiverReach.objects.create(
            upstream_station=self.station_1,
            downstream_station=self.station_2,
            length_km=25,
            travel_time_hours=3,
            geometry=LineString(
                (36.8, -1.2),
                (36.9, -1.3),
                srid=4326,
            ),
            manning_roughness=0.035,
            slope=0.001,
            mean_channel_width_m=40,
        )

        self.assertEqual(
            reach.upstream_station,
            self.station_1,
        )

        self.assertEqual(
            reach.downstream_station,
            self.station_2,
        )

        self.assertEqual(reach.geometry.geom_type, "LineString")

    def test_river_reach_rejects_same_upstream_and_downstream_station(self):
        reach = RiverReach(
            upstream_station=self.station_1,
            downstream_station=self.station_1,
            length_km=25,
            travel_time_hours=3,
            geometry=LineString(
                (36.8, -1.2),
                (36.9, -1.3),
                srid=4326,
            ),
            manning_roughness=0.035,
            slope=0.001,
            mean_channel_width_m=40,
        )

        with self.assertRaises(ValidationError):
            reach.full_clean()

    def test_turbine_relationship_and_efficiency_curve(self):
        turbine = TurbineUnit.objects.create(
            station=self.station_1,
            rated_capacity_mw=50,
            rated_head_m=100,
            min_flow_m3s=10,
            max_flow_m3s=100,
            efficiency_curve=[
                {"flow_m3s": 10, "efficiency": 0.80},
                {"flow_m3s": 50, "efficiency": 0.92},
                {"flow_m3s": 100, "efficiency": 0.88},
            ],
        )

        self.assertEqual(turbine.station, self.station_1)
        self.assertEqual(self.station_1.turbine_units.count(), 1)
        self.assertEqual(len(turbine.efficiency_curve), 3)

    def test_turbine_rejects_invalid_efficiency(self):
        turbine = TurbineUnit(
            station=self.station_1,
            rated_capacity_mw=50,
            rated_head_m=100,
            min_flow_m3s=10,
            max_flow_m3s=100,
            efficiency_curve=[
                {"flow_m3s": 10, "efficiency": 1.2},
            ],
        )

        with self.assertRaises(ValidationError):
            turbine.full_clean()

    def test_turbine_rejects_invalid_flow_range(self):
        turbine = TurbineUnit(
            station=self.station_1,
            rated_capacity_mw=50,
            rated_head_m=100,
            min_flow_m3s=100,
            max_flow_m3s=10,
            efficiency_curve=[],
        )

        with self.assertRaises(ValidationError):
            turbine.full_clean()

    def test_all_models_are_registered_in_admin(self):
        models = (
            Station,
            Reservoir,
            ElevationStorageCurve,
            RiverReach,
            TurbineUnit,
        )

        for model in models:
            with self.subTest(model=model.__name__):
                self.assertIn(model, admin.site._registry)
