"""List PostgreSQL databases and their SCALE schema types."""

import argparse
import sys

if __package__:
    from ._common import list_databases, print_database_table, require_admin
else:
    from _common import list_databases, print_database_table, require_admin


def database_list():
    """Return database records with owner, encoding, locale, timezone and type."""
    if not require_admin():
        raise PermissionError("Потрібні права адміністратора")
    return list_databases()


def main(argv=None) -> int:
    if not require_admin():
        return 1
    try:
        parser = argparse.ArgumentParser(
            prog="scale-database-list",
            description="Показати бази даних SCALE",
        )
        parser.parse_args(argv or [])
        databases = database_list()
    except Exception as error:
        print(f"Помилка отримання списку баз даних: {error}")
        return 1

    if not databases:
        print("Баз даних не знайдено.")
        return 0

    print_database_table(databases)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
