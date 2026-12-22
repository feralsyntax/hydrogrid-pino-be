from abc import ABC, abstractmethod
from datetime import UTC, datetime
from pathlib import Path

ForecastBoundingBox = tuple[float, float, float, float]


class ForecastSourceError(Exception):
    """Base exception for forecast source failures."""


class ForecastDownloadError(ForecastSourceError):
    """Raised when forecast data cannot be downloaded."""


class ForecastSource(ABC):
    """Base interface for numerical weather forecast providers."""

    source_name = "unknown"
    request_timeout = 120

    def __init__(self, data_dir: Path | str):
        self.data_dir = Path(data_dir)
        self.raw_dir = self.data_dir / "raw" / self.source_name
        self.raw_dir.mkdir(parents=True, exist_ok=True)

    def fetch(
        self,
        issue_time: datetime,
        horizon_hours: int,
        bbox: ForecastBoundingBox,
    ) -> Path:
        """Download forecast data and return its local file path."""
        if issue_time.tzinfo is None or issue_time.utcoffset() is None:
            raise ValueError("issue_time must be timezone-aware.")

        if horizon_hours <= 0:
            raise ValueError("horizon_hours must be greater than zero.")

        west, south, east, north = bbox

        if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            raise ValueError("Invalid bounding box.")

        issue_time = issue_time.astimezone(UTC)

        try:
            path = self._fetch(issue_time, horizon_hours, bbox)
        except ForecastSourceError:
            raise
        except Exception as exc:
            raise ForecastDownloadError(
                f"{self.source_name} forecast download failed: {exc}"
            ) from exc

        if not path.is_file():
            raise ForecastDownloadError(
                f"{self.source_name} did not produce a forecast file."
            )

        return path

    @abstractmethod
    def _fetch(
        self,
        issue_time: datetime,
        horizon_hours: int,
        bbox: ForecastBoundingBox,
    ) -> Path:
        """Provider-specific download implementation."""
        raise NotImplementedError
