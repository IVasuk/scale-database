import unittest
import io
import contextlib
from types import SimpleNamespace
from unittest.mock import patch
from scale_dbms.service.create_camera import validate_camera_config
from scale_dbms.service.create_connection import validate_connection_config

from src.commands import (
    database_add,
    scale_add,
    scale_delete,
    scale_connect,
    scale_disconnect,
)


class ScaleCommandCoreTests(unittest.TestCase):
    def test_connection_validation_rejects_invalid_values(self):
        with self.assertRaisesRegex(ValueError, "Порт"):
            validate_connection_config("", 9600, 0.45, 1.0)
        with self.assertRaisesRegex(ValueError, "Швидкість"):
            validate_connection_config("/dev/ttyUSB0", 0, 0.45, 1.0)
        with self.assertRaisesRegex(ValueError, "Таймаут"):
            validate_connection_config("/dev/ttyUSB0", 9600, -1, 1.0)

    def test_database_add_batch_requires_name_and_type(self):
        with patch.object(database_add, "require_admin", return_value=True):
            result = database_add.main(["--yes"])
        self.assertEqual(result, 1)

    def test_scale_add_batch_requires_core_parameters(self):
        with patch.object(scale_add, "require_admin", return_value=True):
            result = scale_add.main(["--yes"])
        self.assertEqual(result, 1)

    def test_scale_delete_batch_requires_target(self):
        with patch.object(scale_delete, "require_admin", return_value=True):
            result = scale_delete.main(["--yes"])
        self.assertEqual(result, 1)

    def test_scale_connect_batch_requires_database_and_target(self):
        with patch.object(scale_connect, "require_admin", return_value=True):
            result = scale_connect.main(["--yes"])
        self.assertEqual(result, 1)
        with patch.object(scale_connect, "require_admin", return_value=True):
            result = scale_connect.main(["--database", "reg1", "--yes"])
        self.assertEqual(result, 1)
    def test_camera_validation_rejects_empty_ip_and_credentials(self):
        with self.assertRaisesRegex(ValueError, "IP-адреса"):
            validate_camera_config(
                "",
                "admin",
                "secret",
                5.0,
                "HIKVISION",
                ("HIKVISION",),
            )
        with self.assertRaisesRegex(ValueError, "Користувач"):
            validate_camera_config(
                "192.0.2.10",
                "",
                "secret",
                5.0,
                "HIKVISION",
                ("HIKVISION",),
            )
        with self.assertRaisesRegex(ValueError, "Пароль"):
            validate_camera_config(
                "192.0.2.10",
                "admin",
                "",
                5.0,
                "HIKVISION",
                ("HIKVISION",),
            )

    def test_connect_selection_header_is_explicit(self):
        from src.commands import scale_connect
        scale = SimpleNamespace(
            name="Ваги 1",
            id="770f9997-a2fe-4171-93f9-98ee057d9fea",
        )
        self.assertEqual(
            scale_connect.format_scale_connection_choice(scale),
            "Ваги 1 (770f9997-a2fe-4171-93f9-98ee057d9fea) "
            "[без з'єднання]",
        )
        connection = SimpleNamespace(
            port="/dev/ttyUSB1",
            baudrate=19200,
        )
        self.assertEqual(
            scale_connect.format_scale_connection_choice(scale, connection),
            "Ваги 1 (770f9997-a2fe-4171-93f9-98ee057d9fea) "
            "[підключено: /dev/ttyUSB1, baud=19200]",
        )

    def test_delete_and_disconnect_use_shared_connection_marker(self):
        from src.commands import scale_delete, scale_disconnect
        scale = SimpleNamespace(
            name="Ваги 1",
            id="770f9997-a2fe-4171-93f9-98ee057d9fea",
        )
        connection = SimpleNamespace(
            port="/dev/ttyUSB1",
            baudrate=19200,
        )
        expected = (
            "Ваги 1 (770f9997-a2fe-4171-93f9-98ee057d9fea) "
            "[підключено: /dev/ttyUSB1, baud=19200]"
        )
        self.assertEqual(
            scale_delete.format_scale_connection_choice(scale, connection),
            expected,
        )
        self.assertEqual(
            scale_disconnect.format_scale_connection_choice(scale, connection),
            expected,
        )

    def test_scale_list_prints_selected_database_heading(self):
        record = SimpleNamespace(
            name="registrator_db",
            scaledb_type="registrator",
        )
        output = io.StringIO()
        from src.commands import scale_list
        with (
            patch.object(scale_list, "require_admin", return_value=True),
            patch.object(
                scale_list,
                "list_databases",
                return_value=[record],
            ),
            patch.object(
                scale_list,
                "scale_list",
                return_value=[],
            ),
            contextlib.redirect_stdout(output),
        ):
            result = scale_list.main(["--database", "registrator_db"])

        self.assertEqual(result, 0)
        self.assertIn(
            "База даних: registrator_db (registrator)",
            output.getvalue(),
        )

    def test_scale_add_rejects_missing_name(self):
        with self.assertRaisesRegex(ValueError, "Назва"):
            scale_add.scale_add(
                "registrator_db",
                "",
                "A9",
                ("net",),
                "net",
            )

    def test_scale_add_rejects_basic_indication_outside_selected_list(self):
        with self.assertRaisesRegex(ValueError, "Базовий показник"):
            scale_add.scale_add(
                "registrator_db",
                "scale_1",
                "A9",
                ("net", "tare"),
                "gross",
            )

    def test_scale_delete_requires_explicit_target(self):
        with self.assertRaisesRegex(ValueError, "scale_id, name"):
            scale_delete.scale_delete(
                "registrator_db",
            )

    def test_scale_connect_requires_connection_parameters(self):
        with self.assertRaisesRegex(ValueError, "Потрібно вказати"):
            scale_connect.scale_connect(
                "registrator_db",
                "",
                "/dev/ttyUSB0",
                9600,
                0.45,
                1.0,
            )

    def test_scale_disconnect_requires_scale_id(self):
        with self.assertRaisesRegex(ValueError, "Потрібно вказати"):
            scale_disconnect.scale_disconnect(
                "registrator_db",
                "",
            )


if __name__ == "__main__":
    unittest.main()
