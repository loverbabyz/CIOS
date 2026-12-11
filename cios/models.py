import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class Space(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    model_preference = models.JSONField(null=True)


class Resource(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    space = models.ForeignKey(Space, on_delete=models.PROTECT)
    text = models.CharField(max_length=2000)
    deleted_at = models.DateTimeField(null=True)


class PersonalTask(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    space = models.ForeignKey(Space, on_delete=models.PROTECT)
    title = models.CharField(max_length=200)
    done = models.BooleanField(default=False)


class TaskReminder(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    space = models.ForeignKey(Space, on_delete=models.PROTECT)
    task = models.ForeignKey(PersonalTask, on_delete=models.CASCADE)
    request_key = models.UUIDField()
    first_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    interval_minutes = models.PositiveIntegerField()
    max_runs = models.PositiveSmallIntegerField()
    used = models.PositiveSmallIntegerField(default=0)
    next_due = models.DateTimeField()
    state = models.CharField(max_length=12, default="draft")
    revision = models.PositiveIntegerField(default=1)

    class Meta:
        indexes = [models.Index(fields=["state", "next_due"], name="reminder_due")]
        constraints = [
            models.UniqueConstraint(fields=["space", "request_key"], name="one_reminder_request"),
            models.CheckConstraint(condition=models.Q(
                max_runs__range=(1, 100), used__lte=models.F("max_runs"), interval_minutes__range=(1, 43200),
                expires_at__gt=models.F("first_at"), next_due__gte=models.F("first_at"),
                state__in=["draft", "active", "paused", "revoked", "exhausted"]), name="valid_reminder_limits"),
        ]


class ReminderNotice(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reminder = models.ForeignKey(TaskReminder, on_delete=models.CASCADE)
    scheduled_for = models.DateTimeField()
    issued_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["reminder", "scheduled_for"], name="one_notice_per_slot")]


class AuditEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    occurred_at = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    action = models.CharField(max_length=32)
    method = models.CharField(max_length=8, default="CLI")
    space_ref = models.UUIDField(null=True)
    resource_ref = models.UUIDField(null=True)
    member_ref = models.UUIDField(null=True)
    grant_ref = models.UUIDField(null=True)
    component_ref = models.UUIDField(null=True)
    run_ref = models.UUIDField(null=True)
    item_ref = models.UUIDField(null=True)
    reminder_ref = models.UUIDField(null=True)
    status = models.PositiveSmallIntegerField()
    activity_revision = models.PositiveBigIntegerField(null=True)
    report_version = models.CharField(max_length=64, null=True)


class SharedWorkspace(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    name = models.CharField(max_length=100)


class Membership(models.Model):
    class Role(models.TextChoices):
        MEMBER = "member", "空间成员"
        AGENT_MANAGER = "agent-manager", "Agent 管理员"

    workspace_role = models.CharField(max_length=16, choices=Role.choices, default=Role.MEMBER, db_default=Role.MEMBER)

    @property
    def effective_role(self):
        return "owner" if self.workspace.owner_id == self.user_id else self.workspace_role

    @property
    def permissions(self):
        role = self.effective_role
        rights = {"members.read", "missions.create", "agents.read"}
        if role in {"owner", self.Role.AGENT_MANAGER}:
            rights.add("agents.manage")
        if role == "owner":
            rights.update({"members.invite", "roles.assign"})
        return rights

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(SharedWorkspace, on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    accepted_at = models.DateTimeField(null=True)
    ended_at = models.DateTimeField(null=True)
    release_role = models.CharField(max_length=8, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["workspace", "user"], condition=models.Q(ended_at__isnull=True),
            name="one_open_membership",
        )]


class GroupTask(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(SharedWorkspace, on_delete=models.PROTECT)
    request_key = models.UUIDField()
    title = models.CharField(max_length=200)
    assignee = models.ForeignKey(Membership, null=True, on_delete=models.PROTECT)
    state = models.CharField(max_length=12, default="open")
    revision = models.PositiveBigIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace", "request_key"], name="one_group_task_request"),
            models.CheckConstraint(condition=(
                models.Q(state="open", assignee__isnull=True) |
                models.Q(state__in=["offered", "accepted", "done", "archived"], assignee__isnull=False)
            ), name="group_task_assignment_state"),
        ]


class ReadGrant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    issuer = models.ForeignKey(Membership, on_delete=models.PROTECT, related_name="issued")
    recipient = models.ForeignKey(Membership, on_delete=models.PROTECT, related_name="received")
    resource = models.ForeignKey(Resource, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["recipient", "resource"], condition=models.Q(revoked_at__isnull=True),
            name="one_open_read_grant",
        )]


class LibraryEntry(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    space = models.ForeignKey(Space, on_delete=models.PROTECT)
    kind = models.CharField(max_length=12)
    resource = models.ForeignKey(Resource, null=True, on_delete=models.CASCADE)
    grant = models.ForeignKey(ReadGrant, null=True, on_delete=models.CASCADE)
    expires_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=(
                models.Q(resource__isnull=False, grant__isnull=True) |
                models.Q(resource__isnull=True, grant__isnull=False)
            ), name="entry_one_source"),
            models.CheckConstraint(condition=(
                models.Q(kind="knowledge", expires_at__isnull=True) |
                models.Q(kind="memory", expires_at__isnull=False)
            ), name="entry_retention_by_kind"),
            models.UniqueConstraint(fields=["space", "kind", "resource"], name="unique_private_entry"),
            models.UniqueConstraint(fields=["space", "kind", "grant"], name="unique_shared_entry"),
        ]


class ComponentVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=64)
    version = models.CharField(max_length=32)
    manifest = models.JSONField()
    wasm = models.BinaryField()
    digest = models.CharField(max_length=64)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["name", "version"], name="one_component_version")]


class ComponentRelease(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=64)
    revision = models.PositiveIntegerField()
    component = models.ForeignKey(ComponentVersion, on_delete=models.PROTECT)
    restored_from = models.ForeignKey("self", null=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["name", "revision"], name="one_release_revision")]


class InvocationPermit(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    component = models.ForeignKey(ComponentVersion, on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    revoked_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["component", "user"], condition=models.Q(revoked_at__isnull=True),
            name="one_live_invocation_permit",
        )]


class Execution(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request_key = models.UUIDField()
    space = models.ForeignKey(Space, on_delete=models.PROTECT)
    permit = models.ForeignKey(InvocationPermit, on_delete=models.PROTECT)
    release = models.ForeignKey(ComponentRelease, null=True, on_delete=models.PROTECT)
    source = models.ForeignKey(Resource, on_delete=models.PROTECT, related_name="runs")
    artifact = models.OneToOneField(Resource, null=True, on_delete=models.PROTECT, related_name="origin")
    status = models.CharField(max_length=16, default="running")
    error = models.CharField(max_length=32, default="")
    started_at = models.DateTimeField(auto_now_add=True)
    deadline = models.DateTimeField()
    finished_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["space", "request_key"], name="one_run_per_request")]


class AvailabilityActivity(models.Model):
    """Two fixed membership identities; each controls only their own contribution."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    creator = models.ForeignKey(Membership, on_delete=models.PROTECT, related_name="+")
    partner = models.ForeignKey(Membership, on_delete=models.PROTECT, related_name="+")
    request_key = models.UUIDField()
    title = models.CharField(max_length=100)
    day = models.DateField()
    revision = models.PositiveBigIntegerField(default=1)
    creator_slots = models.PositiveBigIntegerField(null=True)
    partner_slots = models.PositiveBigIntegerField(null=True)
    creator_consent = models.BooleanField(default=False)
    partner_consent = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["creator", "request_key"], name="one_availability_request"),
            models.CheckConstraint(condition=~models.Q(creator=models.F("partner")),
                                   name="availability_distinct_members"),
            models.CheckConstraint(condition=models.Q(creator_slots__lte=2**48 - 1, partner_slots__lte=2**48 - 1),
                                   name="availability_slot_limits"),
            models.CheckConstraint(condition=(models.Q(creator_consent=False, partner_consent=False)
                                              | models.Q(creator_slots__isnull=False, partner_slots__isnull=False)),
                                   name="availability_consent_needs_inputs"),
        ]


class FirstSlotDelegation(models.Model):
    """One request between the activity's two personal agents for this input revision."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    activity = models.OneToOneField(AvailabilityActivity, on_delete=models.CASCADE)
    revision = models.PositiveBigIntegerField()
    from_creator = models.BooleanField()
    state = models.CharField(max_length=8, default="offered")
    answer_slot = models.PositiveSmallIntegerField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(state__in=["offered", "answered", "revoked"]),
                                   name="first_slot_known_state"),
            models.CheckConstraint(condition=(models.Q(answer_slot__isnull=True)
                                              | models.Q(state="answered", answer_slot__lt=48)),
                                   name="first_slot_answer_only"),
        ]


class WorkspaceAgent(models.Model):
    workspace = models.ForeignKey(SharedWorkspace, on_delete=models.CASCADE)
    slug = models.CharField(max_length=64)
    version = models.CharField(max_length=32)
    manifest = models.JSONField()
    enabled = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace", "slug", "version"], name="agent_package_version"),
            models.UniqueConstraint(fields=["workspace", "slug"], condition=models.Q(enabled=True),
                                    name="agent_one_enabled_version"),
        ]


class Mission(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    creator = models.ForeignKey(Membership, on_delete=models.PROTECT)
    request_key = models.UUIDField()
    title = models.CharField(max_length=160)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    closed = models.BooleanField(default=False)
    plan_digest = models.CharField(max_length=64, blank=True)
    model_digest = models.CharField(max_length=64, blank=True)
    model_name = models.CharField(max_length=430, blank=True)
    diagnostic_component = models.ForeignKey(ComponentVersion, null=True, on_delete=models.PROTECT)
    scheduler_version = models.CharField(max_length=32, blank=True)
    agent_plugin = models.ForeignKey(WorkspaceAgent, null=True, on_delete=models.PROTECT)
    accepted_version = models.CharField(max_length=64, blank=True)
    accepted_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["creator", "request_key"], name="unique_mission_request")]


class ScheduledBranch(models.Model):
    parent = models.ForeignKey(Mission, related_name="branches", on_delete=models.CASCADE)
    child = models.OneToOneField(Mission, related_name="scheduled_branch", on_delete=models.PROTECT)
    slug = models.CharField(max_length=64)
    version = models.CharField(max_length=32)
    name = models.CharField(max_length=64)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["parent", "slug"], name="one_branch_per_agent")]


class DiagnosticRetest(models.Model):
    mission = models.OneToOneField(Mission, primary_key=True, related_name="retest", on_delete=models.CASCADE)
    baseline = models.ForeignKey(Mission, related_name="retests", on_delete=models.PROTECT)
    baseline_version = models.CharField(max_length=64)


class MissionSeat(models.Model):
    mission = models.ForeignKey(Mission, on_delete=models.CASCADE, related_name="seats")
    member = models.ForeignKey(Membership, on_delete=models.PROTECT)
    revision = models.PositiveIntegerField(default=1)
    state = models.CharField(max_length=8, default="pending")
    summary = models.CharField(max_length=320, blank=True)
    run = models.ForeignKey(Execution, null=True, on_delete=models.PROTECT)
    proof = models.JSONField(null=True)

    @classmethod
    def withdraw_where(cls, *conditions, **filters):
        seats = list(cls.objects.filter(*conditions, **filters).values_list("pk", flat=True))
        JointDecision.clear_for(cls.objects.filter(pk__in=seats).values("mission_id"))
        ReleaseSheet.objects.filter(seat_id__in=seats).update(source=None, entries={}, example=False)
        AgentStep.objects.filter(seat_id__in=seats).update(
            source=None, grant=None, provider_consent="", phase="pending", output="", assessment=None,
            background=False, attempts=0, wake_at=None, change_request="", member_summary="")
        return cls.objects.filter(pk__in=seats).update(
            state="pending", summary="", run=None, proof=None, revision=models.F("revision") + 1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["mission", "member"], name="unique_mission_seat"),
            models.CheckConstraint(condition=(models.Q(state="pending", summary="", run=None, proof=None) |
                (models.Q(state__in=["ready", "blocked"]) & ~models.Q(summary="") &
                 (models.Q(run=None, proof=None) | models.Q(run__isnull=False, proof__isnull=False)))),
                name="valid_mission_contribution"),
        ]

class ReleaseSheet(models.Model):
    """Only normalized IDs, outcomes and line numbers are shareable after consent."""
    seat = models.ForeignKey(MissionSeat, on_delete=models.CASCADE, related_name="release_sheets")
    kind = models.CharField(max_length=8)
    source = models.ForeignKey(Resource, null=True, on_delete=models.PROTECT)
    entries = models.JSONField(default=dict)
    example = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["seat", "kind"], name="one_sheet_per_role")]


class DiagnosticAgentFlow(models.Model):
    mission = models.OneToOneField(Mission, primary_key=True, on_delete=models.CASCADE, related_name="agent_flow")
    verification = models.CharField(max_length=64, blank=True)
    failed_revision = models.PositiveBigIntegerField(null=True)


class JointDecision(models.Model):
    mission = models.OneToOneField(Mission, primary_key=True, on_delete=models.CASCADE, related_name="joint_decision")
    round = models.PositiveIntegerField(default=0)
    basis = models.CharField(max_length=64, blank=True)
    proposal = models.CharField(max_length=320, blank=True)
    ballots = models.JSONField(default=dict)
    accepted_at = models.DateTimeField(null=True)
    split_model = models.CharField(max_length=450, blank=True)
    summary = models.CharField(max_length=800, blank=True)
    summary_version = models.CharField(max_length=64, blank=True)
    summarized_at = models.DateTimeField(null=True)

    @classmethod
    def clear_for(cls, missions):
        DecisionTask.objects.filter(decision_id__in=missions).delete()
        cls.objects.filter(mission_id__in=missions).exclude(basis="").update(
            basis="", proposal="", ballots={}, accepted_at=None, split_model="", summary="", summary_version="", summarized_at=None)


class DecisionTask(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    decision = models.ForeignKey(JointDecision, on_delete=models.CASCADE, related_name="action_tasks")
    position = models.PositiveSmallIntegerField(default=0)
    title = models.CharField(max_length=240, blank=True)
    criterion = models.CharField(max_length=240, blank=True)
    version = models.CharField(max_length=64)
    candidate = models.ForeignKey(Membership, null=True, on_delete=models.PROTECT, related_name="+")
    assignee = models.ForeignKey(Membership, null=True, on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=12, default="open")
    revision = models.PositiveBigIntegerField(default=1)
    started_at = models.DateTimeField(null=True)
    result = models.CharField(max_length=800, blank=True)
    run = models.ForeignKey(Execution, null=True, on_delete=models.PROTECT)
    proof = models.JSONField(null=True)
    submitted_at = models.DateTimeField(null=True)
    accepted_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=(
            models.Q(state="open", assignee=None, started_at=None, submitted_at=None, accepted_at=None, result="") |
            models.Q(state="claimed", assignee__isnull=False, started_at=None, submitted_at=None, accepted_at=None, result="") |
            models.Q(state="running", assignee__isnull=False, started_at__isnull=False, submitted_at=None, accepted_at=None, result="") |
            (models.Q(state__in=("submitted", "done"), assignee__isnull=False, started_at__isnull=False,
                      submitted_at__isnull=False) & ~models.Q(result="") &
             (models.Q(state="submitted", accepted_at=None) | models.Q(state="done", accepted_at__isnull=False)))
        ), name="decision_task_lifecycle"),
            models.UniqueConstraint(fields=["decision", "position"], name="decision_task_position"),
            models.UniqueConstraint(fields=["decision", "assignee"], name="decision_task_claimant")]


class AgentStep(models.Model):
    seat = models.OneToOneField(MissionSeat, on_delete=models.CASCADE, related_name="agent_step")
    task = models.CharField(max_length=240)
    criterion = models.CharField(max_length=240)
    source = models.ForeignKey(Resource, null=True, on_delete=models.PROTECT)
    grant = models.UUIDField(null=True)
    provider_consent = models.CharField(max_length=64, blank=True)
    phase = models.CharField(max_length=12, default="pending")
    output = models.CharField(max_length=320, blank=True)
    member_summary = models.CharField(max_length=320, blank=True)
    change_request = models.CharField(max_length=320, blank=True)
    assessment = models.JSONField(null=True)
    background = models.BooleanField(default=False)
    attempts = models.PositiveSmallIntegerField(default=0)
    wake_at = models.DateTimeField(null=True, db_index=True)


class FileScenario(models.Model):
    space = models.ForeignKey(Space, on_delete=models.CASCADE)
    key = models.UUIDField()
    revision = models.PositiveIntegerField()
    definition = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["space", "key"], name="unique_private_file_scenario")]


class FileScenarioDraft(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    space = models.ForeignKey(Space, on_delete=models.CASCADE)
    definition = models.JSONField()
