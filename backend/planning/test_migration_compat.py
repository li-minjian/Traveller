import uuid
from unittest import skipUnless

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from planning.models import Message, PlanningSession


@skipUnless(connection.vendor == "postgresql", "Shared DEV uses PostgreSQL")
class RollingMigrationTests(TransactionTestCase):
    def setUp(self):
        super().setUp()
        executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate, executor.loader.graph.leaf_nodes())
        self.base = ("planning", "0004_planningsession_browser_owner")
        self.before_repair = ("planning", "0013_day_ends")
        self.repaired = ("planning", "0014_rolling_session_defaults")
        self.old_apps = executor.loader.project_state([self.base]).apps
        self.old_session = self.old_apps.get_model("planning", "PlanningSession")
        self.old_message = self.old_apps.get_model("planning", "Message")
        self.owner = uuid.uuid4()

    @staticmethod
    def migrate(targets):
        MigrationExecutor(connection).migrate(targets)

    def write_with_old_models(self, title):
        session = self.old_session.objects.create(title=title, browser_owner=self.owner)
        self.old_message.objects.create(session=session, role="user", content="Original message")
        self.old_session.objects.filter(pk=session.pk, browser_owner=self.owner).update(title=title + " edited")
        self.assertEqual(self.old_session.objects.get(pk=session.pk).title, title + " edited")
        return session.pk

    def test_old_writes_work_between_each_pending_migration_and_after_rollback(self):
        executor = MigrationExecutor(connection)
        chain = [
            node for node in executor.loader.graph.forwards_plan(self.repaired)
            if node[0] == "planning" and node[1] > self.base[1]
        ]
        self.migrate([self.base])
        original = self.write_with_old_models("Pre-upgrade trip")
        for stage in chain:
            with self.subTest(stage=stage[1]):
                self.migrate([stage])
                self.write_with_old_models(stage[1])

        preserved = PlanningSession.objects.get(pk=original, browser_owner=self.owner)
        self.assertEqual(preserved.title, "Pre-upgrade trip edited")
        self.assertEqual(preserved.access_mode, "transit")
        self.assertEqual(preserved.day_ends, {})
        self.assertEqual(preserved.messages.get().content, "Original message")

        newer = PlanningSession.objects.create(title="New application", browser_owner=self.owner)
        Message.objects.create(session=newer, role="assistant", content="New response")
        # A revision rollback changes the app, while the database stays upgraded.
        self.assertEqual(self.old_message.objects.get(session_id=newer.pk).content, "New response")
        self.assertFalse(self.old_session.objects.filter(pk=newer.pk, browser_owner=uuid.uuid4()).exists())
        self.write_with_old_models("Old revision after rollback")

    def test_repairs_databases_that_already_recorded_the_original_migrations(self):
        self.migrate([self.before_repair])
        row = PlanningSession.objects.create(title="Already migrated", browser_owner=self.owner, access_mode="taxi")
        # Reproduce the original SQL schema before 0014 using the recorded
        # 0013 migration state, which may have no database defaults on disk.
        columns = (
            "access_mode", "egress_mode", "return_access_mode", "return_egress_mode",
            "way_options", "day_ways", "talk_day", "asked_topic", "topic_notes", "day_ends",
        )
        with connection.cursor() as cursor:
            for column in columns:
                cursor.execute(f"ALTER TABLE planning_planningsession ALTER COLUMN {column} DROP DEFAULT")

        self.migrate([self.repaired])
        self.assertEqual(PlanningSession.objects.get(pk=row.pk).access_mode, "taxi")
        created = PlanningSession.objects.get(pk=self.write_with_old_models("After repair"))
        self.assertEqual(created.access_mode, "transit")
        self.assertEqual(created.way_options, {})
