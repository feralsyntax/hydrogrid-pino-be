from abc import ABC, abstractmethod
from datetime import UTC, datetime
from math import isfinite
from pathlib import Path

BoundingBox = tuple[float, float, float, float]


class RainfallSourceError(Exception):
    """Base exception for rainfall source failures."""


class RainfallDownloadError(RainfallSourceError):
    """Raised when rainfall data cannot be downloaded."""


class RainfallAuthenticationError(RainfallSourceError):
    """Raised when provider authentication fails."""


class RainfallSource(ABC):
    """
    Common interface for rainfall data providers.

    Bounding boxes use (west, south, east, north).
    Date ranges are inclusive.
    """

    source_name: str

    def __init__(self, data_dir: Path):
        if not getattr(self, "source_name", None):
            raise ValueError("Rainfall source must define source_name.")

        self.data_dir = Path(data_dir) / "raw" / self.source_name

    def fetch(
        self,
        start: datetime,
        end: datetime,
        bbox: BoundingBox,
    ) -> list[Path]:
        """
        Download rainfall files for the requested period and region.

        Returns paths to downloaded source files.
        """
        self._validate_request(start, end, bbox)

        self.data_dir.mkdir(parents=True, exist_ok=True)

        return self._fetch(start, end, bbox)

    @abstractmethod
    def _fetch(
        self,
        start: datetime,
        end: datetime,
        bbox: BoundingBox,
    ) -> list[Path]:
        """Implement provider-specific data retrieval."""

    @staticmethod
    def _validate_request(
        start: datetime,
        end: datetime,
        bbox: BoundingBox,
    ) -> None:
        if not isinstance(start, datetime) or not isinstance(end, datetime):
            raise TypeError("start and end must be datetime objects.")

        if (
            start.tzinfo is None
            or end.tzinfo is None
            or start.utcoffset() is None
            or end.utcoffset() is None
        ):
            raise ValueError("start and end must be timezone-aware.")

        start_utc = start.astimezone(UTC)
        end_utc = end.astimezone(UTC)

        if start_utc > end_utc:
            raise ValueError("start must not be later than end.")

        if len(bbox) != 4:
            raise ValueError("bbox must contain west, south, east and north.")

        west, south, east, north = bbox

        if not all(isfinite(value) for value in bbox):
            raise ValueError("Bounding box coordinates must be finite.")

        if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            raise ValueError("Invalid geographic bounding box.")
