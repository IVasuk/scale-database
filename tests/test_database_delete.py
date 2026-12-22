import unittest
import io
import contextlib
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.commands import database_delete


class DatabaseDeleteTests(unittest.TestCase):
    def setUp(self):
        self.record = SimpleNamespace(
            name="server_db",
            scaledb_type="server",
        )
        self.target_connection = Mock()
        self.admin_connection = Mock()

    def _patches(self):
        return (
            patch.object(database_delete, "require_admin", return_value=True),
            patch.object(
                database_delete,
                "list_databases",
                return_value=[self.record],
            ),
            patch.object(
                database_delete,
                "connect_database",
                return_value=self.target_connection,
            ),
            patch.object(
                database_delete,
                "connect_admin",
                return_value=self.admin_connection,
            ),
            patch.object(
                database_delete,
                "quote_identifier",
                return_value='"server_db"',
            ),
            patch.object(
                database_delete,
                "terminate_database_sessions",
                return_value=[],
            ),
        )

    def test_refuses_to_drop_database_with_subscriptions(self):
        subscription_cursor = Mock()
        subscription_cursor.fetchall.return_value = [("scale_sub",)]
        slot_cursor = Mock()
        slot_cursor.fetchall.return_value = []
        self.target_connection.execute_sql.side_effect = [
            subscription_cursor,
            slot_cursor,
        ]
        contexts = self._patches()
        for context in contexts:
            context.start()
        try:
            with self.assertRaisesRegex(
                database_delete.SubscriptionsExistError,
                "scale-subscription-delete",
            ):
                database_delete.database_delete("server_db")
        finally:
            for context in reversed(contexts):
                context.stop()

        subscription_cursor.close.assert_called_once_with()
        slot_cursor.close.assert_called_once_with()
        self.admin_connection.execute_sql.assert_not_called()

    def test_database_delete_launches_subscription_cleanup_for_selected_database(self):
        error = database_delete.SubscriptionsExistError(
            "server_db",
            ["scale_sub"],
            [],
        )
        output = io.StringIO()
        with (
            patch.object(database_delete, "require_admin", return_value=True),
            patch.object(
                database_delete,
                "list_databases",
                return_value=[self.record],
            ),
            patch.object(
                database_delete,
                "print_database_table",
            ),
            patch(
                "builtins.input",
                side_effect=["1", "server_db", "y"],
            ),
            patch.object(
                database_delete,
                "database_delete",
                side_effect=[
                    error,
                    {"deleted_database": "server_db"},
                ],
            ),
            patch(
                "src.commands.subscription_delete.delete_subscriptions_for_database",
            ) as delete_for_database,
            contextlib.redirect_stdout(output),
        ):
            result = database_delete.main()

        self.assertEqual(result, 0)
        delete_for_database.assert_called_once_with(self.record)
        self.assertIn("підписки видалено", output.getvalue().casefold())
        self.assertIn("базу даних 'server_db' видалено", output.getvalue().casefold())

    def test_terminates_remaining_database_sessions_before_drop(self):
        session_cursor = Mock()
        session_cursor.fetchall.return_value = [(4242,)]
        terminate_cursor = Mock()
        remaining_cursor = Mock()
        remaining_cursor.fetchone.return_value = (0,)
        connection = Mock()
        connection.execute_sql.side_effect = [
            session_cursor,
            terminate_cursor,
            remaining_cursor,
        ]

        pids = database_delete.terminate_database_sessions(
            connection,
            "server_db",
        )

        self.assertEqual(pids, [4242])
        terminate_cursor.close.assert_called_once_with()
        remaining_cursor.close.assert_called_once_with()
        connection.execute_sql.assert_any_call(
            "SELECT pg_terminate_backend(%s)",
            (4242,),
        )

    def test_drops_database_after_subscriptions_are_removed(self):
        cursor = Mock()
        cursor.fetchall.return_value = []
        self.target_connection.execute_sql.return_value = cursor
        contexts = self._patches()
        for context in contexts:
            context.start()
        try:
            result = database_delete.database_delete(
                "server_db",
            )
        finally:
            for context in reversed(contexts):
                context.stop()

        self.assertEqual(result["deleted_database"], "server_db")
        self.admin_connection.execute_sql.assert_called_once_with(
            'DROP DATABASE "server_db"'
        )
        self.admin_connection.close.assert_called_once_with()

    def test_refuses_database_with_orphaned_managed_slot(self):
        subscription_cursor = Mock()
        subscription_cursor.fetchall.return_value = []
        slot_cursor = Mock()
        slot_cursor.fetchall.return_value = [("scale_reverse_slot",)]
        self.target_connection.execute_sql.side_effect = [
            subscription_cursor,
            slot_cursor,
        ]
        contexts = self._patches()
        for context in contexts:
            context.start()
        try:
            with self.assertRaisesRegex(
                database_delete.SubscriptionsExistError,
                "реплікаційні слоти",
            ):
                database_delete.database_delete("server_db")
        finally:
            for context in reversed(contexts):
                context.stop()

        subscription_cursor.close.assert_called_once_with()
        slot_cursor.close.assert_called_once_with()
        self.admin_connection.execute_sql.assert_not_called()


if __name__ == "__main__":
    unittest.main()
