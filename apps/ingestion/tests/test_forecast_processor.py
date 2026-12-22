import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import numpy as np
import xarray as xr
from django.test import SimpleTestCase

from apps.ingestion.services.forecast_processor import (
    ForecastProcessingError,
    ForecastProcessor,
)


class ForecastProcessorTests(SimpleTestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

        self.root = Path(self.temp_dir.name)
        self.raw_path = self.root / "forecast.grib2"
        self.raw_path.write_bytes(b"synthetic-grib")

        # A square polygon covering the upper-left 2x2 grid cells.
        self.basin_path = self.root / "basin.geojson"
        self.basin_path.write_text(
            json.dumps(
                {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "properties": {},
                            "geometry": {
                                "type": "Polygon",
                                "coordinates": [
                                    [
                                        [0, 0],
                                        [2, 0],
                                        [2, 2],
                                        [0, 2],
                                        [0, 0],
                                    ]
                                ],
                            },
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

        self.steps = np.array(
            [3, 6],
            dtype="timedelta64[h]",
        )

    def _synthetic_datasets(self, precipitation_units="m"):
        coords = {
            "step": self.steps,
            "time": np.datetime64("2026-12-22T00:00:00"),
            "latitude": [1.5, 0.5, -0.5, -1.5],
            "longitude": [0.5, 1.5, 2.5, 3.5],
        }

        if precipitation_units == "m":
            # ECMWF: cumulative metres of water.
            precipitation_values = np.stack(
                [
                    np.full((4, 4), 0.003),
                    np.full((4, 4), 0.009),
                ]
            ).astype("float32")
        else:
            # GEFS: cumulative kg/m², equivalent to mm.
            precipitation_values = np.stack(
                [
                    np.full((4, 4), 3.0),
                    np.full((4, 4), 9.0),
                ]
            ).astype("float32")

        temperature_values = np.stack(
            [
                np.full((4, 4), 273.15),
                np.full((4, 4), 283.15),
            ]
        ).astype("float32")

        precipitation_ds = xr.Dataset(
            {
                "tp": (
                    ("step", "latitude", "longitude"),
                    precipitation_values,
                )
            },
            coords=coords,
        )
        precipitation_ds["tp"].attrs["units"] = precipitation_units

        temperature_ds = xr.Dataset(
            {
                "t2m": (
                    ("step", "latitude", "longitude"),
                    temperature_values,
                )
            },
            coords=coords,
        )
        temperature_ds["t2m"].attrs["units"] = "K"

        return [temperature_ds, precipitation_ds]

    def test_precipitation_is_converted_to_interval_mm(self):
        datasets = self._synthetic_datasets()

        result = ForecastProcessor._normalize_precipitation(datasets[1]["tp"])

        values = result[:, 0, 0].values

        np.testing.assert_allclose(values, [3.0, 6.0])
        self.assertEqual(result.attrs["units"], "mm")

    def test_gefs_precipitation_units_are_supported(self):
        datasets = self._synthetic_datasets("kg m**-2")

        result = ForecastProcessor._normalize_precipitation(datasets[1]["tp"])

        np.testing.assert_allclose(
            result[:, 0, 0].values,
            [3.0, 6.0],
            atol=1e-6,
        )

    def test_temperature_is_converted_to_celsius(self):
        datasets = self._synthetic_datasets()

        result = ForecastProcessor._normalize_temperature(datasets[0]["t2m"])

        np.testing.assert_allclose(
            result[:, 0, 0].values,
            [0.0, 10.0],
            atol=1e-4,
        )
        self.assertEqual(
            result.attrs["units"],
            "degree_Celsius",
        )

    @patch("apps.ingestion.services.forecast_processor.cfgrib.open_datasets")
    def test_process_creates_polygon_clipped_netcdf(
        self,
        open_datasets,
    ):
        open_datasets.return_value = self._synthetic_datasets()

        processor = ForecastProcessor(
            data_dir=self.root / "forecasts",
            basin_path=self.basin_path,
        )

        output_path = processor.process(
            source_name="ecmwf_ifs",
            raw_path=self.raw_path,
            issue_time=datetime(2026, 12, 22, tzinfo=UTC),
            horizon_hours=6,
        )

        self.assertTrue(output_path.is_file())

        with xr.open_dataset(output_path) as result:
            self.assertIn("precipitation", result.data_vars)
            self.assertIn("temperature", result.data_vars)

            np.testing.assert_allclose(
                result["precipitation"].sel(lat=1.5, lon=0.5).values,
                [3.0, 6.0],
            )

            np.testing.assert_allclose(
                result["temperature"].sel(lat=1.5, lon=0.5).values,
                [0.0, 10.0],
                atol=1e-4,
            )

            # This cell is outside the polygon.
            self.assertTrue(
                np.isnan(result["precipitation"].sel(lat=-0.5, lon=2.5).values).all()
            )

            self.assertEqual(
                result.attrs["source"],
                "ecmwf_ifs",
            )

    def test_missing_raw_file_raises_processing_error(self):
        processor = ForecastProcessor(
            data_dir=self.root / "forecasts",
            basin_path=self.basin_path,
        )

        with self.assertRaises(ForecastProcessingError):
            processor.process(
                "ecmwf_ifs",
                self.root / "missing.grib2",
                datetime(2026, 12, 22, tzinfo=UTC),
                168,
            )

    def test_unsupported_precipitation_units_are_rejected(self):
        precipitation = xr.DataArray(
            np.ones((2, 2, 2)),
            dims=("step", "latitude", "longitude"),
            coords={
                "step": self.steps,
                "latitude": [1.5, 0.5],
                "longitude": [0.5, 1.5],
            },
            attrs={"units": "unknown"},
        )

        with self.assertRaises(ForecastProcessingError):
            ForecastProcessor._normalize_precipitation(precipitation)
