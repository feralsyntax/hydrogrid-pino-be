from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .models import TaskRun
from .serializers import TaskRunSerializer


@extend_schema(
    responses=TaskRunSerializer,
    description="Retrieve the execution status and details of a background task.",
)
@api_view(["GET"])
@permission_classes([AllowAny])
def task_run_detail(request, task_id):
    task_run = get_object_or_404(TaskRun, pk=task_id)

    return Response(TaskRunSerializer(task_run).data)
