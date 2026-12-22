from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlparse

import requests

from .base import (
    BoundingBox,
    RainfallAuthenticationError,
    RainfallDownloadError,
    RainfallSource,
)


class IMERGSource(RainfallSource):
    """Downloader for NASA GPM IMERG V07 half-hourly data."""

    source_name = "imerg"

    CMR_URL = "https://cmr.earthdata.nasa.gov/search/granules.json"

    SHORT_NAME = "GPM_3IMERGHH"
    VERSION = "07"
    PAGE_SIZE = 2000

    def __init__(
        self,
        data_dir: Path,
        token: str,
        session=None,
    ):
        super().__init__(data_dir)

        self.token = token.strip() if token else ""

        self.session = session or requests.Session()

    def _search_granules(self, start, end, bbox):
        west, south, east, north = bbox

        params = {
            "short_name": self.SHORT_NAME,
            "version": self.VERSION,
            "temporal": (f"{start.isoformat()},{end.isoformat()}"),
            "bounding_box": (f"{west},{south},{east},{north}"),
            "page_size": self.PAGE_SIZE,
            "page_num": 1,
        }

        granules = []

        try:
            while True:
                response = self.session.get(
                    self.CMR_URL,
                    params=params,
                    timeout=self.request_timeout,
                )
                response.raise_for_status()

                entries = response.json().get("feed", {}).get("entry", [])

                granules.extend(entries)

                if len(entries) < self.PAGE_SIZE:
                    break

                params["page_num"] += 1

        except (requests.RequestException, ValueError) as exc:
            raise RainfallDownloadError(f"IMERG granule search failed: {exc}") from exc

        return granules

    @staticmethod
    def _extract_download_url(granule):
        for link in granule.get("links", []):
            relation = link.get("rel", "")

            if "data#" in relation and link.get("href", "").startswith("https://"):
                return link["href"]

        return None

    def _download_granule(self, url):
        filename = Path(unquote(urlparse(url).path)).name

        if not filename:
            raise RainfallDownloadError(f"Invalid IMERG download URL: {url}")

        output_path = self.data_dir / filename

        if output_path.exists() and output_path.stat().st_size > 0:
            return output_path

        temporary_path = Path(f"{output_path}.part")

        try:
            response = self.session.get(
                url,
                headers={"Authorization": f"Bearer {self.token}"},
                timeout=self.request_timeout,
                stream=True,
            )

            if response.status_code in (401, 403):
                raise RainfallAuthenticationError(
                    "NASA Earthdata authentication failed. Check NASA_EARTHDATA_TOKEN."
                )

            response.raise_for_status()

            with temporary_path.open("wb") as file:
                for chunk in response.iter_content(1024 * 1024):
                    if chunk:
                        file.write(chunk)

            if temporary_path.stat().st_size == 0:
                raise RainfallDownloadError(f"IMERG returned an empty file: {filename}")

            temporary_path.replace(output_path)

            return output_path

        except RainfallAuthenticationError:
            raise

        except (requests.RequestException, OSError) as exc:
            raise RainfallDownloadError(
                f"IMERG download failed for {filename}: {exc}"
            ) from exc

        finally:
            temporary_path.unlink(missing_ok=True)

    @staticmethod
    def _granule_overlaps_interval(granule, start, end):
        """Return whether a CMR granule overlaps [start, end)."""
        try:
            granule_start = datetime.fromisoformat(
                granule["time_start"].replace("Z", "+00:00")
            )
            granule_end = datetime.fromisoformat(
                granule["time_end"].replace("Z", "+00:00")
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise RainfallDownloadError(
                "CMR returned a granule with invalid temporal metadata."
            ) from exc

        return granule_start < end and granule_end > start

    def _fetch(
        self,
        start,
        end,
        bbox: BoundingBox,
    ) -> list[Path]:
        if not self.token:
            raise RainfallAuthenticationError(
                "NASA_EARTHDATA_TOKEN is required for IMERG."
            )

        start_utc = self._to_utc(start)
        end_utc = self._to_utc(end)

        granules = self._search_granules(
            start_utc,
            end_utc,
            bbox,
        )

        matching_granules = [
            granule
            for granule in granules
            if self._granule_overlaps_interval(
                granule,
                start_utc,
                end_utc,
            )
        ]

        urls = sorted(
            {
                url
                for granule in matching_granules
                if (url := self._extract_download_url(granule))
            }
        )

        if not urls:
            return []

        downloaded = []

        for url in urls:
            downloaded.append(self._download_granule(url))

        return downloaded
