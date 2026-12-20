import uuid

from django.test import TestCase, override_settings

from apps.core.models import TaskRun
from apps.core.tasks import failing_sample_task, sample_task


@override_settings(
    CELERY_TASK_ALWAYS_EAGER=True,
    CELERY_TASK_EAGER_PROPAGATES=True,
)
class TrackedTaskTests(TestCase):
    def test_successful_task_updates_task_run(self):
        result = sample_task.delay(message="Hello HydroGrid")

        task_run = TaskRun.objects.get(pk=result.id)

        self.assertEqual(task_run.status, TaskRun.Status.SUCCESS)
        self.assertEqual(task_run.task_name, "core.sample_task")
        self.assertIsNotNone(task_run.started_at)
        self.assertIsNotNone(task_run.finished_at)
        self.assertEqual(task_run.error, "")
        self.assertEqual(
            task_run.parameters["kwargs"]["message"],
            "Hello HydroGrid",
        )

    def test_failed_task_stores_error(self):
        task_id = str(uuid.uuid4())

        with self.assertRaisesMessage(ValueError, "Expected failure"):
            failing_sample_task.apply_async(
                kwargs={"message": "Expected failure"},
                task_id=task_id,
            )

        task_run = TaskRun.objects.get(pk=task_id)

        self.assertEqual(task_run.status, TaskRun.Status.FAILURE)
        self.assertEqual(task_run.error, "Expected failure")
        self.assertIsNotNone(task_run.started_at)
        self.assertIsNotNone(task_run.finished_at)
