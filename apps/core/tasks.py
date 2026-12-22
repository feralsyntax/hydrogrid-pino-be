from celery.exceptions import Retry
from django.utils import timezone

from celery import Task, shared_task

from .models import TaskRun


class TrackedTask(Task):
    abstract = True

    def before_start(self, task_id, args, kwargs):
        TaskRun.objects.update_or_create(
            id=task_id,
            defaults={
                "task_name": self.name,
                "status": TaskRun.Status.STARTED,
                "started_at": timezone.now(),
                "finished_at": None,
                "error": "",
                "parameters": {
                    "args": list(args),
                    "kwargs": kwargs,
                },
            },
        )

    def _mark_failure(self, task_id, exc):
        TaskRun.objects.filter(id=task_id).update(
            status=TaskRun.Status.FAILURE,
            error=str(exc),
            finished_at=timezone.now(),
            updated_at=timezone.now(),
        )

    def __call__(self, *args, **kwargs):
        try:
            return super().__call__(*args, **kwargs)
        except Retry:
            raise
        except Exception as exc:
            self._mark_failure(self.request.id, exc)
            raise

    def on_success(self, retval, task_id, args, kwargs):
        TaskRun.objects.filter(id=task_id).update(
            status=TaskRun.Status.SUCCESS,
            finished_at=timezone.now(),
            error="",
            updated_at=timezone.now(),
        )

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        self._mark_failure(task_id, exc)


@shared_task(
    base=TrackedTask,
    bind=True,
    name="core.sample_task",
)
def sample_task(
    self,
    message="HydroGrid PINO background task completed",
):
    return {
        "message": message,
        "task_id": self.request.id,
    }


@shared_task(
    base=TrackedTask,
    bind=True,
    name="core.failing_sample_task",
)
def failing_sample_task(
    self,
    message="Sample task failure",
):
    raise ValueError(message)
