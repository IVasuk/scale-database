import contextlib
import io
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.commands import subscription_list
from src.commands._common import DatabaseRecord


class SubscriptionListTests(unittest.TestCase):
    def test_lists_all_slots_for_selected_database(self):
        settings = SimpleNamespace(
            admin_user="scale",
            replication_address="192.0.2.20",
            port=5432,
        )
        database = SimpleNamespace(name="registrator_db", scaledb_type="registrator")
        connection = Mock()
        cursor = Mock()
        connection.execute_sql.return_value = cursor
        cursor.fetchall.return_value = [
            (
                "scale_slot_a",
                "registrator_db",
                "pgoutput",
                "logical",
                False,
                True,
                12345,
            ),
            (
                "scale_slot_b",
                "registrator_db",
                "pgoutput",
                "logical",
                False,
                False,
                None,
            ),
        ]

        with (
            patch.object(subscription_list, "require_admin", return_value=True),
            patch.object(
                subscription_list,
                "connect_database",
                return_value=connection,
            ) as connect,
            patch.object(
                subscription_list,
                "list_subscriptions",
                return_value=[],
            ),
        ):
            result = subscription_list.list_replication_slots(
                database,
                settings=settings,
            )

        connect.assert_called_once_with("registrator_db", settings=settings)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0].name, "scale_slot_a")
        self.assertTrue(result[0].active)
        self.assertEqual(result[0].active_pid, 12345)
        self.assertFalse(result[1].active)
        self.assertIsNone(result[1].active_pid)
        query = connection.execute_sql.call_args.args[0]
        self.assertIn("FROM pg_replication_slots", query)
        self.assertIn("database = current_database()", query)
        cursor.close.assert_called_once_with()
        connection.close.assert_called_once_with()

    def test_maps_reverse_slot_to_matching_local_subscriber(self):
        settings = SimpleNamespace(
            admin_user="scale",
            replication_address="192.0.2.20",
            port=5432,
        )
        database = SimpleNamespace(name="serv1", scaledb_type="server")
        connection = Mock()
        cursor = Mock()
        connection.execute_sql.return_value = cursor
        cursor.fetchall.return_value = [
            (
                "reverse_slot",
                "serv1",
                "pgoutput",
                "logical",
                False,
                True,
                12345,
            ),
        ]
        subscription = subscription_list.SubscriptionRecord(
            database_name="reg1",
            database_type="registrator",
            name="scale_sc_status_123",
            publications=("sc_status",),
            enabled=True,
            slot_name="scale_sc_status_123",
            publisher_endpoint="192.0.2.10:5432/reg1",
            publisher_host="192.0.2.10",
            publisher_port=5432,
            publisher_database="reg1",
        )

        with (
            patch.object(subscription_list, "require_admin", return_value=True),
            patch.object(
                subscription_list,
                "connect_database",
                return_value=connection,
            ),
            patch.object(
                subscription_list,
                "list_subscriptions",
                return_value=[subscription],
            ),
            patch.object(
                subscription_list,
                "deterministic_subscription_name",
                return_value="reverse_slot",
            ),
        ):
            result = subscription_list.list_replication_slots(
                database,
                settings=settings,
            )

        self.assertEqual(
            result[0].subscriber,
            "192.0.2.10:5432/reg1",
        )

    def test_sorts_slots_by_subscriber_then_name(self):
        slots = [
            subscription_list.ReplicationSlotRecord(
                name="slot_z",
                database_name="server_db",
                plugin="pgoutput",
                slot_type="logical",
                temporary=False,
                active=True,
                active_pid=10,
                subscriber="невідомо",
            ),
            subscription_list.ReplicationSlotRecord(
                name="slot_b",
                database_name="server_db",
                plugin="pgoutput",
                slot_type="logical",
                temporary=False,
                active=True,
                active_pid=11,
                subscriber="192.0.2.10:5432/reg1",
            ),
            subscription_list.ReplicationSlotRecord(
                name="slot_a",
                database_name="server_db",
                plugin="pgoutput",
                slot_type="logical",
                temporary=False,
                active=True,
                active_pid=12,
                subscriber="192.0.2.10:5432/reg1",
            ),
        ]

        sorted_slots = subscription_list.sort_replication_slots(
            slots,
        )

        self.assertEqual(
            [slot.name for slot in sorted_slots],
            ["slot_a", "slot_b", "slot_z"],
        )

    def test_lists_subscriptions_only_from_selected_database(self):
        settings = SimpleNamespace(admin_user="scale")
        database = SimpleNamespace(name="registrator_db", scaledb_type="registrator")
        connection = Mock()
        cursor = Mock()
        connection.execute_sql.return_value = cursor
        cursor.fetchall.return_value = [
            (
                "sub_a",
                ["sc_status"],
                True,
                "slot_a",
                "host=192.168.3.103 port=5432 dbname=registrator_a user=replicator password=secret",
            ),
            (
                "sub_b",
                ["sc_calculations_delete"],
                False,
                None,
                "host=192.168.3.104 port=5432 dbname=registrator_b user=replicator password=secret",
            ),
        ]

        with (
            patch.object(subscription_list, "require_admin", return_value=True),
            patch.object(
                subscription_list,
                "connect_database",
                return_value=connection,
            ) as connect,
        ):
            result = subscription_list.list_subscriptions(database, settings=settings)

        connect.assert_called_once_with("registrator_db", settings=settings)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0].database_name, "registrator_db")
        self.assertEqual(result[0].publications, ("sc_status",))
        self.assertTrue(result[0].enabled)
        self.assertEqual(
            result[0].publisher_endpoint,
            "192.168.3.103:5432/registrator_a",
        )
        self.assertEqual(result[1].slot_name, None)
        cursor.close.assert_called_once_with()
        connection.close.assert_called_once_with()
        query = connection.execute_sql.call_args.args[0]
        self.assertIn("subdbid", query)
        self.assertIn("current_database()", query)
        self.assertIn("subconninfo", query)

    def test_sorts_subscriptions_by_publisher_then_name(self):
        settings = SimpleNamespace(admin_user="scale")
        database = SimpleNamespace(name="registrator_db", scaledb_type="registrator")
        connection = Mock()
        cursor = Mock()
        connection.execute_sql.return_value = cursor
        cursor.fetchall.return_value = [
            (
                "sub_z",
                ["sc_status"],
                True,
                "slot_z",
                "host=192.168.3.104 port=5432 dbname=server_b",
            ),
            (
                "sub_a",
                ["sc_status"],
                True,
                "slot_a",
                "host=192.168.3.103 port=5432 dbname=server_a",
            ),
            (
                "sub_b",
                ["sc_status"],
                True,
                "slot_b",
                "host=192.168.3.103 port=5432 dbname=server_a",
            ),
        ]

        with (
            patch.object(subscription_list, "require_admin", return_value=True),
            patch.object(subscription_list, "connect_database", return_value=connection),
        ):
            result = subscription_list.list_subscriptions(database, settings=settings)

        self.assertEqual(
            [subscription.name for subscription in result],
            ["sub_a", "sub_b", "sub_z"],
        )

    def test_database_selector_uses_shared_numbered_database_table(self):
        databases = [
            DatabaseRecord(
                name="server_db",
                owner="scale",
                encoding="UTF8",
                collation="C.UTF-8",
                character_type="C.UTF-8",
                timezone="UTC",
                scaledb_type="server",
            ),
            DatabaseRecord(
                name="registrator_db",
                owner="scale",
                encoding="UTF8",
                collation="C.UTF-8",
                character_type="C.UTF-8",
                timezone="UTC",
                scaledb_type="registrator",
            ),
        ]
        output = io.StringIO()

        with (
            patch.object(subscription_list, "list_databases", return_value=databases),
            patch("builtins.input", return_value="2"),
            contextlib.redirect_stdout(output),
        ):
            selected = subscription_list._select_local_database()

        self.assertIs(selected, databases[1])
        rendered = output.getvalue()
        self.assertIn("Оберіть локальну базу даних", rendered)
        self.assertIn("  №  ", rendered)
        self.assertIn("  2  ", rendered)

    def test_prints_disabled_subscription_state(self):
        subscription = subscription_list.SubscriptionRecord(
            database_name="registrator_db",
            database_type="registrator",
            name="deferred_subscription",
            publications=("sc_calculations_delete",),
            enabled=False,
            slot_name=None,
            publisher_endpoint="192.168.3.103:5432/registrator_a",
            publisher_host="192.168.3.103",
            publisher_port=5432,
            publisher_database="registrator_a",
        )
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            subscription_list.print_subscriptions([subscription])

        rendered = output.getvalue()
        self.assertIn("Назва підписки", rendered)
        self.assertIn("Видавець (адреса:порт/БД)", rendered)
        self.assertIn("Стан", rendered)
        self.assertIn("Слот реплікації", rendered)
        self.assertNotIn("Публікації", rendered)
        self.assertTrue(rendered.splitlines()[0].startswith("  №  "))
        self.assertTrue(rendered.splitlines()[2].startswith("  1  "))
        self.assertIn("deferred_subscription", rendered)
        self.assertIn("192.168.3.103:5432/registrator_a", rendered)
        self.assertIn("вимкнена", rendered)
        self.assertIn("—", rendered)
        self.assertNotIn("secret", rendered)
        header = rendered.splitlines()[0]
        self.assertLess(
            header.index("Видавець"),
            header.index("Назва підписки"),
        )

    def test_prints_replication_slots_table(self):
        slot = subscription_list.ReplicationSlotRecord(
            name="scale_slot_a",
            database_name="registrator_db",
            plugin="pgoutput",
            slot_type="logical",
            temporary=False,
            active=False,
            active_pid=None,
            subscriber="registrator_db (192.0.2.20:5432)",
        )
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            subscription_list.print_replication_slots([slot])

        rendered = output.getvalue()
        self.assertIn("Назва слота", rendered)
        self.assertIn("Підписник (адреса:порт/БД)", rendered)
        self.assertIn("Активний PID", rendered)
        self.assertIn("scale_slot_a", rendered)
        self.assertIn("registrator_db", rendered)
        self.assertIn("неактивний", rendered)
        self.assertIn("—", rendered)

    def test_main_lists_only_selected_database_in_table(self):
        database = SimpleNamespace(name="registrator_db", scaledb_type="registrator")
        settings = SimpleNamespace(admin_user="scale")
        subscription = subscription_list.SubscriptionRecord(
            database_name="registrator_db",
            database_type="registrator",
            name="sub_a",
            publications=("sc_status",),
            enabled=True,
            slot_name="slot_a",
            publisher_endpoint="192.168.3.103:5432/registrator_a",
            publisher_host="192.168.3.103",
            publisher_port=5432,
            publisher_database="registrator_a",
        )
        output = io.StringIO()

        with (
            patch.object(subscription_list, "require_admin", return_value=True),
            patch.object(
                subscription_list,
                "_select_local_database",
                return_value=database,
            ),
            patch.object(subscription_list, "load_settings", return_value=settings),
            patch.object(
                subscription_list,
                "list_subscriptions",
                return_value=[subscription],
            ) as list_subscriptions,
            patch.object(
                subscription_list,
                "list_replication_slots",
                return_value=[],
            ) as list_replication_slots,
            contextlib.redirect_stdout(output),
        ):
            result = subscription_list.main()

        self.assertEqual(result, 0)
        list_subscriptions.assert_called_once_with(database, settings=settings)
        list_replication_slots.assert_called_once_with(database, settings=settings)
        rendered = output.getvalue()
        self.assertIn("База даних: registrator_db (registrator)", rendered)
        self.assertIn("Назва підписки", rendered)
        self.assertIn("sub_a", rendered)
        self.assertIn("Replication slots:", rendered)
        self.assertIn("Replication slots у цій базі даних не знайдено", rendered)


if __name__ == "__main__":
    unittest.main()
