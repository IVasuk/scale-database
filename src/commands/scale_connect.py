import argparse
import sys
from scale_dbms.models.references.sc_scales import ScScales
from scale_dbms.models.references.sc_connections import ScConnections
from scale_dbms.service.create_connection import create_connection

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


SUPPORTED_TYPES = {"server", "registrator"}


def format_scale_connection_choice(scale, connection=None) -> str:
    if connection is None:
        return f"{scale.name} ({scale.id}) [без з'єднання]"
    return (
        f"{scale.name} ({scale.id}) "
        f"[підключено: {connection.port}, baud={connection.baudrate}]"
    )


def scale_connect(
    local_database,
    scale_id,
    port,
    baudrate,
    sleep_timeout,
    command_timeout,
    settings=None,
):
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
        existing = (
            ScConnections.select()
            .where(ScConnections.scale == scale_id)
            .first()
        )
        if existing is not None:
            existing.port = str(port).strip()
            existing.baudrate = int(baudrate)
            existing.sleep_timeout = float(sleep_timeout)
            existing.command_timeout = float(command_timeout)
            existing.save()
            connection = existing
            action = "updated"
        else:
            connection = create_connection(
                scale_id,
                port,
                baudrate,
                sleep_timeout,
                command_timeout,
            )
            action = "created"
        return {
            "scale_id": str(scale.id),
            "name": scale.name,
            "port": connection.port,
            "action": action,
        }
    finally:
        database.close()


def main(argv=None) -> int:
    if not require_admin():
        return 1
    parser = argparse.ArgumentParser(prog="scale-connect")
    parser.add_argument("--database")
    parser.add_argument("--id")
    parser.add_argument("--name")
    parser.add_argument("--port")
    parser.add_argument("--baudrate", type=int)
    parser.add_argument("--sleep-timeout", type=float)
    parser.add_argument("--command-timeout", type=float)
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
            available = []
            for scale in ScScales.select().order_by(ScScales.name):
                connection = (
                    ScConnections.select()
                    .where(ScConnections.scale == scale.id)
                    .first()
                )
                available.append((scale, connection))
        finally:
            database.close()
        if not available:
            print("Вагових точок у базі даних не знайдено.")
            return 0
        print("\nВагові точки:")

        if args.id or args.name:
            target = next(
                (
                    scale_connection
                    for scale_connection in available
                    if (
                        args.id
                        and str(scale_connection[0].id) == args.id
                    )
                    or (
                        args.name
                        and scale_connection[0].name == args.name
                    )
                ),
                None,
            )
            if target is None:
                raise ValueError("Вагова точка для підключення не знайдена")
            target, existing_connection = target
        else:
            for index, (scale, connection) in enumerate(available, start=1):
                print(
                    f"{index:>3}  "
                    f"{format_scale_connection_choice(scale, connection)}"
                )
            choice = input("Оберіть вагову точку: ").strip()
            if not choice.isdigit() or not 1 <= int(choice) <= len(available):
                raise ValueError("Невірний вибір вагової точки")
            target, existing_connection = available[int(choice) - 1]
        defaults = (
            {
                "port": existing_connection.port,
                "baudrate": existing_connection.baudrate,
                "sleep_timeout": existing_connection.sleep_timeout,
                "command_timeout": existing_connection.command_timeout,
            }
            if existing_connection is not None
            else {
                "port": "/dev/ttyUSB0",
                "baudrate": 9600,
                "sleep_timeout": 0.45,
                "command_timeout": 1.0,
            }
        )
        if args.yes:
            port = args.port or defaults["port"]
            baudrate = args.baudrate or defaults["baudrate"]
        else:
            port = args.port or input(
                f"Порт [{defaults['port']}]: "
            ).strip() or defaults["port"]
            baudrate = args.baudrate or int(
                input(f"Швидкість порту [{defaults['baudrate']}]: ").strip()
                or str(defaults["baudrate"])
            )
        sleep_timeout = args.sleep_timeout
        if sleep_timeout is None:
            if args.yes:
                sleep_timeout = defaults["sleep_timeout"]
            else:
                sleep_timeout = float(
                    input(
                        f"Таймаут сну порту [{defaults['sleep_timeout']}]: "
                    ).strip()
                    or str(defaults["sleep_timeout"])
                )
        command_timeout = args.command_timeout
        if command_timeout is None:
            if args.yes:
                command_timeout = defaults["command_timeout"]
            else:
                command_timeout = float(
                    input(
                        f"Таймаут команди порту [{defaults['command_timeout']}]: "
                    ).strip()
                    or str(defaults["command_timeout"])
                )
        if not args.yes:
            action_text = "Оновити підключення" if existing_connection else "Підключити"
            confirmed = input(
                f"{action_text} '{target.name}'? [y/N]: "
            ).strip().casefold() in ("y", "yes", "т", "так")
            if not confirmed:
                print("Операцію скасовано.")
                return 0
        report = scale_connect(
            selected.name,
            str(target.id),
            port,
            baudrate,
            sleep_timeout,
            command_timeout,
            settings=settings,
        )
        action_text = "оновлено" if report["action"] == "updated" else "створено"
        print(f"Вагова точка '{report['name']}': підключення {action_text}.")
        return 0
    except (EOFError, KeyboardInterrupt):
        print("\nПідключення скасовано.")
        return 0
    except Exception as error:
        print(f"Помилка: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]) or 0)