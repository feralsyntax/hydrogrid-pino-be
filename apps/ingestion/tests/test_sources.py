import gzip
import tempfile
from datetime import UTC
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from apps.ingestion.sources import (
    CHIRPSSource,
    IMERGSource,
    RainfallAuthenticationError,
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

    def test_downloads_and_decompresses_daily_raster(self):
        response = Mock()
        response.iter_content.return_value = [gzip.compress(b"sample raster data")]

        self.session.get.return_value = response

        paths = self.source.fetch(
            start=__import__("datetime").datetime(
                2024,
                1,
                1,
                tzinfo=__import__("datetime").timezone.utc,
            ),
            end=__import__("datetime").datetime(
                2024,
                1,
                1,
                tzinfo=__import__("datetime").timezone.utc,
            ),
            bbox=(-40.0, -5.0, 40.0, 5.0),
        )

        self.assertEqual(len(paths), 1)
        self.assertTrue(paths[0].exists())
        self.assertEqual(
            paths[0].read_bytes(),
            b"sample raster data",
        )

    def test_skips_existing_raster(self):
        self.source.data_dir.mkdir(parents=True)

        existing = self.source.data_dir / "chirps-v2.0.2024.01.01.tif"
        existing.write_bytes(b"existing raster")

        from datetime import datetime

        paths = self.source.fetch(
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 1, tzinfo=UTC),
            (-40.0, -5.0, 40.0, 5.0),
        )

        self.assertEqual(paths, [existing])
        self.session.get.assert_not_called()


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
                        "links": [
                            {
                                "rel": ("http://esipfed.org/ns/fedsearch/1.1/data#"),
                                "href": (f"https://example.com/{filename}"),
                            }
                        ]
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
            datetime(2024, 1, 1, tzinfo=UTC),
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
