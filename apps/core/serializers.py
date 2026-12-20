from rest_framework import serializers

from .models import TaskRun


class TaskRunSerializer(serializers.ModelSerializer):
    class Meta:
        model = TaskRun
        fields = [
            "id",
            "task_name",
            "status",
            "started_at",
            "finished_at",
            "error",
            "parameters",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields
