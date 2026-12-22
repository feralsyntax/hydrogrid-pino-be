from datetime import datetime
from pathlib import Path

from ecmwf.opendata import Client

from .forecast_base import ForecastBoundingBox, ForecastSource


class ECMWFForecastSource(ForecastSource):
    source_name = "ecmwf_ifs"

    def _fetch(
        self,
        issue_time: datetime,
        horizon_hours: int,
        bbox: ForecastBoundingBox,
    ) -> Path:
        west, south, east, north = bbox

        # IFS high-resolution output: 3-hourly to 144h,
        # then 6-hourly.
        steps = list(range(3, min(horizon_hours, 144) + 1, 3))

        if horizon_hours > 144:
            steps.extend(range(150, horizon_hours + 1, 6))

        if not steps:
            raise ValueError("No supported forecast steps requested.")

        target = self.raw_dir / (f"ifs_{issue_time:%Y%m%d_%H}z_{horizon_hours}h.grib2")

        client = Client(source="ecmwf")

        client.retrieve(
            date=issue_time.strftime("%Y%m%d"),
            time=issue_time.hour,
            stream="oper",
            type="fc",
            model="ifs",
            resol="0p25",
            grid=[0.25, 0.25],
            area=[north, west, south, east],
            param=["tp", "2t"],
            step=steps,
            target=str(target),
        )

        return target
