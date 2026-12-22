from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from apps.ingestion.sources import (
    ECMWFForecastSource,
    NOAAGEFSForecastSource,
)


class ECMWFForecastSourceTests(SimpleTestCase):
    @patch("apps.ingestion.sources.ecmwf.Client")
    def test_fetch_requests_seven_day_forecast(self, client_class):
        with TemporaryDirectory() as directory:
            source = ECMWFForecastSource(directory)
            client = client_class.return_value

            def create_target(**kwargs):
                Path(kwargs["target"]).write_bytes(b"GRIBtest")

            client.retrieve.side_effect = create_target

            path = source.fetch(
                datetime(2026, 12, 22, tzinfo=UTC),
                168,
                (36.5, -3.2, 40.6, 0.5),
            )

            self.assertTrue(path.is_file())

            request = client.retrieve.call_args.kwargs
            self.assertEqual(request["param"], ["tp", "2t"])
            self.assertEqual(request["resol"], "0p25")
            self.assertEqual(request["step"][-1], 168)
            self.assertEqual(request["step"][-2], 162)


class NOAAGEFSForecastSourceTests(SimpleTestCase):
    @patch("apps.ingestion.sources.noaa_gefs.requests.get")
    def test_fetch_downloads_and_combines_steps(self, get):
        get.return_value = MagicMock(
            status_code=200,
            content=b"GRIBforecast",
        )
        get.return_value.raise_for_status.return_value = None

        with TemporaryDirectory() as directory:
            source = NOAAGEFSForecastSource(directory)

            path = source.fetch(
                datetime(2026, 12, 22, tzinfo=UTC),
                6,
                (36.5, -3.2, 40.6, 0.5),
            )

            self.assertTrue(path.is_file())
            self.assertEqual(get.call_count, 2)
            self.assertEqual(
                path.read_bytes(),
                b"GRIBforecastGRIBforecast",
            )
