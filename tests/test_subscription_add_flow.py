import unittest
import io
import contextlib
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.commands import subscription_add
from src.commands._common import DatabaseSettings


class SubscriptionAddFlowTests(unittest.TestCase):
    def test_rejects_subscription_from_database_to_itself(self):
        with self.assertRaisesRegex(
            ValueError,
            "Не можна створювати підписку бази",
        ):
            subscription_add.validate_not_self_subscription(
                "registrator_db",
                "192.0.2.20",
                "192.0.2.20",
                "registrator_db",
            )

    def test_allows_subscription_to_another_database_on_local_node(self):
        subscription_add.validate_not_self_subscription(
            "registrator_db",
            "192.0.2.20",
            "192.0.2.20",
            "server_db",
        )

    def test_command_uses_saved_node_address_without_prompting_again(self):
        settings = DatabaseSettings(
            admin_user="scale",
            admin_password="secret",
            port=5544,
            default_encoding="UTF8",
            default_locale="uk_UA.UTF-8",
            default_timezone="Europe/Kyiv",
            replication_address="local.example",
        )
        selected = SimpleNamespace(name="registrator_db", scaledb_type="registrator")
        answers = iter(
            ("publisher.example", "6433", "server_db", "replicator", "yes")
        )
        output = io.StringIO()

        with (
            patch.object(subscription_add, "require_admin", return_value=True),
            patch.object(subscription_add, "_select_local_database", return_value=selected),
            patch.object(subscription_add, "load_settings", return_value=settings),
            patch.object(subscription_add.getpass, "getpass", return_value="secret"),
            patch(
                "builtins.input",
                side_effect=lambda _prompt: next(answers),
            ) as input_prompt,
            patch.object(
                subscription_add, "subscription_add", return_value=False
            ) as add,
            contextlib.redirect_stdout(output),
        ):
            result = subscription_add.main()

        self.assertEqual(result, 0)
        self.assertEqual(input_prompt.call_count, 5)
        self.assertEqual(
            input_prompt.call_args_list[0].args[0],
            "Адреса сервера-видавця: ",
        )
        args = add.call_args.args
        self.assertEqual(args[6], "publisher.example")
        self.assertFalse(args[7])
        self.assertEqual(args[8].replication_address, "local.example")
        self.assertIn(
            "Створення групи підписок для бази даних "
            "registrator_db (registrator)",
            output.getvalue(),
        )

    def test_setup_prepares_local_and_reverse_directions_when_direct_is_deferred(self):
        settings = SimpleNamespace(
            admin_user="scale_admin",
            admin_password="secret",
            port=5544,
            replication_address="192.0.2.20",
        )
        database_record = SimpleNamespace(
            name="registrator_db",
            scaledb_type="registrator",
        )
        connection = Mock()
        manager = Mock()
        manager.create_subscriptions.return_value = True
        manager.prepare_reverse_slots.return_value = ["scale_sc_status_hash"]
        manager.activate_remote_subscriptions.return_value = []
        events = []

        with (
            patch.object(subscription_add, "require_admin", return_value=True),
            patch.object(subscription_add, "load_settings", return_value=settings),
            patch.object(
                subscription_add,
                "list_databases",
                return_value=[database_record],
            ),
            patch.object(
                subscription_add,
                "connect_database",
                return_value=connection,
            ),
            patch.object(subscription_add, "validate_replication_role"),
            patch.object(
                subscription_add,
                "add_replication_peer_hba",
                side_effect=lambda *args: events.append(("hba", args))
                or "/tmp/peer.conf",
            ),
            patch.object(
                subscription_add,
                "SchemaManager",
                return_value=manager,
            ),
        ):
            result = subscription_add.subscription_add(
                "registrator_db",
                "server.example",
                5432,
                "server_db",
                "scale_admin",
                "secret",
                "server.example",
                settings=settings,
            )

        self.assertTrue(result)
        manager.create_subscriptions.assert_called_once_with(
            variant="all",
            host="server.example",
            port=5432,
            dbname="server_db",
            user="scale_admin",
            password="secret",
            deferred=False,
            subscriber_host="192.0.2.20",
            subscriber_port=5544,
        )
        manager.prepare_reverse_slots.assert_called_once_with(
            subscriber_host="server.example",
            subscriber_port=5432,
            subscriber_dbname="server_db",
            publisher_host="192.0.2.20",
            publisher_port=5544,
        )
        manager.activate_remote_subscriptions.assert_not_called()
        self.assertEqual(events[0][0], "hba")
        connection.close.assert_called_once_with()

if __name__ == "__main__":
    unittest.main()
