from django.contrib import admin

from .models import TaskRun


@admin.register(TaskRun)
class TaskRunAdmin(admin.ModelAdmin):
    list_display = [
        "id",
        "task_name",
        "status",
        "started_at",
        "finished_at",
    ]
    list_filter = ["status", "task_name"]
    search_fields = ["id", "task_name", "error"]
    readonly_fields = [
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
