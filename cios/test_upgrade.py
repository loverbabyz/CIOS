from datetime import timedelta
from uuid import uuid4

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone


class UpgradeTests(TransactionTestCase):
    def test_completed_single_decision_task_survives_parallel_upgrade(self):
        old = [("cios", "0016_decision_execution_tasks")]
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes("cios")
        executor.migrate(old)
        now = timezone.now()
        try:
            apps = executor.loader.project_state(old).apps
            user = apps.get_model("auth", "User").objects.create(username="synthetic-decision-upgrade")
            group = apps.get_model("cios", "SharedWorkspace").objects.create(owner=user, name="synthetic")
            member = apps.get_model("cios", "Membership").objects.create(user=user, workspace=group, accepted_at=now)
            mission = apps.get_model("cios", "Mission").objects.create(creator=member, request_key=uuid4(),
                title="已验收的单任务", expires_at=now + timedelta(days=1))
            decision = apps.get_model("cios", "JointDecision").objects.create(mission=mission, round=1,
                proposal="核对登记", basis="a" * 64, accepted_at=now)
            task = apps.get_model("cios", "DecisionTask").objects.create(decision=decision, version="b" * 64,
                candidate=member, assignee=member, state="done", revision=5, result="4 条", started_at=now,
                submitted_at=now, accepted_at=now)
        finally:
            MigrationExecutor(connection).migrate(latest)
        from .models import DecisionTask
        migrated = DecisionTask.objects.get(pk=task.pk)
        self.assertEqual((migrated.position, migrated.decision_id, migrated.version, migrated.assignee_id,
                          migrated.state, migrated.revision, migrated.result, migrated.accepted_at),
                         (0, mission.pk, "b" * 64, member.pk, "done", 5, "4 条", now))
        self.assertFalse(migrated.decision.split_model)

    def test_existing_model_grants_do_not_enroll_in_background_processing(self):
        old = [("cios", "0012_private_agent_review")]
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes("cios")
        executor.migrate(old)
        try:
            apps = executor.loader.project_state(old).apps
            user = apps.get_model("auth", "User").objects.create(username="synthetic-runtime-upgrade")
            group = apps.get_model("cios", "SharedWorkspace").objects.create(owner=user, name="synthetic")
            member = apps.get_model("cios", "Membership").objects.create(user=user, workspace=group,
                                                                        accepted_at=timezone.now())
            mission = apps.get_model("cios", "Mission").objects.create(creator=member, request_key=uuid4(),
                title="合成旧目标", expires_at=timezone.now() + timedelta(days=1))
            seat = apps.get_model("cios", "MissionSeat").objects.create(member=member, mission=mission)
            space = apps.get_model("cios", "Space").objects.create(owner=user)
            note = apps.get_model("cios", "Resource").objects.create(space=space, text="合成输入")
            old_grant = uuid4()
            step = apps.get_model("cios", "AgentStep").objects.create(seat=seat, task="核对", criterion="一致",
                source=note, grant=old_grant, phase="approved", assessment={"requested": True})
        finally:
            MigrationExecutor(connection).migrate(latest)
        from .models import AgentStep
        migrated = AgentStep.objects.get(pk=step.pk)
        self.assertEqual((migrated.grant, migrated.source_id, migrated.phase), (old_grant, note.pk, "approved"))
        self.assertEqual((migrated.background, migrated.attempts, migrated.wake_at), (False, 0, None))

    def test_existing_availability_consents_do_not_create_an_agent_delegation(self):
        old = [("cios", "0008_family_availability")]
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes("cios")
        executor.migrate(old)
        try:
            apps = executor.loader.project_state(old).apps
            people = [apps.get_model("auth", "User").objects.create(username="synthetic-up-" + suffix)
                      for suffix in ("a", "b")]
            group = apps.get_model("cios", "SharedWorkspace").objects.create(owner=people[0], name="synthetic")
            members = [apps.get_model("cios", "Membership").objects.create(
                workspace=group, user=user, accepted_at=timezone.now()) for user in people]
            activity = apps.get_model("cios", "AvailabilityActivity").objects.create(
                creator=members[0], partner=members[1], request_key=uuid4(), day=timezone.now().date(),
                title="synthetic", revision=3, creator_slots=5, partner_slots=6,
                creator_consent=True, partner_consent=True)
        finally:
            MigrationExecutor(connection).migrate(latest)
        from .models import AvailabilityActivity, FirstSlotDelegation
        self.assertTrue(AvailabilityActivity.objects.filter(pk=activity.pk, revision=3, creator_slots=5,
                            partner_slots=6, creator_consent=True, partner_consent=True).exists())
        self.assertFalse(FirstSlotDelegation.objects.exists())

    def test_m7_tasks_are_not_enrolled_into_proactive_work_on_upgrade(self):
        old = [("cios", "0006_component_releases")]
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes("cios")
        executor.migrate(old)
        try:
            apps = executor.loader.project_state(old).apps
            user = apps.get_model("auth", "User").objects.create(username="synthetic-m8-upgrade")
            space = apps.get_model("cios", "Space").objects.create(owner=user)
            task = apps.get_model("cios", "PersonalTask").objects.create(space=space, title="synthetic old task")
            event = apps.get_model("cios", "AuditEvent").objects.create(
                action="task.create", space_ref=space.pk, item_ref=task.pk, status=201)
        finally:
            MigrationExecutor(connection).migrate(latest)
        from .models import AuditEvent, PersonalTask, ReminderNotice, TaskReminder
        self.assertTrue(PersonalTask.objects.filter(pk=task.pk, space_id=space.pk, done=False).exists())
        self.assertIsNone(AuditEvent.objects.get(pk=event.pk).reminder_ref)
        self.assertFalse(TaskReminder.objects.exists())
        self.assertFalse(ReminderNotice.objects.exists())

    def test_m6_upgrade_preserves_fixed_execution_and_adds_no_releases_or_permissions(self):
        old = [("cios", "0005_group_tasks")]
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes("cios")
        executor.migrate(old)
        try:
            apps = executor.loader.project_state(old).apps
            user = apps.get_model("auth", "User").objects.create(username="synthetic-upgrade")
            space = apps.get_model("cios", "Space").objects.create(owner=user)
            resources = apps.get_model("cios", "Resource").objects
            source = resources.create(space=space, text="synthetic")
            artifact = resources.create(space=space, text='{"value": 1}')
            component = apps.get_model("cios", "ComponentVersion").objects.create(
                name="synthetic-legacy", version="1.0.0", manifest={}, wasm=b"", digest="0" * 64)
            permit = apps.get_model("cios", "InvocationPermit").objects.create(component=component, user=user)
            original = apps.get_model("cios", "Execution").objects.create(
                space=space, request_key=uuid4(), permit=permit, source=source, artifact=artifact,
                deadline=timezone.now(), status="succeeded")
        finally:
            MigrationExecutor(connection).migrate(latest)
        from .models import ComponentRelease, Execution, InvocationPermit
        run = Execution.objects.get(pk=original.pk)
        self.assertEqual((run.release_id, run.permit_id, run.source_id, run.artifact_id, run.artifact.text),
                         (None, permit.pk, source.pk, artifact.pk, '{"value": 1}'))
        self.assertEqual(InvocationPermit.objects.count(), 1)
        self.assertFalse(ComponentRelease.objects.exists())

    def test_m5_upgrade_keeps_personal_tasks_private_in_existing_group(self):
        old = [("cios", "0004_personal_library")]
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes("cios")
        executor.migrate(old)
        try:
            apps = executor.loader.project_state(old).apps
            owner = apps.get_model("auth", "User").objects.create(username="synthetic-m5")
            space = apps.get_model("cios", "Space").objects.create(owner=owner)
            old_task = apps.get_model("cios", "PersonalTask").objects.create(space=space, title="synthetic private")
            group = apps.get_model("cios", "SharedWorkspace").objects.create(owner=owner, name="synthetic")
            member = apps.get_model("cios", "Membership").objects.create(workspace=group, user=owner,
                                                                        accepted_at=timezone.now())
        finally:
            MigrationExecutor(connection).migrate(latest)
        from .models import GroupTask, Membership, PersonalTask
        self.assertTrue(PersonalTask.objects.filter(pk=old_task.pk, space_id=space.pk, title="synthetic private").exists())
        self.assertTrue(Membership.objects.filter(pk=member.pk, workspace_id=group.pk, ended_at=None).exists())
        self.assertFalse(GroupTask.objects.exists())

    def test_m4_shared_source_preserved_without_implicit_library_entry(self):
        old = [("cios", "0003_components_and_execution")]
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes("cios")
        executor.migrate(old)
        try:
            apps = executor.loader.project_state(old).apps
            people = [apps.get_model("auth", "User").objects.create(username=n) for n in ("synthetic-a", "synthetic-b")]
            space = apps.get_model("cios", "Space").objects.create(owner=people[0])
            note = apps.get_model("cios", "Resource").objects.create(space=space, text="synthetic legacy source")
            group = apps.get_model("cios", "SharedWorkspace").objects.create(owner=people[0], name="synthetic group")
            now = timezone.now()
            a, b = [apps.get_model("cios", "Membership").objects.create(workspace=group, user=p, accepted_at=now)
                    for p in people]
            grant = apps.get_model("cios", "ReadGrant").objects.create(
                resource=note, issuer=a, recipient=b, expires_at=now + timedelta(days=1))
        finally:
            MigrationExecutor(connection).migrate(latest)
        from .models import LibraryEntry, PersonalTask, ReadGrant
        kept = ReadGrant.objects.select_related("resource").get(pk=grant.pk)
        self.assertEqual((kept.resource_id, kept.resource.text, kept.resource.deleted_at),
                         (note.pk, "synthetic legacy source", None))
        self.assertFalse(LibraryEntry.objects.exists())
        self.assertFalse(PersonalTask.objects.exists())

    def test_m1_rows_keep_ids_privacy_and_audit_history(self):
        old = [("cios", "0001_initial")]
        new = MigrationExecutor(connection).loader.graph.leaf_nodes("cios")
        executor = MigrationExecutor(connection)
        executor.migrate(old)
        try:
            apps = executor.loader.project_state(old).apps
            owner = apps.get_model("auth", "User").objects.create(username="synthetic-legacy")
            space = apps.get_model("cios", "Space").objects.create(owner=owner)
            note = apps.get_model("cios", "Resource").objects.create(space=space, text="fixture")
            event = apps.get_model("cios", "AuditEvent").objects.create(
                actor=owner, action="resource.create", resource_ref=note.pk, space_ref=space.pk, status=201)
        finally:
            MigrationExecutor(connection).migrate(new)
        from .models import AuditEvent, Membership, ReadGrant, Resource
        migrated = Resource.objects.get(pk=note.pk)
        self.assertEqual((migrated.text, migrated.space_id, migrated.space.owner_id),
                         ("fixture", space.pk, owner.pk))
        self.assertIsNone(AuditEvent.objects.get(pk=event.pk).grant_ref)
        self.assertFalse(ReadGrant.objects.exists())
        self.assertFalse(Membership.objects.exists())
