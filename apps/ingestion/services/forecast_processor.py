import json
import logging
from datetime import datetime
from pathlib import Path

import cfgrib
import numpy as np
import xarray as xr
from django.conf import settings
from django.contrib.gis.gdal import DataSource
from rasterio.features import geometry_mask
from rasterio.transform import from_origin

logger = logging.getLogger(__name__)


class ForecastProcessingError(Exception):
    """Raised when downloaded forecast data cannot be processed."""


class ForecastProcessor:
    """Decode, normalize, clip, and save numerical weather forecasts."""

    def __init__(
        self,
        data_dir: Path | str | None = None,
        basin_path: Path | str | None = None,
    ):
        self.data_dir = Path(data_dir or settings.FORECAST_DATA_DIR)
        self.basin_path = Path(basin_path or settings.TANA_BASIN_SHP)

        self.processed_dir = self.data_dir / "processed"
        self.processed_dir.mkdir(parents=True, exist_ok=True)

    def process(
        self,
        source_name: str,
        raw_path: Path | str,
        issue_time: datetime,
        horizon_hours: int,
    ) -> Path:
        """Create a basin-clipped NetCDF forecast from a GRIB file."""
        raw_path = Path(raw_path)

        if not raw_path.is_file():
            raise ForecastProcessingError(f"Forecast file does not exist: {raw_path}")

        if source_name not in {"ecmwf_ifs", "noaa_gefs"}:
            raise ForecastProcessingError(f"Unsupported forecast source: {source_name}")

        if horizon_hours <= 0:
            raise ValueError("horizon_hours must be positive.")

        try:
            datasets = self._open_grib(raw_path)

            try:
                precipitation_ds = self._find_variable(datasets, "tp")
                temperature_ds = self._find_variable(datasets, "t2m")

                precipitation = self._normalize_precipitation(precipitation_ds["tp"])
                temperature = self._normalize_temperature(temperature_ds["t2m"])

                dataset = self._build_dataset(
                    precipitation,
                    temperature,
                    horizon_hours,
                )

                dataset = self._clip_to_basin(dataset)

                if dataset.sizes.get("time", 0) == 0:
                    raise ForecastProcessingError(
                        "No forecast steps remain after processing."
                    )

                output_dir = self.processed_dir / source_name
                output_dir.mkdir(parents=True, exist_ok=True)

                output_path = output_dir / (
                    f"{source_name}_{issue_time:%Y%m%d_%H}z_{horizon_hours}h.nc"
                )

                dataset.attrs.update(
                    {
                        "source": source_name,
                        "issue_time": issue_time.isoformat(),
                        "requested_horizon_hours": horizon_hours,
                        "crs": "EPSG:4326",
                        "processing": (
                            "Precipitation converted to interval "
                            "accumulation; temperature converted "
                            "to degrees Celsius; clipped to Tana "
                            "River Basin polygon."
                        ),
                    }
                )

                encoding = {
                    "precipitation": {
                        "zlib": True,
                        "complevel": 4,
                        "dtype": "float32",
                    },
                    "temperature": {
                        "zlib": True,
                        "complevel": 4,
                        "dtype": "float32",
                    },
                }

                dataset.to_netcdf(
                    output_path,
                    engine="netcdf4",
                    encoding=encoding,
                )

                return output_path

            finally:
                for opened_dataset in datasets:
                    opened_dataset.close()

        except ForecastProcessingError:
            raise
        except Exception as exc:
            raise ForecastProcessingError(
                f"Failed to process {source_name} forecast: {exc}"
            ) from exc

    @staticmethod
    def _open_grib(path: Path) -> list[xr.Dataset]:
        datasets = cfgrib.open_datasets(str(path))

        if not datasets:
            raise ForecastProcessingError(f"No GRIB datasets found in {path}.")

        return datasets

    @staticmethod
    def _find_variable(
        datasets: list[xr.Dataset],
        variable_name: str,
    ) -> xr.Dataset:
        for dataset in datasets:
            if variable_name in dataset.data_vars:
                return dataset

        raise ForecastProcessingError(f"GRIB variable {variable_name!r} was not found.")

    @staticmethod
    def _normalize_precipitation(
        precipitation: xr.DataArray,
    ) -> xr.DataArray:
        """Convert cumulative precipitation to interval mm."""
        if "step" not in precipitation.dims:
            raise ForecastProcessingError(
                "Precipitation data has no forecast-step dimension."
            )

        precipitation = precipitation.sortby("step")

        step_hours = (precipitation["step"].values / np.timedelta64(1, "h")).astype(int)

        if len(step_hours) == 0:
            raise ForecastProcessingError(
                "Precipitation data contains no forecast steps."
            )

        if np.any(np.diff(step_hours) <= 0):
            raise ForecastProcessingError(
                "Precipitation forecast steps are not increasing."
            )

        units = precipitation.attrs.get("units", "").lower()

        if units in {"m", "metre", "meter", "metres", "meters"}:
            precipitation = precipitation * 1000.0
        elif units in {"kg m**-2", "kg m-2", "mm"}:
            # 1 kg/m² of liquid water is equivalent to 1 mm.
            precipitation = precipitation.astype("float32")
        else:
            raise ForecastProcessingError(f"Unsupported precipitation units: {units!r}")

        # GRIB accumulation fields represent accumulation from
        # forecast initialization (0-step) to each forecast step.
        first_interval = precipitation.isel(step=[0])
        subsequent_intervals = precipitation.diff("step")

        interval_precipitation = xr.concat(
            [first_interval, subsequent_intervals],
            dim="step",
        )

        interval_precipitation = interval_precipitation.assign_coords(
            step=precipitation["step"]
        )

        # Small negative values can arise from floating-point noise.
        interval_precipitation = interval_precipitation.clip(min=0)

        interval_precipitation.name = "precipitation"
        interval_precipitation.attrs = {
            "long_name": "Interval accumulated precipitation",
            "units": "mm",
            "description": (
                "Precipitation accumulated between the previous "
                "forecast step and this forecast step."
            ),
        }

        return interval_precipitation.astype("float32")

    @staticmethod
    def _normalize_temperature(
        temperature: xr.DataArray,
    ) -> xr.DataArray:
        """Convert 2-metre temperature to degrees Celsius."""
        units = temperature.attrs.get("units", "").lower()

        if units in {"k", "kelvin"}:
            temperature = temperature - 273.15
        elif units not in {"c", "degc", "°c", "degrees_celsius"}:
            raise ForecastProcessingError(f"Unsupported temperature units: {units!r}")

        temperature.name = "temperature"
        temperature.attrs = {
            "long_name": "2 metre air temperature",
            "units": "degree_Celsius",
        }

        return temperature.astype("float32")

    @staticmethod
    def _build_dataset(
        precipitation: xr.DataArray,
        temperature: xr.DataArray,
        horizon_hours: int,
    ) -> xr.Dataset:
        """Align variables and expose valid forecast times."""
        precipitation_steps = precipitation["step"].values
        temperature_steps = temperature["step"].values

        common_steps = np.intersect1d(
            precipitation_steps,
            temperature_steps,
        )

        if len(common_steps) == 0:
            raise ForecastProcessingError(
                "Precipitation and temperature have no common steps."
            )

        precipitation = precipitation.sel(step=common_steps)
        temperature = temperature.sel(step=common_steps)

        step_hours = (common_steps / np.timedelta64(1, "h")).astype(int)

        keep = step_hours <= horizon_hours

        precipitation = precipitation.isel(step=keep)
        temperature = temperature.isel(step=keep)
        common_steps = common_steps[keep]

        if len(common_steps) == 0:
            raise ForecastProcessingError(
                "No forecast steps fall within the requested horizon."
            )

        valid_times = precipitation["time"].values + common_steps

        precipitation = precipitation.assign_coords(
            time=("step", valid_times)
        ).swap_dims({"step": "time"})

        temperature = temperature.assign_coords(time=("step", valid_times)).swap_dims(
            {"step": "time"}
        )

        precipitation = precipitation.drop_vars(
            ["step", "valid_time"],
            errors="ignore",
        )
        temperature = temperature.drop_vars(
            ["step", "valid_time"],
            errors="ignore",
        )

        dataset = xr.Dataset(
            {
                "precipitation": precipitation,
                "temperature": temperature,
            }
        )

        return dataset.sortby("time")

    def _clip_to_basin(self, dataset: xr.Dataset) -> xr.Dataset:
        """Subset the grid and mask cells outside the basin polygon."""
        if not self.basin_path.is_file():
            raise ForecastProcessingError(
                f"Tana basin shapefile not found: {self.basin_path}"
            )

        layer = DataSource(str(self.basin_path))[0]

        if len(layer) == 0:
            raise ForecastProcessingError("Tana basin shapefile contains no features.")

        geometry = json.loads(layer[0].geom.json)

        # Ensure consistent north-to-south and west-to-east order.
        dataset = dataset.sortby("latitude", ascending=False)
        dataset = dataset.sortby("longitude")

        lat_values = dataset["latitude"].values
        lon_values = dataset["longitude"].values

        if len(lat_values) < 2 or len(lon_values) < 2:
            raise ForecastProcessingError(
                "Forecast grid is too small for spatial masking."
            )

        lat_resolution = float(np.median(np.abs(np.diff(lat_values))))
        lon_resolution = float(np.median(np.abs(np.diff(lon_values))))

        envelope = layer[0].geom.envelope

        min_lon = envelope.min_x
        min_lat = envelope.min_y
        max_lon = envelope.max_x
        max_lat = envelope.max_y

        # Include a full grid cell around the polygon envelope so
        # boundary cells are available to the polygon mask.
        dataset = dataset.sel(
            latitude=slice(
                max_lat + lat_resolution,
                min_lat - lat_resolution,
            ),
            longitude=slice(
                min_lon - lon_resolution,
                max_lon + lon_resolution,
            ),
        )

        lat_values = dataset["latitude"].values
        lon_values = dataset["longitude"].values

        if len(lat_values) == 0 or len(lon_values) == 0:
            raise ForecastProcessingError(
                "Forecast grid does not overlap the Tana basin."
            )

        transform = from_origin(
            float(lon_values.min()) - lon_resolution / 2,
            float(lat_values.max()) + lat_resolution / 2,
            lon_resolution,
            lat_resolution,
        )

        mask = geometry_mask(
            [geometry],
            out_shape=(len(lat_values), len(lon_values)),
            transform=transform,
            invert=True,
            all_touched=True,
        )

        mask_array = xr.DataArray(
            mask,
            dims=("latitude", "longitude"),
            coords={
                "latitude": dataset["latitude"],
                "longitude": dataset["longitude"],
            },
        )

        dataset = dataset.where(mask_array)

        dataset = dataset.rename(
            {
                "latitude": "lat",
                "longitude": "lon",
            }
        )

        dataset["lat"].attrs = {
            "standard_name": "latitude",
            "units": "degrees_north",
        }
        dataset["lon"].attrs = {
            "standard_name": "longitude",
            "units": "degrees_east",
        }

        return dataset
