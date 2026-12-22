from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import requests

from .forecast_base import (
    ForecastBoundingBox,
    ForecastDownloadError,
    ForecastSource,
)


class NOAAGEFSForecastSource(ForecastSource):
    source_name = "noaa_gefs"

    BASE_URL = "https://nomads.ncep.noaa.gov/cgi-bin/filter_gefs_atmos_0p50a.pl"

    MAX_WORKERS = 4

    def _download_step(
        self,
        issue_time: datetime,
        step: int,
        bbox: ForecastBoundingBox,
    ) -> tuple[int, bytes]:
        west, south, east, north = bbox
        cycle = f"{issue_time.hour:02d}"

        filename = f"gec00.t{cycle}z.pgrb2a.0p50.f{step:03d}"

        params = {
            "file": filename,
            "dir": (f"/gefs.{issue_time:%Y%m%d}/{cycle}/atmos/pgrb2ap5"),
            "var_APCP": "on",
            "var_TMP": "on",
            "lev_surface": "on",
            "lev_2_m_above_ground": "on",
            "subregion": "",
            "leftlon": west,
            "rightlon": east,
            "toplat": north,
            "bottomlat": south,
        }

        response = requests.get(
            self.BASE_URL,
            params=params,
            timeout=self.request_timeout,
        )
        response.raise_for_status()

        content = response.content

        # Reject HTML error pages and empty responses.
        if len(content) < 8 or not content.startswith(b"GRIB"):
            raise ForecastDownloadError(
                f"NOAA GEFS returned invalid GRIB data for forecast step {step}."
            )

        return step, content

    def _fetch(
        self,
        issue_time: datetime,
        horizon_hours: int,
        bbox: ForecastBoundingBox,
    ) -> Path:
        steps = list(range(3, horizon_hours + 1, 3))

        if not steps:
            raise ValueError("No supported forecast steps requested.")

        target = self.raw_dir / (f"gefs_{issue_time:%Y%m%d_%H}z_{horizon_hours}h.grib2")

        with ThreadPoolExecutor(max_workers=self.MAX_WORKERS) as executor:
            results = list(
                executor.map(
                    lambda step: self._download_step(
                        issue_time,
                        step,
                        bbox,
                    ),
                    steps,
                )
            )

        # Preserve chronological forecast-step ordering.
        results.sort(key=lambda item: item[0])

        temporary_target = target.with_suffix(".tmp")

        try:
            with temporary_target.open("wb") as output:
                for _, content in results:
                    output.write(content)

            temporary_target.replace(target)

        except OSError:
            temporary_target.unlink(missing_ok=True)
            raise

        return target
