from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .serializers import HealthCheckSerializer


@extend_schema(
    responses=HealthCheckSerializer,
    tags=["Health"],
)
@api_view(["GET"])
@permission_classes([AllowAny])
def health_check(request):
    return Response(
        {
            "status": "ok",
            "service": "HydroGrid PINO API",
            "version": settings.SPECTACULAR_SETTINGS["VERSION"],
        }
    )
