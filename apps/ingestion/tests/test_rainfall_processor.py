import tempfile
from datetime import UTC, datetime
from pathlib import Path
from unittest import TestCase

import h5py
import numpy as np
import rasterio
import xarray as xr
from rasterio.transform import from_origin

from apps.ingestion.services.rainfall_processor import (
    RainfallProcessingError,
    RainfallProcessor,
)


class RainfallProcessorTests(TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

        self.root = Path(self.temp_dir.name)
        self.processor = RainfallProcessor(self.root / "processed")

        self.bbox = (-1.0, -1.0, 1.0, 1.0)

    def create_chirps_fixture(self):
        path = self.root / "chirps-v2.0.2024.01.01.tif"

        with rasterio.open(
            path,
            "w",
            driver="GTiff",
            height=4,
            width=4,
            count=1,
            dtype="float32",
            crs="EPSG:4326",
            transform=from_origin(-2, 2, 1, 1),
            nodata=-9999,
        ) as dataset:
            dataset.write(
                np.arange(1, 17, dtype=np.float32).reshape(4, 4),
                1,
            )

        return path

    def create_imerg_fixture(self):
        path = (
            self.root / "3B-HHR.MS.MRG.3IMERG.20240101-S000000-E002959.0000.V07B.HDF5"
        )

        longitude = np.array(
            [-1.5, -0.5, 0.5, 1.5],
            dtype=np.float32,
        )

        latitude = np.array(
            [-1.5, -0.5, 0.5, 1.5],
            dtype=np.float32,
        )

        precipitation = np.arange(1, 17, dtype=np.float32).reshape(1, 4, 4)

        with h5py.File(path, "w") as dataset:
            grid = dataset.create_group("Grid")

            grid.create_dataset("lon", data=longitude)
            grid.create_dataset("lat", data=latitude)

            rainfall = grid.create_dataset(
                "precipitation",
                data=precipitation,
            )

            rainfall.attrs["_FillValue"] = -9999.9

        return path

    def test_processes_and_clips_chirps_raster(self):
        source = self.create_chirps_fixture()

        result = self.processor.process_file(
            "chirps",
            source,
            self.bbox,
        )

        self.assertTrue(result.file_path.exists())
        self.assertEqual(result.source, "chirps")
        self.assertEqual(
            result.start_time,
            datetime(2024, 1, 1, tzinfo=UTC),
        )
        self.assertEqual(
            result.end_time,
            datetime(2024, 1, 2, tzinfo=UTC),
        )
        self.assertEqual(len(result.checksum), 64)

        with xr.open_dataset(result.file_path) as dataset:
            self.assertEqual(
                dataset.precipitation.dims,
                ("time", "lat", "lon"),
            )
            self.assertEqual(
                dataset.precipitation.shape,
                (1, 2, 2),
            )
            self.assertEqual(
                dataset.precipitation.attrs["units"],
                "mm/day",
            )

    def test_processes_and_clips_imerg_hdf5(self):
        source = self.create_imerg_fixture()

        result = self.processor.process_file(
            "imerg",
            source,
            self.bbox,
        )

        self.assertTrue(result.file_path.exists())
        self.assertEqual(result.source, "imerg")
        self.assertEqual(
            result.end_time,
            datetime(
                2024,
                1,
                1,
                0,
                30,
                tzinfo=UTC,
            ),
        )
        self.assertEqual(len(result.checksum), 64)

        with xr.open_dataset(result.file_path) as dataset:
            self.assertEqual(
                dataset.precipitation.shape,
                (1, 2, 2),
            )
            self.assertEqual(
                dataset.precipitation.attrs["units"],
                "mm/hr",
            )

    def test_skips_existing_valid_output(self):
        source = self.create_chirps_fixture()

        first = self.processor.process_file("chirps", source, self.bbox)

        second = self.processor.process_file("chirps", source, self.bbox)

        self.assertEqual(first.file_path, second.file_path)
        self.assertEqual(first.checksum, second.checksum)

    def test_rejects_unsupported_source(self):
        source = self.create_chirps_fixture()

        with self.assertRaises(RainfallProcessingError):
            self.processor.process_file(
                "unsupported",
                source,
                self.bbox,
            )

    def test_rejects_invalid_bbox(self):
        source = self.create_chirps_fixture()

        with self.assertRaises(RainfallProcessingError):
            self.processor.process_file(
                "chirps",
                source,
                (-200, -1, 1, 1),
            )

    def test_rejects_missing_source_file(self):
        with self.assertRaises(RainfallProcessingError):
            self.processor.process_file(
                "chirps",
                self.root / "missing.tif",
                self.bbox,
            )

    def test_extracts_chirps_date_from_digital_earth_africa_filename(self):

        timestamp = RainfallProcessor._extract_timestamp(
            "chirps",
            Path("chirps-v2.0_2025.01.01.tif"),
        )

        self.assertEqual(
            timestamp,
            datetime(2025, 1, 1, tzinfo=UTC),
        )
