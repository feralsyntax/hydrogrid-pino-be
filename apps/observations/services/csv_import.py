import csv
import io
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ObjectDoesNotExist
from django.db import DataError, IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.cascade.models import Station
from apps.observations.models import (
    GenerationObservation,
    ReservoirObservation,
)

REQUIRED_COLUMNS = {
    "observation_type",
    "station_id",
    "timestamp",
    "source",
}

RESERVOIR_FIELDS = (
    "water_level_m",
    "storage_m3",
    "inflow_m3s",
    "outflow_m3s",
    "spill_m3s",
)

GENERATION_FIELDS = (
    "energy_mwh",
    "turbine_discharge_m3s",
)

NON_NEGATIVE_FIELDS = {
    "storage_m3",
    "inflow_m3s",
    "outflow_m3s",
    "spill_m3s",
    "energy_mwh",
    "turbine_discharge_m3s",
}


def _parse_decimal(value, field, required=False):
    value = (value or "").strip()

    if not value:
        if required:
            raise ValueError(f"{field} is required.")
        return None

    try:
        result = Decimal(value)
    except InvalidOperation:
        raise ValueError(f"{field} must be a valid number.") from None

    if not result.is_finite():
        raise ValueError(f"{field} must be a finite number.")

    if field in NON_NEGATIVE_FIELDS and result < 0:
        raise ValueError(f"{field} cannot be negative.")

    return result


def _parse_timestamp(value):
    timestamp = parse_datetime((value or "").strip())

    if timestamp is None:
        raise ValueError("timestamp must be a valid ISO 8601 datetime.")

    if timezone.is_naive(timestamp):
        timestamp = timezone.make_aware(timestamp)

    return timestamp


def _result(created=0, updated=0, rejected=0, errors=None):
    return {
        "created": created,
        "updated": updated,
        "rejected": rejected,
        "errors": errors or [],
    }


def import_observations(upload):
    """
    Import reservoir and generation observations from a CSV upload.

    Each row is processed independently. A failed row is rolled back
    without affecting successful rows or preventing later rows from
    being processed.

    Returns created, updated, rejected counts and row-level errors.
    """
    try:
        content = upload.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        return _result(
            rejected=0,
            errors=[{"row": 0, "error": "CSV must use UTF-8 encoding."}],
        )

    reader = csv.DictReader(io.StringIO(content))

    if not reader.fieldnames:
        return _result(
            errors=[{"row": 0, "error": "CSV is empty or has no header."}],
        )

    headers = {header.strip() for header in reader.fieldnames if header}

    missing = REQUIRED_COLUMNS - headers
    if missing:
        return _result(
            errors=[
                {
                    "row": 1,
                    "error": (
                        f"Missing required columns: {', '.join(sorted(missing))}."
                    ),
                }
            ],
        )

    created = 0
    updated = 0
    rejected = 0
    errors = []

    for row_number, raw_row in enumerate(reader, start=2):
        try:
            if None in raw_row:
                raise ValueError("Row contains more values than the CSV header.")

            row = {
                (key.strip() if key else ""): (value or "").strip()
                for key, value in raw_row.items()
                if key is not None
            }

            observation_type = row["observation_type"].lower()

            if observation_type not in {"reservoir", "generation"}:
                raise ValueError(
                    "observation_type must be 'reservoir' or 'generation'."
                )

            try:
                station_id = int(row["station_id"])
                if station_id <= 0:
                    raise ValueError
            except TypeError, ValueError:
                raise ValueError("station_id must be a positive integer.") from None

            station = Station.objects.get(pk=station_id)
            timestamp = _parse_timestamp(row["timestamp"])
            source = row["source"]

            if not source:
                raise ValueError("source is required.")

            if len(source) > 150:
                raise ValueError("source cannot exceed 150 characters.")

            if observation_type == "reservoir":
                try:
                    reservoir = station.reservoir
                except ObjectDoesNotExist:
                    raise ValueError(
                        f"Station {station_id} has no associated reservoir."
                    ) from None

                defaults = {
                    field: _parse_decimal(row.get(field), field)
                    for field in RESERVOIR_FIELDS
                }

                with transaction.atomic():
                    _, was_created = ReservoirObservation.objects.update_or_create(
                        reservoir=reservoir,
                        timestamp=timestamp,
                        source=source,
                        defaults=defaults,
                    )

            else:
                defaults = {
                    field: _parse_decimal(
                        row.get(field),
                        field,
                        required=(field == "energy_mwh"),
                    )
                    for field in GENERATION_FIELDS
                }

                with transaction.atomic():
                    _, was_created = GenerationObservation.objects.update_or_create(
                        station=station,
                        timestamp=timestamp,
                        source=source,
                        defaults=defaults,
                    )

            if was_created:
                created += 1
            else:
                updated += 1

        except Station.DoesNotExist:
            rejected += 1
            errors.append(
                {
                    "row": row_number,
                    "error": (f"Station {row.get('station_id', '')} does not exist."),
                }
            )

        except (ValueError, KeyError) as exc:
            rejected += 1
            errors.append(
                {
                    "row": row_number,
                    "error": str(exc),
                }
            )

        except IntegrityError, DataError:
            rejected += 1
            errors.append(
                {
                    "row": row_number,
                    "error": (
                        "Database constraint or numeric precision validation failed."
                    ),
                }
            )

    return _result(
        created=created,
        updated=updated,
        rejected=rejected,
        errors=errors,
    )
