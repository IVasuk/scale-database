import contextlib
import io
import unittest

from src.commands._common import DatabaseRecord, print_database_table


class DatabaseTableTests(unittest.TestCase):
    def test_database_table_always_numbers_rows(self):
        databases = [
            DatabaseRecord(
                name=f"scale_db_{index}",
                owner="scale_admin",
                encoding="UTF8",
                collation="uk_UA.UTF-8",
                character_type="uk_UA.UTF-8",
                timezone="Europe/Kyiv",
                scaledb_type="registrator",
            )
            for index in (1, 2)
        ]
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            print_database_table(databases)

        lines = output.getvalue().splitlines()
        self.assertTrue(lines[0].startswith("  №  "))
        self.assertTrue(lines[2].startswith("  1  "))
        self.assertTrue(lines[3].startswith("  2  "))


if __name__ == "__main__":
    unittest.main()
