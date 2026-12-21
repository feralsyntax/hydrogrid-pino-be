import gzip
import shutil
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

    BASE_URL = "https://data.chc.ucsb.edu/products/CHIRPS/v2.0/global_daily/tifs/p05/"

    def __init__(
        self,
        data_dir: Path,
        session=None,
    ):
        super().__init__(data_dir)
        self.session = session or requests.Session()

    def _build_url(self, date):
        filename = f"chirps-v2.0.{date:%Y.%m.%d}.tif.gz"

        return f"{self.BASE_URL}/{date:%Y}/{filename}"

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
            filename = f"chirps-v2.0.{current_date:%Y.%m.%d}.tif"

            output_path = self.data_dir / filename

            if output_path.exists() and output_path.stat().st_size > 0:
                downloaded.append(output_path)
                current_date += timedelta(days=1)
                continue

            url = self._build_url(current_date)

            compressed_path = output_path.with_suffix(".tif.gz")
            temporary_gz = Path(f"{compressed_path}.part")
            temporary_tif = Path(f"{output_path}.part")

            try:
                response = self.session.get(
                    url,
                    timeout=self.request_timeout,
                    stream=True,
                )
                response.raise_for_status()

                with temporary_gz.open("wb") as file:
                    for chunk in response.iter_content(1024 * 1024):
                        if chunk:
                            file.write(chunk)

                with gzip.open(temporary_gz, "rb") as source:
                    with temporary_tif.open("wb") as destination:
                        shutil.copyfileobj(source, destination)

                temporary_tif.replace(output_path)
                downloaded.append(output_path)

            except (requests.RequestException, OSError) as exc:
                raise RainfallDownloadError(
                    f"CHIRPS download failed for {current_date}: {exc}"
                ) from exc

            finally:
                temporary_gz.unlink(missing_ok=True)
                temporary_tif.unlink(missing_ok=True)

            current_date += timedelta(days=1)

        return downloaded
