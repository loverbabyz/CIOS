"""Consume only model steps individually authorized for unattended execution."""
import logging
from threading import Event, Thread

from django.db import close_old_connections, connections, transaction
from django.utils import timezone

from . import host_model
from .models import AgentStep
from cios_app.collaboration.planning import live_vector, retry_step, run_one, step_event


def advance_due():
    now = timezone.now()
    due = AgentStep.objects.filter(background=True, wake_at__lte=now)
    if not host_model.attached.is_set():
        # A standalone web server may share this database with the desktop.
        due = due.exclude(seat__mission__model_name__startswith="DSH · ")
    key = due.order_by("wake_at", "pk").values_list("pk", flat=True).first()
    if key is None:
        return False
    with transaction.atomic():
        step = due.select_related("seat__mission__creator").filter(pk=key).first()
        if not step:
            return True  # A competing worker claimed it.
        mission = step.seat.mission
        space_id = mission.creator.workspace_id
        vector = live_vector(mission)
        if step.phase == "running":
            # The previous process lost its lease. Changing the seat revision fences out late results.
            step_event(None, "plan.recover", 408, step, space_id)
            retry_step(step)
        if not vector:
            step.wake_at = None
            step.save(update_fields=["wake_at"])
            return True
        if step.phase != "approved" or step.wake_at > now:
            return True
        revision, member_id = step.seat.revision, step.seat.member_id
    run_one(None, space_id, mission.pk, member_id, vector, revision)
    return True


class AgentRunner:
    def __init__(self):
        self.stop_event = Event()
        self.thread = Thread(target=self.serve, name="cios-agent-runner", daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.stop_event.set()
        self.thread.join()

    def serve(self):
        try:
            while not self.stop_event.is_set():
                try:
                    close_old_connections()
                    if advance_due():
                        continue
                except Exception as exc:
                    # Keep private inputs and model output out of process logs.
                    logging.getLogger(__name__).error("Agent runner cycle failed (%s)", type(exc).__name__)
                self.stop_event.wait(1)
        finally:
            connections.close_all()
