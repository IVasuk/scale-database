import argparse
import sys
from dataclasses import dataclass

from scale_dbms.models.references.sc_scales import ScScales
from scale_dbms.models.references.sc_connections import ScConnections
from scale_dbms.models.references.sc_scale_indications import ScScaleIndications
from scale_dbms.models.references.sc_cameras import ScCameras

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


@dataclass(frozen=True)
class ScaleListRecord:
    id: str
    name: str
    model: str
    basic_indication: str
    indications: tuple
    connection: dict | None
    camera: dict | None


def scale_list(local_database, settings=None):
    """Return scales and related connection/camera metadata."""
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
        result = []
        for scale in ScScales.select().order_by(ScScales.name):
            indications = tuple(
                row.indication
                for row in (
                    ScScaleIndications.select()
                    .where(ScScaleIndications.scale == scale.id)
                    .order_by(ScScaleIndications.indication)
                )
            )
            connection = (
                ScConnections.select()
                .where(ScConnections.scale == scale.id)
                .first()
            )
            camera = (
                ScCameras.select()
                .where(ScCameras.scale == scale.id)
                .first()
            )
            result.append(
                ScaleListRecord(
                    id=str(scale.id),
                    name=scale.name,
                    model=scale.model,
                    basic_indication=scale.basic_indication,
                    indications=indications,
                    connection={
                        "port": connection.port,
                        "baudrate": connection.baudrate,
                        "sleep_timeout": connection.sleep_timeout,
                        "command_timeout": connection.command_timeout,
                    } if connection else None,
                    camera={
                        "ip": str(camera.ip),
                        "user": camera.user,
                        "model": camera.model,
                        "read_timeout": camera.read_timeout,
                    } if camera else None,
                )
            )
        return result
    finally:
        database.close()


def main(argv=None) -> int:
    if not require_admin():
        return 1
    parser = argparse.ArgumentParser(prog="scale-list")
    parser.add_argument("--database")
    args = parser.parse_args(argv or [])
    try:
        databases = [
            record for record in list_databases()
            if record.scaledb_type in SUPPORTED_TYPES
        ]
        if args.database:
            selected = next(
                (record for record in databases if record.name == args.database),
                None,
            )
            if selected is None:
                raise ValueError(
                    f"База даних {args.database!r} не знайдена"
                )
        else:
            if not databases:
                print("Баз даних SCALE для вагів не знайдено.")
                return 0
            print_database_table(databases)
            choice = input("Оберіть базу даних: ").strip()
            if choice == "0":
                return 0
            if not choice.isdigit() or not 1 <= int(choice) <= len(databases):
                raise ValueError("Невірний вибір бази даних")
            selected = databases[int(choice) - 1]
        database_name = selected.name
        print(
            f"\nБаза даних: {selected.name} ({selected.scaledb_type})"
        )
        scales = scale_list(database_name)
        if not scales:
            print("Вагових точок у базі даних не знайдено.")
            return 0
        for scale in scales:
            print(
                f"\nНазва: {scale.name}\n"
                f"ID: {scale.id}\n"
                f"Модель: {scale.model}\n"
                f"Базовий показник: {scale.basic_indication}\n"
                f"Показники: {', '.join(scale.indications)}"
            )
            if scale.connection:
                connection = scale.connection
                print(
                    "З'єднання: "
                    f"{connection['port']}, {connection['baudrate']} baud, "
                    f"sleep={connection['sleep_timeout']}, "
                    f"timeout={connection['command_timeout']}"
                )
            else:
                print("З'єднання: відсутнє")
            if scale.camera:
                camera = scale.camera
                print(
                    "Камера: "
                    f"{camera['ip']} ({camera['model']}), "
                    f"user={camera['user']}, "
                    f"read_timeout={camera['read_timeout']}"
                )
            else:
                print("Камера: відсутня")
        return 0
    except (EOFError, KeyboardInterrupt):
        print("\nПерегляд скасовано.")
        return 0
    except Exception as error:
        print(f"Помилка: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]) or 0)