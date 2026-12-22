# Register your models here.
from django.contrib import admin

from .models import RainfallDataset


@admin.register(RainfallDataset)
class RainfallDatasetAdmin(admin.ModelAdmin):
    list_display = (
        "source",
        "start_time",
        "end_time",
        "checksum",
        "created_at",
    )
    list_filter = ("source",)
    search_fields = ("file_path", "checksum")
    readonly_fields = ("created_at", "updated_at")
    date_hierarchy = "start_time"
