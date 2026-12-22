from datetime import timedelta
from pathlib import Path

import requests

from .base import (
    BoundingBox,
    RainfallDownloadError,
    RainfallSource,
)


class CHIRPSSource(RainfallSource):
    """Downloader for CHIRPS v2 daily rainfall GeoTIFF data."""

    source_name = "chirps"

    BASE_URL = (
        "https://deafrica-input-datasets.s3."
        "af-south-1.amazonaws.com/rainfall_chirps_daily"
    )

    def __init__(
        self,
        data_dir: Path,
        session=None,
    ):
        super().__init__(data_dir)
        self.session = session or requests.Session()

    def _build_url(self, date):
        filename = f"chirps-v2.0_{date:%Y.%m.%d}.tif"

        return f"{self.BASE_URL}/{date:%Y}/{date:%m}/{filename}"

    def _fetch(
        self,
        start,
        end,
        bbox: BoundingBox,
    ) -> list[Path]:
        start_date = self._to_utc(start).date()
        end_date = self._to_utc(end).date()

        downloaded = []
        current_date = start_date

        while current_date <= end_date:
            filename = f"chirps-v2.0_{current_date:%Y.%m.%d}.tif"
            output_path = self.data_dir / filename

            if output_path.exists() and output_path.stat().st_size > 0:
                downloaded.append(output_path)
                current_date += timedelta(days=1)
                continue

            url = self._build_url(current_date)
            temporary_path = Path(f"{output_path}.part")
            response = None

            try:
                response = self.session.get(
                    url,
                    timeout=self.request_timeout,
                    stream=True,
                )
                response.raise_for_status()

                with temporary_path.open("wb") as file:
                    for chunk in response.iter_content(1024 * 1024):
                        if chunk:
                            file.write(chunk)

                if not temporary_path.exists() or temporary_path.stat().st_size == 0:
                    raise RainfallDownloadError(
                        f"Empty CHIRPS raster downloaded for {current_date}"
                    )

                temporary_path.replace(output_path)
                downloaded.append(output_path)

            except (requests.RequestException, OSError) as exc:
                raise RainfallDownloadError(
                    f"CHIRPS download failed for {current_date}: {exc}"
                ) from exc

            finally:
                if response is not None:
                    response.close()

                temporary_path.unlink(missing_ok=True)

            current_date += timedelta(days=1)

        return downloaded
