import tempfile
from datetime import UTC
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

import requests

from apps.ingestion.sources import (
    CHIRPSSource,
    IMERGSource,
    RainfallAuthenticationError,
    RainfallDownloadError,
)


class CHIRPSSourceTests(TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

        self.session = Mock()
        self.source = CHIRPSSource(
            Path(self.temp_dir.name),
            session=self.session,
        )

    def test_builds_digital_earth_africa_url(self):
        from datetime import date

        url = self.source._build_url(date(2025, 1, 1))

        self.assertEqual(
            url,
            (
                "https://deafrica-input-datasets.s3."
                "af-south-1.amazonaws.com/rainfall_chirps_daily/"
                "2025/01/chirps-v2.0_2025.01.01.tif"
            ),
        )

    def test_downloads_daily_raster_without_decompression(self):
        response = Mock()
        response.iter_content.return_value = [
            b"sample raster data",
        ]
        self.session.get.return_value = response

        from datetime import datetime

        paths = self.source.fetch(
            datetime(2025, 1, 1, tzinfo=UTC),
            datetime(2025, 1, 1, tzinfo=UTC),
            (-40.0, -5.0, 40.0, 5.0),
        )

        self.assertEqual(len(paths), 1)
        self.assertEqual(
            paths[0].name,
            "chirps-v2.0_2025.01.01.tif",
        )
        self.assertEqual(
            paths[0].read_bytes(),
            b"sample raster data",
        )

        response.close.assert_called_once()

    def test_downloads_multiple_daily_rasters(self):
        response = Mock()
        response.iter_content.return_value = [b"raster data"]
        self.session.get.return_value = response

        from datetime import datetime

        paths = self.source.fetch(
            datetime(2025, 1, 1, tzinfo=UTC),
            datetime(2025, 1, 3, tzinfo=UTC),
            (-40.0, -5.0, 40.0, 5.0),
        )

        self.assertEqual(len(paths), 3)
        self.assertEqual(self.session.get.call_count, 3)

    def test_skips_existing_raster(self):
        self.source.data_dir.mkdir(parents=True)

        existing = self.source.data_dir / "chirps-v2.0_2025.01.01.tif"
        existing.write_bytes(b"existing raster")

        from datetime import datetime

        paths = self.source.fetch(
            datetime(2025, 1, 1, tzinfo=UTC),
            datetime(2025, 1, 1, tzinfo=UTC),
            (-40.0, -5.0, 40.0, 5.0),
        )

        self.assertEqual(paths, [existing])
        self.session.get.assert_not_called()

    def test_cleans_partial_file_after_download_failure(self):
        response = Mock()
        response.raise_for_status.side_effect = requests.HTTPError("Download failed")
        self.session.get.return_value = response

        from datetime import datetime

        with self.assertRaises(RainfallDownloadError):
            self.source.fetch(
                datetime(2025, 1, 1, tzinfo=UTC),
                datetime(2025, 1, 1, tzinfo=UTC),
                (-40.0, -5.0, 40.0, 5.0),
            )

        partial = self.source.data_dir / "chirps-v2.0_2025.01.01.tif.part"

        self.assertFalse(partial.exists())
        response.close.assert_called_once()


class IMERGSourceTests(TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

        self.session = Mock()

        self.source = IMERGSource(
            Path(self.temp_dir.name),
            token="test-earthdata-token",
            session=self.session,
        )

    def test_downloads_cmr_discovered_granule(self):
        filename = "3B-HHR.test.V07B.HDF5"

        cmr_response = Mock()
        cmr_response.json.return_value = {
            "feed": {
                "entry": [
                    {
                        "time_start": "2024-01-01T00:00:00.000Z",
                        "time_end": "2024-01-01T00:29:59.999Z",
                        "links": [
                            {
                                "rel": ("http://esipfed.org/ns/fedsearch/1.1/data#"),
                                "href": (f"https://example.com/{filename}"),
                            }
                        ],
                    }
                ]
            }
        }

        data_response = Mock()
        data_response.iter_content.return_value = [b"sample HDF5 data"]

        self.session.get.side_effect = [
            cmr_response,
            data_response,
        ]

        from datetime import datetime

        paths = self.source.fetch(
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 30, tzinfo=UTC),
            (-40.0, -5.0, 40.0, 5.0),
        )

        self.assertEqual(len(paths), 1)
        self.assertEqual(paths[0].name, filename)
        self.assertEqual(
            paths[0].read_bytes(),
            b"sample HDF5 data",
        )

        download_call = self.session.get.call_args_list[1]

        self.assertEqual(
            download_call.kwargs["headers"]["Authorization"],
            "Bearer test-earthdata-token",
        )

    def test_requires_earthdata_token(self):
        source = IMERGSource(
            Path(self.temp_dir.name),
            token="",
            session=self.session,
        )

        from datetime import datetime

        with self.assertRaises(RainfallAuthenticationError):
            source.fetch(
                datetime(2024, 1, 1, tzinfo=UTC),
                datetime(2024, 1, 1, tzinfo=UTC),
                (-40.0, -5.0, 40.0, 5.0),
            )

        self.session.get.assert_not_called()

    def test_excludes_granule_starting_at_requested_end(self):
        from datetime import datetime

        granule = {
            "time_start": "2025-01-15T02:00:00.000Z",
            "time_end": "2025-01-15T02:29:59.999Z",
        }

        start = datetime(2025, 1, 15, 0, 0, tzinfo=UTC)
        end = datetime(2025, 1, 15, 2, 0, tzinfo=UTC)

        self.assertFalse(self.source._granule_overlaps_interval(granule, start, end))

    def test_includes_granule_ending_at_requested_end(self):
        from datetime import datetime

        granule = {
            "time_start": "2025-01-15T01:30:00.000Z",
            "time_end": "2025-01-15T01:59:59.999Z",
        }

        start = datetime(2025, 1, 15, 0, 0, tzinfo=UTC)
        end = datetime(2025, 1, 15, 2, 0, tzinfo=UTC)

        self.assertTrue(self.source._granule_overlaps_interval(granule, start, end))
