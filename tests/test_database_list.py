import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.commands import _common


class DatabaseListTests(unittest.TestCase):
    def test_list_databases_returns_only_package_managed_schemas(self):
        admin_connection = Mock()
        admin_cursor = Mock()
        admin_cursor.fetchall.return_value = [
            (
                "scale_server",
                "scale_admin",
                "UTF8",
                "C.UTF-8",
                "C.UTF-8",
                True,
                "UTC",
            ),
            (
                "unrelated_app",
                "app_user",
                "UTF8",
                "C.UTF-8",
                "C.UTF-8",
                True,
                "UTC",
            ),
        ]
        admin_connection.execute_sql.return_value = admin_cursor

        managed_database = Mock()
        managed_cursor = Mock()
        managed_cursor.fetchone.return_value = (True,)
        managed_database.execute_sql.return_value = managed_cursor

        unrelated_database = Mock()
        unrelated_cursor = Mock()
        unrelated_cursor.fetchone.return_value = (False,)
        unrelated_database.execute_sql.return_value = unrelated_cursor

        schema_info = Mock()
        schema_info.get_scaledb_type.return_value = "server"
        settings = SimpleNamespace(admin_user="scale_admin")

        with (
            patch.object(_common, "load_settings", return_value=settings),
            patch.object(_common, "connect_admin", return_value=admin_connection),
            patch.object(
                _common,
                "connect_database",
                side_effect=[managed_database, unrelated_database],
            ),
            patch(
                "scale_dbms.schema.schema_info.SchemaInfo",
                return_value=schema_info,
            ),
        ):
            databases = _common.list_databases()

        self.assertEqual([database.name for database in databases], ["scale_server"])
        self.assertEqual(databases[0].scaledb_type, "server")
        managed_database.close.assert_called_once_with()
        unrelated_database.close.assert_called_once_with()
        admin_connection.close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
