import uuid

from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.core.models import TaskRun


class TaskRunAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()

        self.task_run = TaskRun.objects.create(
            task_name="core.sample_task",
            status=TaskRun.Status.SUCCESS,
            parameters={"args": [], "kwargs": {}},
        )

    def test_retrieve_task_run(self):
        response = self.client.get(
            reverse(
                "task-run-detail",
                kwargs={"task_id": self.task_run.id},
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["id"],
            str(self.task_run.id),
        )
        self.assertEqual(
            response.data["status"],
            TaskRun.Status.SUCCESS,
        )

    def test_missing_task_run_returns_404(self):
        response = self.client.get(
            reverse(
                "task-run-detail",
                kwargs={"task_id": uuid.uuid4()},
            )
        )

        self.assertEqual(response.status_code, 404)
