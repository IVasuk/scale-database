import grp
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.commands import _common


class ReplicationPeerHbaTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary_directory.cleanup)
        root = Path(self.temporary_directory.name)
        self.config_path = root / "scale-database.conf"
        self.config_path.write_text("[postgresql]\n", encoding="utf-8")
        self.postgresql_root = root / "postgresql"
        self.postgresql_root.mkdir()

    def _configure_environment(self, reload_mock):
        patches = (
            patch.object(_common, "CONFIG_PATH", self.config_path),
            patch.object(_common, "POSTGRESQL_CONFIG_ROOT", self.postgresql_root),
            patch.object(_common, "_selected_cluster", return_value=("17", "main", 5432, "online")),
            patch.object(_common.os, "geteuid", return_value=0),
            patch.object(_common.os, "chown"),
            patch.object(_common.grp, "getgrnam", return_value=grp.struct_group(
                ("postgres", "x", 999, [])
            )),
            patch.object(_common.subprocess, "run", reload_mock),
        )
        for context in patches:
            context.start()
            self.addCleanup(context.stop)

    def test_creates_restricted_rule_and_is_idempotent(self):
        from unittest.mock import Mock

        reload_mock = Mock()
        self._configure_environment(reload_mock)

        first_path = _common.add_replication_peer_hba(
            "192.0.2.15", "scale_registrator", "scale_admin"
        )
        first_contents = first_path.read_text(encoding="utf-8")
        second_path = _common.add_replication_peer_hba(
            "192.0.2.15", "scale_registrator", "scale_admin"
        )

        self.assertEqual(first_path, second_path)
        self.assertEqual(first_path.parent.name, "pg_hba.d")
        self.assertEqual(stat.S_IMODE(first_path.stat().st_mode), 0o640)
        self.assertIn("host    scale_registrator", first_contents)
        self.assertIn("192.0.2.15/32", first_contents)
        self.assertNotIn("host    replication", first_contents)
        self.assertEqual(reload_mock.call_count, 2)

    def test_creates_local_interface_rule_for_only_the_admin_role(self):
        from unittest.mock import Mock

        self._configure_environment(Mock())

        path = _common.add_replication_peer_hba(
            "192.0.2.20",
            "all",
            "scale_admin",
        )

        self.assertIn(
            "host    all        scale_admin        192.0.2.20/32    scram-sha-256",
            path.read_text(encoding="utf-8"),
        )

    def test_refuses_to_overwrite_unexpected_rule_contents(self):
        from unittest.mock import Mock

        self._configure_environment(Mock())
        path = _common.add_replication_peer_hba(
            "192.0.2.15", "scale_registrator", "scale_admin"
        )
        path.write_text("unexpected\n", encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "неочікуваний вміст"):
            _common.add_replication_peer_hba(
                "192.0.2.15", "scale_registrator", "scale_admin"
            )

    def test_removes_only_unchanged_managed_peer_rule(self):
        from unittest.mock import Mock

        reload_mock = Mock()
        self._configure_environment(reload_mock)
        path = _common.add_replication_peer_hba(
            "192.0.2.15", "scale_registrator", "scale_admin"
        )

        removed = _common.remove_replication_peer_hba(
            "192.0.2.15", "scale_registrator", "scale_admin"
        )

        self.assertTrue(removed)
        self.assertFalse(path.exists())
        self.assertEqual(reload_mock.call_count, 2)

    def test_leaves_modified_managed_peer_rule_in_place(self):
        from unittest.mock import Mock

        self._configure_environment(Mock())
        path = _common.add_replication_peer_hba(
            "192.0.2.15", "scale_registrator", "scale_admin"
        )
        path.write_text("customized\n", encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "Файл правила змінений"):
            _common.remove_replication_peer_hba(
                "192.0.2.15", "scale_registrator", "scale_admin"
            )

        self.assertEqual(path.read_text(encoding="utf-8"), "customized\n")

    def test_uses_publisher_hostname_without_resolving_it(self):
        from unittest.mock import Mock, patch

        self._configure_environment(Mock())
        with patch("socket.getaddrinfo", side_effect=AssertionError("DNS lookup")):
            path = _common.add_replication_peer_hba(
                "publisher.example",
                "scale_registrator",
                "scale_admin",
            )

        self.assertIn(
            "host    scale_registrator        scale_admin        "
            "publisher.example    scram-sha-256",
            path.read_text(encoding="utf-8"),
        )

    def test_canonicalizes_peer_reachable_replication_addresses(self):
        self.assertEqual(
            _common.canonical_replication_address("2001:0db8::1"),
            "2001:db8::1",
        )
        self.assertEqual(
            _common.canonical_replication_address("Publisher.Example."),
            "publisher.example",
        )

    def test_rejects_loopback_replication_addresses(self):
        for address in ("127.0.0.1", "::1", "localhost.", "node.localhost"):
            with self.subTest(address=address), self.assertRaisesRegex(
                ValueError,
                "реплікації",
            ):
                _common.canonical_replication_address(address)

    def test_rejects_unspecified_addresses(self):
        for address in ("0.0.0.0", "::"):
            with self.subTest(address=address), self.assertRaisesRegex(
                ValueError,
                "невизначену адресу",
            ):
                _common.canonical_replication_address(address)

    def test_saves_replication_address_in_config(self):
        self.config_path.write_text("[postgresql]\nport = 5432\n", encoding="utf-8")
        with patch.object(_common, "CONFIG_PATH", self.config_path), patch.object(
            _common.os, "geteuid", return_value=0
        ):
            saved = _common.save_replication_address("Publisher.Example.")

        self.assertEqual(saved, "publisher.example")
        config = _common.configparser.ConfigParser(interpolation=None)
        config.read(self.config_path, encoding="utf-8")
        self.assertEqual(config.get("replication", "address"), "publisher.example")

    def test_does_not_save_loopback_replication_address(self):
        self.config_path.write_text("[postgresql]\nport = 5432\n", encoding="utf-8")
        with patch.object(_common, "CONFIG_PATH", self.config_path), patch.object(
            _common.os, "geteuid", return_value=0
        ):
            with self.assertRaisesRegex(ValueError, "loopback"):
                _common.save_replication_address("127.0.0.1")


class ReplicationRoleValidationTests(unittest.TestCase):
    class FakeCursor:
        def __init__(self, row):
            self.row = row

        def fetchone(self):
            return self.row

        def close(self):
            pass

    class FakeConnection:
        def __init__(self, row):
            self.row = row

        def execute_sql(self, statement, params):
            return ReplicationRoleValidationTests.FakeCursor(self.row)

    def test_requires_login_and_replication_privilege(self):
        _common.validate_replication_role(
            self.FakeConnection((True,)), "scale_replica"
        )

        with self.assertRaisesRegex(ValueError, "має існувати"):
            _common.validate_replication_role(
                self.FakeConnection((False,)), "scale_replica"
            )

        with self.assertRaisesRegex(ValueError, "має існувати"):
            _common.validate_replication_role(
                self.FakeConnection(None), "scale_replica"
            )


if __name__ == "__main__":
    unittest.main()
