import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import h5py
import numpy as np
import rasterio
import xarray as xr
from rasterio.io import MemoryFile
from rasterio.mask import mask
from rasterio.transform import from_origin


@dataclass(frozen=True)
class ProcessedRainfallDataset:
    source: str
    start_time: datetime
    end_time: datetime
    file_path: Path
    checksum: str
    bbox: tuple[float, float, float, float]


class RainfallProcessingError(Exception):
    """Raised when rainfall data cannot be processed or validated."""


class RainfallProcessor:
    """Processes CHIRPS and IMERG files into clipped NetCDF datasets."""

    SUPPORTED_SOURCES = {"chirps", "imerg"}

    def __init__(self, output_dir: Path):
        self.output_dir = Path(output_dir)

    def process_file(
        self,
        source: str,
        file_path: Path,
        bbox: tuple[float, float, float, float],
    ) -> ProcessedRainfallDataset:
        source = source.lower()
        file_path = Path(file_path)

        if source not in self.SUPPORTED_SOURCES:
            raise RainfallProcessingError(f"Unsupported rainfall source: {source}")

        self._validate_bbox(bbox)

        if not file_path.is_file() or file_path.stat().st_size == 0:
            raise RainfallProcessingError(
                f"Source file does not exist or is empty: {file_path}"
            )

        timestamp = self._extract_timestamp(source, file_path)

        output_dir = self.output_dir / source
        output_dir.mkdir(parents=True, exist_ok=True)

        bbox_hash = hashlib.sha256(
            ",".join(f"{value:.6f}" for value in bbox).encode()
        ).hexdigest()[:12]

        output_path = output_dir / f"{file_path.stem}_{bbox_hash}.nc"

        if self._is_valid_existing(output_path):
            return self._result(source, timestamp, output_path, bbox)

        try:
            if source == "chirps":
                data, transform = self._read_chirps(file_path, bbox)
                units = "mm/day"
            else:
                data, transform = self._read_imerg(file_path, bbox)
                units = "mm/hr"

            dataset = self._build_dataset(
                data=data,
                transform=transform,
                timestamp=timestamp,
                source=source,
                units=units,
                bbox=bbox,
            )

            self._validate_dataset(dataset)

            temporary_path = Path(f"{output_path}.part")

            try:
                dataset.to_netcdf(
                    temporary_path,
                    engine="netcdf4",
                )
                temporary_path.replace(output_path)
            finally:
                temporary_path.unlink(missing_ok=True)
                dataset.close()

            return self._result(source, timestamp, output_path, bbox)

        except RainfallProcessingError:
            raise
        except Exception as exc:
            raise RainfallProcessingError(
                f"Failed to process {source} file {file_path.name}: {exc}"
            ) from exc

    @staticmethod
    def _validate_bbox(bbox):
        if len(bbox) != 4:
            raise RainfallProcessingError(
                "bbox must contain west, south, east and north."
            )

        west, south, east, north = bbox

        if not (
            np.all(np.isfinite(bbox))
            and -180 <= west < east <= 180
            and -90 <= south < north <= 90
        ):
            raise RainfallProcessingError("Invalid geographic bounding box.")

    @staticmethod
    def _extract_timestamp(source, file_path):
        if source == "chirps":
            match = re.search(
                r"chirps-v2\.0[._](\d{4})[._](\d{2})[._](\d{2})",
                file_path.name,
            )

            if not match:
                raise RainfallProcessingError(
                    f"Cannot extract CHIRPS date from {file_path.name}"
                )

            return datetime(
                *map(int, match.groups()),
                tzinfo=UTC,
            )

        match = re.search(
            r"\.3IMERG\.(\d{8})-S(\d{6})",
            file_path.name,
        )

        if not match:
            raise RainfallProcessingError(
                f"Cannot extract IMERG timestamp from {file_path.name}"
            )

        date_part, time_part = match.groups()

        return datetime.strptime(
            f"{date_part}{time_part}",
            "%Y%m%d%H%M%S",
        ).replace(tzinfo=UTC)

    @staticmethod
    def _geometry(bbox):
        west, south, east, north = bbox

        return {
            "type": "Polygon",
            "coordinates": [
                [
                    [west, south],
                    [east, south],
                    [east, north],
                    [west, north],
                    [west, south],
                ]
            ],
        }

    def _read_chirps(self, file_path, bbox):
        with rasterio.open(file_path) as source:
            if source.crs is None or not source.crs.is_geographic:
                raise RainfallProcessingError(
                    "CHIRPS raster must have a geographic CRS."
                )

            if source.count < 1:
                raise RainfallProcessingError("CHIRPS raster contains no data bands.")

            data = source.read(1).astype(np.float32)

            if source.nodata is not None:
                data[data == source.nodata] = np.nan

            with MemoryFile() as memory_file:
                with memory_file.open(
                    driver="GTiff",
                    height=source.height,
                    width=source.width,
                    count=1,
                    dtype="float32",
                    crs=source.crs,
                    transform=source.transform,
                    nodata=np.nan,
                ) as raster:
                    raster.write(data, 1)

                    clipped, transform = mask(
                        raster,
                        [self._geometry(bbox)],
                        crop=True,
                        indexes=1,
                        filled=True,
                        nodata=np.nan,
                    )

        return np.asarray(clipped, dtype=np.float32), transform

    def _read_imerg(self, file_path, bbox):
        with h5py.File(file_path, "r") as source:
            grid = source.get("Grid")

            if grid is None:
                raise RainfallProcessingError(
                    "IMERG file does not contain the Grid group."
                )

            if "precipitation" not in grid:
                raise RainfallProcessingError(
                    "IMERG V07 precipitation variable is missing."
                )

            precipitation = np.asarray(
                grid["precipitation"][:],
                dtype=np.float32,
            ).squeeze()

            longitude = np.asarray(
                grid["lon"][:],
                dtype=np.float64,
            ).squeeze()

            latitude = np.asarray(
                grid["lat"][:],
                dtype=np.float64,
            ).squeeze()

            fill_value = grid["precipitation"].attrs.get("_FillValue", -9999.9)

        if precipitation.ndim != 2:
            raise RainfallProcessingError(
                "IMERG precipitation must resolve to a 2D grid."
            )

        if precipitation.shape == (
            longitude.size,
            latitude.size,
        ):
            precipitation = precipitation.T

        elif precipitation.shape != (
            latitude.size,
            longitude.size,
        ):
            raise RainfallProcessingError(
                "IMERG precipitation dimensions do not match coordinates."
            )

        if not (
            np.all(np.isfinite(longitude))
            and np.all(np.isfinite(latitude))
            and longitude.size >= 2
            and latitude.size >= 2
        ):
            raise RainfallProcessingError("IMERG spatial coordinates are invalid.")

        # Sort longitude west-to-east and latitude south-to-north.
        lon_order = np.argsort(longitude)
        lat_order = np.argsort(latitude)

        longitude = longitude[lon_order]
        latitude = latitude[lat_order]

        precipitation = precipitation[lat_order, :][:, lon_order]

        precipitation[
            (~np.isfinite(precipitation))
            | (precipitation <= fill_value)
            | (precipitation < 0)
        ] = np.nan

        lon_resolution = float(np.median(np.diff(longitude)))
        lat_resolution = float(np.median(np.diff(latitude)))

        if lon_resolution <= 0 or lat_resolution <= 0:
            raise RainfallProcessingError("IMERG coordinate resolution is invalid.")

        transform = from_origin(
            longitude[0] - lon_resolution / 2,
            latitude[-1] + lat_resolution / 2,
            lon_resolution,
            lat_resolution,
        )

        # Rasterio requires rows ordered north-to-south.
        raster_data = precipitation[::-1, :]

        with MemoryFile() as memory_file:
            with memory_file.open(
                driver="GTiff",
                height=raster_data.shape[0],
                width=raster_data.shape[1],
                count=1,
                dtype="float32",
                crs="EPSG:4326",
                transform=transform,
                nodata=np.nan,
            ) as raster:
                raster.write(raster_data, 1)

                clipped, clipped_transform = mask(
                    raster,
                    [self._geometry(bbox)],
                    crop=True,
                    indexes=1,
                    filled=True,
                    nodata=np.nan,
                )

        return np.asarray(clipped, dtype=np.float32), clipped_transform

    @staticmethod
    def _build_dataset(
        data,
        transform,
        timestamp,
        source,
        units,
        bbox,
    ):
        height, width = data.shape

        longitude = transform.c + (np.arange(width) + 0.5) * transform.a

        latitude = transform.f + (np.arange(height) + 0.5) * transform.e

        # Xarray output uses ascending latitude.
        data = data[::-1, :]
        latitude = latitude[::-1]

        dataset = xr.Dataset(
            data_vars={
                "precipitation": (
                    ("time", "lat", "lon"),
                    data[np.newaxis, :, :],
                    {
                        "units": units,
                        "long_name": "Precipitation",
                    },
                )
            },
            coords={
                "time": [
                    np.datetime64(
                        timestamp.replace(tzinfo=None),
                        "ns",
                    )
                ],
                "lat": latitude,
                "lon": longitude,
            },
            attrs={
                "source": source,
                "crs": "EPSG:4326",
                "bbox_west": bbox[0],
                "bbox_south": bbox[1],
                "bbox_east": bbox[2],
                "bbox_north": bbox[3],
                "time_standard": "UTC",
            },
        )

        return dataset

    @staticmethod
    def _validate_dataset(dataset):
        if "precipitation" not in dataset:
            raise RainfallProcessingError("Output is missing precipitation data.")

        precipitation = dataset["precipitation"]

        if precipitation.dims != ("time", "lat", "lon"):
            raise RainfallProcessingError("Unexpected precipitation dimensions.")

        if any(size == 0 for size in precipitation.shape):
            raise RainfallProcessingError("Output contains an empty dimension.")

        if not bool(precipitation.notnull().any()):
            raise RainfallProcessingError("Output contains no valid rainfall values.")

        if not np.all(np.diff(dataset.lat.values) > 0):
            raise RainfallProcessingError("Latitude coordinates must be ascending.")

        if not np.all(np.diff(dataset.lon.values) > 0):
            raise RainfallProcessingError("Longitude coordinates must be ascending.")

        valid_values = precipitation.values
        valid_values = valid_values[np.isfinite(valid_values)]

        if np.any(valid_values < 0):
            raise RainfallProcessingError("Rainfall values cannot be negative.")

    @staticmethod
    def _is_valid_existing(path):
        if not path.is_file() or path.stat().st_size == 0:
            return False

        try:
            with xr.open_dataset(path, engine="netcdf4") as dataset:
                RainfallProcessor._validate_dataset(dataset)

            return True

        except Exception:
            return False

    @staticmethod
    def _checksum(path):
        digest = hashlib.sha256()

        with path.open("rb") as file:
            for chunk in iter(
                lambda: file.read(1024 * 1024),
                b"",
            ):
                digest.update(chunk)

        return digest.hexdigest()

    def _result(self, source, timestamp, output_path, bbox):
        duration = timedelta(days=1) if source == "chirps" else timedelta(minutes=30)

        return ProcessedRainfallDataset(
            source=source,
            start_time=timestamp,
            end_time=timestamp + duration,
            file_path=output_path,
            checksum=self._checksum(output_path),
            bbox=bbox,
        )
