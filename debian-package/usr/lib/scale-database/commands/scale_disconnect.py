import argparse
import sys
from scale_dbms.models.references.sc_scales import ScScales
from scale_dbms.models.references.sc_connections import ScConnections
from scale_dbms.service.delete_connection import delete_connection

if __package__:
    from ._common import (
        connect_database,
        list_databases,
        load_settings,
        print_database_table,
        require_admin,
    )
else:
    from _common import (
        connect_database,
        list_databases,
        load_settings,
        print_database_table,
        require_admin,
    )

if __package__:
    from .scale_connect import format_scale_connection_choice
else:
    from scale_connect import format_scale_connection_choice


SUPPORTED_TYPES = {"server", "registrator"}


def scale_disconnect(local_database, scale_id, settings=None):
    if not str(scale_id).strip():
        raise ValueError("Потрібно вказати вагову точку")
    if not require_admin():
        raise PermissionError("Потрібні права адміністратора")
    settings = settings or load_settings()
    records = {record.name: record for record in list_databases()}
    record = records.get(local_database)
    if record is None or record.scaledb_type not in SUPPORTED_TYPES:
        raise ValueError(
            f"База {local_database!r} не знайдена або не має типу SCALE"
        )
    database = connect_database(local_database, settings=settings)
    try:
        scale = ScScales.select().where(ScScales.id == scale_id).first()
        if scale is None:
            raise ValueError("Вагова точка не знайдена")
        deleted = delete_connection(scale_id)
        return {"deleted": deleted, "name": scale.name}
    finally:
        database.close()


def main(argv=None) -> int:
    if not require_admin():
        return 1
    parser = argparse.ArgumentParser(prog="scale-disconnect")
    parser.add_argument("--database")
    parser.add_argument("--id")
    parser.add_argument("--name")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args(argv or [])
    try:
        if args.yes:
            if not args.database:
                raise ValueError(
                    "Пакетний режим потребує --database"
                )
            if not args.id and not args.name:
                raise ValueError(
                    "Пакетний режим потребує --id або --name"
                )
        databases = [
            record for record in list_databases()
            if record.scaledb_type in SUPPORTED_TYPES
        ]
        if not databases:
            print("Баз даних SCALE для вагів не знайдено.")
            return 0
        if args.database:
            selected = next(
                (item for item in databases if item.name == args.database),
                None,
            )
            if selected is None:
                raise ValueError(f"База даних {args.database!r} не знайдена")
        else:
            print_database_table(databases)
            choice = input("Оберіть базу даних: ").strip()
            if choice == "0":
                return 0
            if not choice.isdigit() or not 1 <= int(choice) <= len(databases):
                raise ValueError("Невірний вибір бази даних")
            selected = databases[int(choice) - 1]
        print(
            f"\nБаза даних: {selected.name} ({selected.scaledb_type})"
        )

        settings = load_settings()
        database = connect_database(selected.name, settings=settings)
        try:
            connected = []
            for scale in ScScales.select().order_by(ScScales.name):
                connection = (
                    ScConnections.select()
                    .where(ScConnections.scale == scale.id)
                    .first()
                )
                if connection:
                    connected.append((scale, connection))
        finally:
            database.close()
        if not connected:
            print("Жодна вагова точка не має з'єднання.")
            return 0

        if args.id or args.name:
            target = next(
                (
                    pair for pair in connected
                    if (args.id and str(pair[0].id) == args.id)
                    or (args.name and pair[0].name == args.name)
                ),
                None,
            )
            if target is None:
                raise ValueError("Вагова точка зі з'єднанням не знайдена")
        else:
            for index, (scale, connection) in enumerate(connected, start=1):
                print(
                    f"{index:>3}  "
                    f"{format_scale_connection_choice(scale, connection)}"
                )
            choice = input("Оберіть вагову точку: ").strip()
            if not choice.isdigit() or not 1 <= int(choice) <= len(connected):
                raise ValueError("Невірний вибір вагової точки")
            target = connected[int(choice) - 1]

        scale, connection = target
        if not args.yes:
            confirmed = input(
                f"Відключити '{scale.name}'? [y/N]: "
            ).strip().casefold() in ("y", "yes", "т", "так")
            if not confirmed:
                print("Відключення скасовано.")
                return 0
        report = scale_disconnect(
            selected.name,
            str(scale.id),
            settings=settings,
        )
        print(f"Вагова точка '{report['name']}' відключена.")
        return 0
    except (EOFError, KeyboardInterrupt):
        print("\nВідключення скасовано.")
        return 0
    except Exception as error:
        print(f"Помилка: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]) or 0)