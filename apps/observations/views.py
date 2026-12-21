from datetime import datetime, time, timedelta

from django.utils import timezone
from django.utils.dateparse import parse_date
from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from apps.observations.models import (
    GenerationObservation,
    ReservoirObservation,
)
from apps.observations.serializers import (
    GenerationObservationSerializer,
    ObservationImportResultSerializer,
    ObservationImportSerializer,
    ReservoirObservationSerializer,
)
from apps.observations.services.csv_import import import_observations


def _parse_filter_datetime(value, parameter):
    parsed = parse_date(value)

    if parsed is not None:
        result = datetime.combine(parsed, time.min)
        return timezone.make_aware(result) if timezone.is_naive(result) else result

    from django.utils.dateparse import parse_datetime

    result = parse_datetime(value)

    if result is None:
        raise ValidationError({parameter: "Use an ISO 8601 date or datetime."})

    if timezone.is_naive(result):
        result = timezone.make_aware(result)

    return result


class ObservationListMixin:
    def filter_queryset(self, queryset):
        params = self.request.query_params

        start = params.get("start")
        end = params.get("end")
        station_id = params.get("station_id")

        if start:
            queryset = queryset.filter(
                timestamp__gte=_parse_filter_datetime(start, "start")
            )

        if end:
            end_datetime = _parse_filter_datetime(end, "end")

            # Date-only end values include the entire specified day.
            if parse_date(end):
                end_datetime += timedelta(days=1)
                queryset = queryset.filter(timestamp__lt=end_datetime)
            else:
                queryset = queryset.filter(timestamp__lte=end_datetime)

        if station_id:
            try:
                station_id = int(station_id)
                if station_id <= 0:
                    raise ValueError
            except ValueError:
                raise ValidationError(  # noqa: B904
                    {"station_id": "Must be a positive integer."}
                )

            if self.observation_type == "reservoir":
                queryset = queryset.filter(reservoir__station_id=station_id)
            else:
                queryset = queryset.filter(station_id=station_id)

        return queryset


class ReservoirObservationListView(
    ObservationListMixin,
    generics.ListAPIView,
):
    serializer_class = ReservoirObservationSerializer
    observation_type = "reservoir"

    def get_queryset(self):
        return ReservoirObservation.objects.select_related(
            "reservoir",
            "reservoir__station",
        ).all()


class GenerationObservationListView(
    ObservationListMixin,
    generics.ListAPIView,
):
    serializer_class = GenerationObservationSerializer
    observation_type = "generation"

    def get_queryset(self):
        return GenerationObservation.objects.select_related("station").all()


class ObservationImportView(generics.GenericAPIView):
    serializer_class = ObservationImportSerializer
    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(
        request=ObservationImportSerializer,
        responses={200: ObservationImportResultSerializer},
        description=(
            "Import reservoir and generation observations from a CSV file. "
            "Invalid rows are rejected individually."
        ),
    )
    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = import_observations(serializer.validated_data["file"])

        return Response(result, status=status.HTTP_200_OK)
