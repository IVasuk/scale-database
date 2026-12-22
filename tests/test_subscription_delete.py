import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.commands import subscription_delete
from src.commands._common import DatabaseRecord


class SubscriptionDeleteTests(unittest.TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(
            replication_address="local.example",
            port=5432,
            admin_user="scale_admin",
        )
        self.database = DatabaseRecord(
            name="server_db",
            owner="scale_admin",
            encoding="UTF8",
            collation="C.UTF-8",
            character_type="C.UTF-8",
            timezone="UTC",
            scaledb_type="server",
        )
        self.connection = Mock()
        self.manager = Mock()
        self.manager.delete_subscriptions.return_value = {
            "deleted": ["scale_sub"],
            "errors": [],
            "remote_slots_deferred": ["scale_sub"],
        }
        self.manager.delete_reverse_slots.return_value = {
            "removed": ["scale_reverse"],
            "errors": [],
        }

    def _patches(self):
        return (
            patch.object(subscription_delete, "require_admin", return_value=True),
            patch.object(
                subscription_delete,
                "list_databases",
                return_value=[self.database],
            ),
            patch.object(
                subscription_delete,
                "connect_database",
                return_value=self.connection,
            ),
            patch.object(
                subscription_delete,
                "SchemaManager",
                return_value=self.manager,
            ),
            patch.object(
                subscription_delete,
                "_has_subscriptions_to_host",
                return_value=False,
            ),
            patch.object(
                subscription_delete,
                "remove_replication_peer_hba",
                return_value=True,
            ),
        )

    def test_deletes_direct_group_reverse_slots_and_owned_hba(self):
        contexts = self._patches()
        mocks = [context.start() for context in contexts]
        try:
            report = subscription_delete.delete_subscription_group(
                "server_db",
                "PUBLISHER.EXAMPLE.",
                5544,
                "registrator_db",
                settings=self.settings,
            )
        finally:
            for context in reversed(contexts):
                context.stop()

        self.assertEqual(report["deleted"], ["scale_sub"])
        self.assertEqual(report["remote_slots_deferred"], ["scale_sub"])
        self.assertEqual(report["reverse_slots_removed"], ["scale_reverse"])
        self.assertTrue(report["hba_removed"])
        self.assertFalse(report["hba_retained"])
        self.manager.delete_subscriptions.assert_called_once_with(
            variant="all",
            host="publisher.example",
            port=5544,
            dbname="registrator_db",
            subscriber_host="local.example",
            subscriber_port=5432,
        )
        self.manager.delete_reverse_slots.assert_called_once_with(
            subscriber_host="publisher.example",
            subscriber_port=5544,
            subscriber_dbname="registrator_db",
            publisher_host="local.example",
            publisher_port=5432,
        )
        mocks[-1].assert_called_once_with(
            "publisher.example",
            "server_db",
            "scale_admin",
        )
        self.connection.close.assert_called_once_with()

    def test_does_not_remove_hba_or_reverse_slots_after_local_delete_error(self):
        self.manager.delete_subscriptions.return_value = {
            "deleted": [],
            "errors": [("scale_sub", "permission denied")],
            "remote_slots_deferred": [],
        }
        contexts = self._patches()
        mocks = [context.start() for context in contexts]
        try:
            with self.assertRaisesRegex(RuntimeError, "permission denied"):
                subscription_delete.delete_subscription_group(
                    "server_db",
                    "publisher.example",
                    5544,
                    "registrator_db",
                    settings=self.settings,
                )
        finally:
            for context in reversed(contexts):
                context.stop()

        self.manager.delete_reverse_slots.assert_not_called()
        mocks[-1].assert_not_called()
        self.connection.close.assert_called_once_with()

    def test_deletes_every_group_for_explicit_database(self):
        subscription = SimpleNamespace(
            publisher_host="publisher.example",
            publisher_port=5432,
            publisher_database="registrator_db",
        )
        settings = SimpleNamespace(replication_address="local.example")
        with (
            patch.object(subscription_delete, "require_admin", return_value=True),
            patch.object(
                subscription_delete,
                "list_databases",
                return_value=[self.database],
            ),
            patch.object(
                subscription_delete,
                "load_settings",
                return_value=settings,
            ),
            patch.object(
                subscription_delete,
                "list_subscriptions",
                return_value=[subscription],
            ),
            patch.object(
                subscription_delete,
                "delete_subscription_group",
                return_value={"deleted": ["scale_sub"]},
            ) as delete_group,
        ):
            report = subscription_delete.delete_subscriptions_for_database(
                "server_db",
                settings=settings,
            )

        self.assertEqual(report["database"], "server_db")
        self.assertEqual(report["groups_deleted"], 1)
        delete_group.assert_called_once_with(
            "server_db",
            "publisher.example",
            5432,
            "registrator_db",
            settings=settings,
        )


if __name__ == "__main__":
    unittest.main()
