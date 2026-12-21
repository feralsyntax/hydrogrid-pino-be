from rest_framework import serializers

from apps.observations.models import (
    GenerationObservation,
    ReservoirObservation,
)


class ReservoirObservationSerializer(serializers.ModelSerializer):
    station_id = serializers.IntegerField(
        source="reservoir.station_id",
        read_only=True,
    )

    class Meta:
        model = ReservoirObservation
        fields = [
            "id",
            "reservoir",
            "station_id",
            "timestamp",
            "water_level_m",
            "storage_m3",
            "inflow_m3s",
            "outflow_m3s",
            "spill_m3s",
            "source",
        ]


class GenerationObservationSerializer(serializers.ModelSerializer):
    class Meta:
        model = GenerationObservation
        fields = [
            "id",
            "station",
            "timestamp",
            "energy_mwh",
            "turbine_discharge_m3s",
            "source",
        ]


class ObservationImportSerializer(serializers.Serializer):
    file = serializers.FileField()

    def validate_file(self, value):
        if not value.name.lower().endswith(".csv"):
            raise serializers.ValidationError("Upload a CSV file.")
        return value


class ObservationImportErrorSerializer(serializers.Serializer):
    row = serializers.IntegerField()
    error = serializers.CharField()


class ObservationImportResultSerializer(serializers.Serializer):
    created = serializers.IntegerField()
    updated = serializers.IntegerField()
    rejected = serializers.IntegerField()
    errors = ObservationImportErrorSerializer(many=True)
