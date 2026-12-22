import argparse
import sys
from scale_dbms.service.delete_scale import delete_all_scales, delete_scale
from scale_dbms.models.references.sc_scales import ScScales
from scale_dbms.models.references.sc_connections import ScConnections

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


def scale_delete(local_database, scale_id=None, name=None, all_scales=False, settings=None):
    """Delete one scale or all scales in an explicit SCALE database."""
    if not all_scales and scale_id is None and not name:
        raise ValueError("Потрібно вказати scale_id, name або all_scales")
    if all_scales and (scale_id is not None or name):
        raise ValueError("all_scales не можна комбінувати з scale_id або name")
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
        if all_scales:
            deleted = delete_all_scales()
            return {"deleted": deleted}
        return {
            "deleted": 1 if delete_scale(scale_id=scale_id, name=name) else 0
        }
    finally:
        database.close()


def main(argv=None) -> int:
    if not require_admin():
        return 1
    parser = argparse.ArgumentParser(prog="scale-delete")
    parser.add_argument("--database")
    parser.add_argument("--name")
    parser.add_argument("--id")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args(argv or [])
    try:
        if args.yes and not args.database:
            raise ValueError(
                "Пакетний режим потребує --database"
            )
        if args.yes and not args.all and not args.name and not args.id:
            raise ValueError(
                "Пакетний режим потребує --all, --name або --id"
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
            scales = list(ScScales.select().order_by(ScScales.name))
            scale_choices = []
            for scale in scales:
                connection = (
                    ScConnections.select()
                    .where(ScConnections.scale == scale.id)
                    .first()
                )
                scale_choices.append((scale, connection))
        finally:
            database.close()
        if not scales:
            print("Вагових точок у базі даних не знайдено.")
            return 0

        if args.all:
            target = None
            all_scales = True
        elif args.name or args.id:
            target = next(
                (
                    scale for scale in scales
                    if (args.name and scale.name == args.name)
                    or (args.id and str(scale.id) == args.id)
                ),
                None,
            )
            all_scales = False
            if target is None:
                raise ValueError("Вказана вагова точка не знайдена")
        else:
            print("Вагові точки:")
            for index, (scale, connection) in enumerate(scale_choices, start=1):
                print(
                    f"{index:>3}  "
                    f"{format_scale_connection_choice(scale, connection)}"
                )
            print("0. Скасувати")
            choice = input("Оберіть вагову точку: ").strip()
            if choice == "0":
                return 0
            if not choice.isdigit() or not 1 <= int(choice) <= len(scales):
                raise ValueError("Невірний вибір вагової точки")
            target = scales[int(choice) - 1]
            all_scales = False

        if not args.yes:
            label = "всі вагові точки" if all_scales else f"'{target.name}'"
            confirmed = input(
                f"Видалити {label}? [y/N]: "
            ).strip().casefold() in ("y", "yes", "т", "так")
            if not confirmed:
                print("Видалення скасовано.")
                return 0
        report = scale_delete(
            selected.name,
            scale_id=str(target.id) if target else None,
            all_scales=all_scales,
            settings=settings,
        )
        print(f"Видалено вагових точок: {report['deleted']}.")
        return 0
    except (EOFError, KeyboardInterrupt):
        print("\nВидалення скасовано.")
        return 0
    except Exception as error:
        print(f"Помилка: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]) or 0)