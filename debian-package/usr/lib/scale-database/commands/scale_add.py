import argparse
import sys
import getpass
import ipaddress

from scale_dbms.schema.schema_info import SchemaInfo
from scale_dbms.service.create_connected_scale import create_connected_scale
from scale_dbms.service.create_scale import create_scale
from scale_dbms.service.create_camera import create_camera
from scale_dbms.service.update_scale import update_scale
from scale_dbms.models.references.sc_scales import ScScales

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


def _prompt_required(label: str, secret=False) -> str:
    while True:
        if secret:
            value = getpass.getpass(f"{label}: ").strip()
        else:
            value = input(f"{label}: ").strip()
        if value:
            return value
        print("Значення не може бути порожнім.")


def _prompt_ip(label: str) -> str:
    while True:
        value = input(f"{label}: ").strip()
        try:
            ipaddress.ip_address(value)
            return value
        except ValueError:
            print("Вкажіть коректну IP-адресу IPv4 або IPv6.")


def scale_add(
    local_database,
    name,
    model,
    indications,
    basic_indication,
    connection=None,
    camera=None,
    settings=None,
):
    """Create or update a scale in an explicitly selected SCALE database."""
    name = str(name).strip()
    indications = tuple(dict.fromkeys(indications or ()))
    if not name:
        raise ValueError("Назва вагової точки не може бути порожньою")
    if len(name) > 160:
        raise ValueError("Назва вагової точки не може перевищувати 160 символів")
    if not indications:
        raise ValueError("Потрібно вказати хоча б один показник")
    if basic_indication not in indications:
        raise ValueError("Базовий показник має входити до списку показників")
    if connection is not None:
        try:
            baudrate = int(connection["baudrate"])
            sleep_timeout = float(connection["sleep_timeout"])
            command_timeout = float(connection["command_timeout"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("Некоректні параметри з'єднання COM-порту") from error
        if not str(connection.get("port", "")).strip():
            raise ValueError("Порт з'єднання не може бути порожнім")
        if baudrate < 1:
            raise ValueError("Швидкість порту має бути додатним числом")
        if sleep_timeout < 0 or command_timeout < 0:
            raise ValueError("Таймаути порту не можуть бути від'ємними")
    if camera is not None:
        try:
            ipaddress.ip_address(str(camera["ip"]).strip())
        except (KeyError, ValueError) as error:
            raise ValueError("Некоректна IP-адреса камери") from error
        if not str(camera.get("user", "")).strip():
            raise ValueError("Користувач камери не може бути порожнім")
        if not str(camera.get("password", "")):
            raise ValueError("Пароль камери не може бути порожнім")
        try:
            camera_timeout = float(camera["read_timeout"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("Таймаут камери має бути числом") from error
        if camera_timeout < 0:
            raise ValueError("Таймаут камери не може бути від'ємним")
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
        schema_info = SchemaInfo(database)
        if model not in schema_info.get_sc_models():
            raise ValueError(f"Невідома модель вагопроцесора: {model}")
        available_indications = schema_info.get_sc_indications()
        unknown = [
            indication
            for indication in indications
            if indication not in available_indications
        ]
        if unknown:
            raise ValueError(f"Невідомий показник: {unknown[0]}")
        if camera is not None:
            if camera["model"] not in schema_info.get_sc_camera_models():
                raise ValueError(f"Невідома модель камери: {camera['model']}")

        scale_cfg = {
            "name": name,
            "model": model,
            "basic_indication": basic_indication,
            "indications": indications,
        }
        with database.atomic():
            existing = (
                ScScales.select()
                .where(ScScales.name == name)
                .first()
            )
            if existing is not None:
                scale = update_scale(
                    database,
                    existing.id,
                    scale_cfg,
                    connection,
                    camera,
                )
                action = "updated"
            elif connection is None:
                scale = create_scale(
                    database,
                    name,
                    model,
                    basic_indication,
                    indications,
                )
                if camera is not None:
                    create_camera(
                        database,
                        scale.id,
                        camera["model"],
                        camera["ip"],
                        camera["user"],
                        camera["password"],
                        camera["read_timeout"],
                    )
                action = "created"
            else:
                scale = create_connected_scale(
                    database,
                    scale_cfg,
                    connection,
                )
                if camera is not None:
                    create_camera(
                        database,
                        scale.id,
                        camera["model"],
                        camera["ip"],
                        camera["user"],
                        camera["password"],
                        camera["read_timeout"],
                    )
                action = "created"
        return {
            "action": action,
            "id": str(scale.id),
            "name": scale.name,
        }
    finally:
        database.close()


def main(argv=None) -> int:
    if not require_admin():
        return 1
    parser = argparse.ArgumentParser(prog="scale-add")
    parser.add_argument("--database")
    parser.add_argument("--name")
    parser.add_argument("--model")
    parser.add_argument("--indications", nargs="+")
    parser.add_argument("--basic-indication")
    parser.add_argument("--port")
    parser.add_argument("--baudrate", type=int)
    parser.add_argument("--sleep-timeout", type=float)
    parser.add_argument("--command-timeout", type=float)
    parser.add_argument("--camera", action="store_true")
    parser.add_argument("--camera-ip")
    parser.add_argument("--camera-user")
    parser.add_argument("--camera-password")
    parser.add_argument("--camera-password-file")
    parser.add_argument("--camera-password-stdin", action="store_true")
    parser.add_argument("--camera-model")
    parser.add_argument("--camera-timeout", type=float)
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args(argv or [])
    try:
        camera_password_sources = sum(
            value is not None
            for value in (
                args.camera_password,
                args.camera_password_file,
                args.camera_password_stdin,
            )
        )
        if camera_password_sources > 1:
            raise ValueError(
                "Передайте пароль камери лише одним способом: "
                "--camera-password, --camera-password-file "
                "або --camera-password-stdin"
            )
        if args.camera_password_file:
            try:
                with open(
                    args.camera_password_file,
                    encoding="utf-8",
                ) as password_file:
                    args.camera_password = password_file.read().strip()
            except OSError as error:
                raise ValueError(
                    f"Не вдалося прочитати файл пароля камери: "
                    f"{args.camera_password_file}"
                ) from error
        elif args.camera_password_stdin:
            args.camera_password = sys.stdin.readline().strip()
        if args.yes:
            missing = [
                option
                for option, value in (
                    ("--database", args.database),
                    ("--name", args.name),
                    ("--model", args.model),
                    ("--indications", args.indications),
                    ("--basic-indication", args.basic_indication),
                )
                if not value
            ]
            if missing:
                raise ValueError(
                    "Пакетний режим потребує параметри: "
                    + ", ".join(missing)
                )
            connection_fields = (
                args.port,
                args.baudrate,
                args.sleep_timeout,
                args.command_timeout,
            )
            if any(connection_fields) and not all(
                value is not None for value in connection_fields
            ):
                raise ValueError(
                    "Пакетний режим з'єднання потребує --port, "
                    "--baudrate, --sleep-timeout і --command-timeout"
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
            schema_info = SchemaInfo(database)
            scale_models = schema_info.get_sc_models()
            indications = schema_info.get_sc_indications()
            camera_models = schema_info.get_sc_camera_models()
        finally:
            database.close()

        name = args.name or input("Назва вагової точки: ").strip()
        if args.model:
            model = args.model
        else:
            print("Моделі вагопроцесорів:")
            for index, item in enumerate(scale_models, start=1):
                print(f"{index:>3}  {item}")
            choice = input("Оберіть модель: ").strip()
            if not choice.isdigit() or not 1 <= int(choice) <= len(scale_models):
                raise ValueError("Невірний вибір моделі")
            model = scale_models[int(choice) - 1]

        if args.indications:
            selected_indications = tuple(args.indications)
        else:
            print("Показники:")
            for index, item in enumerate(indications, start=1):
                print(f"{index:>3}  {item}")
            choices = input("Оберіть показники через пробіл: ").strip().split()
            if not choices:
                raise ValueError("Потрібно обрати хоча б один показник")
            try:
                indices = [int(item) - 1 for item in choices]
            except ValueError as error:
                raise ValueError("Номер показника має бути цілим числом") from error
            if any(index < 0 or index >= len(indications) for index in indices):
                raise ValueError("Номер показника поза списком")
            selected_indications = tuple(
                dict.fromkeys(
                    indications[index]
                    for index in indices
                    if 0 <= index < len(indications)
                )
            )
            if not selected_indications:
                raise ValueError("Потрібно обрати хоча б один показник")

        if args.basic_indication:
            basic_indication = args.basic_indication
        else:
            print("Базовий показник:")
            for index, item in enumerate(selected_indications, start=1):
                print(f"{index:>3}  {item}")
            choice = input("Оберіть базовий показник: ").strip()
            if not choice.isdigit() or not 1 <= int(choice) <= len(selected_indications):
                raise ValueError("Невірний вибір базового показника")
            basic_indication = selected_indications[int(choice) - 1]

        connection = None
        if any((
            args.port,
            args.baudrate,
            args.sleep_timeout,
            args.command_timeout,
        )) or not args.yes:
            configure_connection = args.port is not None
            if not args.yes and args.port is None:
                configure_connection = input(
                    "Додати з'єднання COM-порту? [y/N]: "
                ).strip().casefold() in ("y", "yes", "т", "так")
            if configure_connection:
                port = args.port or input("Порт [/dev/ttyUSB0]: ").strip() or "/dev/ttyUSB0"
                try:
                    baudrate = args.baudrate or int(
                        input("Швидкість порту [9600]: ").strip() or "9600"
                    )
                except ValueError as error:
                    raise ValueError("Швидкість порту має бути цілим числом") from error
                if baudrate < 1:
                    raise ValueError("Швидкість порту має бути додатним числом")
                sleep_timeout = args.sleep_timeout
                if sleep_timeout is None:
                    try:
                        sleep_timeout = float(
                            input("Таймаут сну [0.45]: ").strip() or "0.45"
                        )
                    except ValueError as error:
                        raise ValueError("Таймаут сну має бути числом") from error
                if sleep_timeout < 0:
                    raise ValueError("Таймаут сну не може бути від'ємним")
                command_timeout = args.command_timeout
                if command_timeout is None:
                    try:
                        command_timeout = float(
                            input("Таймаут команди [1]: ").strip() or "1"
                        )
                    except ValueError as error:
                        raise ValueError("Таймаут команди має бути числом") from error
                if command_timeout < 0:
                    raise ValueError("Таймаут команди не може бути від'ємним")
                connection = {
                    "port": port,
                    "baudrate": baudrate,
                    "sleep_timeout": sleep_timeout,
                    "command_timeout": command_timeout,
                }

        camera = None
        if args.camera or (
            not args.yes
            and input("Додати камеру? [y/N]: ").strip().casefold()
            in ("y", "yes", "т", "так")
        ):
            if args.camera and args.yes:
                missing_camera_fields = [
                    option
                    for option, value in (
                        ("--camera-ip", args.camera_ip),
                        ("--camera-user", args.camera_user),
                        ("--camera-password", args.camera_password),
                        ("--camera-model", args.camera_model),
                    )
                    if not value
                ]
                if missing_camera_fields:
                    raise ValueError(
                        "Пакетний режим камери потребує параметри: "
                        + ", ".join(missing_camera_fields)
                    )

            if args.camera_ip:
                try:
                    ipaddress.ip_address(args.camera_ip.strip())
                except ValueError as error:
                    raise ValueError(
                        f"Некоректна IP-адреса камери: {args.camera_ip}"
                    ) from error
                camera_ip = args.camera_ip.strip()
            else:
                camera_ip = _prompt_ip("IP-адреса камери")
            camera_user = (
                args.camera_user
                if args.camera_user
                else _prompt_required("Користувач камери")
            )
            camera_password = (
                args.camera_password
                if args.camera_password is not None
                else _prompt_required("Пароль камери", secret=True)
            )
            if args.camera_timeout is not None:
                read_timeout = args.camera_timeout
            else:
                try:
                    read_timeout = float(
                        input("Таймаут читання камери [5]: ").strip() or "5"
                    )
                except ValueError as error:
                    raise ValueError(
                        "Таймаут читання камери має бути числом"
                    ) from error
            if read_timeout < 0:
                raise ValueError("Таймаут камери не може бути від'ємним")
            if camera_models:
                if args.camera_model:
                    camera_model = args.camera_model
                    if camera_model not in camera_models:
                        raise ValueError(
                            f"Невідома модель камери: {camera_model}"
                        )
                elif len(camera_models) == 1:
                    camera_model = camera_models[0]
                else:
                    print("Моделі камер:")
                    for index, item in enumerate(camera_models, start=1):
                        print(f"{index:>3}  {item}")
                    choice = input("Оберіть модель камери: ").strip()
                    if not choice.isdigit() or not 1 <= int(choice) <= len(camera_models):
                        raise ValueError("Невірний вибір моделі камери")
                    camera_model = camera_models[int(choice) - 1]
            else:
                raise ValueError("У базі немає доступних моделей камер")
            camera = {
                "ip": camera_ip,
                "user": camera_user,
                "password": camera_password,
                "read_timeout": read_timeout,
                "model": camera_model,
            }

        if not args.yes:
            confirmed = input(
                f"Створити або оновити вагову точку '{name}'? [y/N]: "
            ).strip().casefold() in ("y", "yes", "т", "так")
            if not confirmed:
                print("Додавання вагової точки скасовано.")
                return 0
        report = scale_add(
            selected.name,
            name,
            model,
            selected_indications,
            basic_indication,
            connection=connection,
            camera=camera,
            settings=settings,
        )
        print(
            f"Вагова точка '{report['name']}' "
            f"({report['action']}, ID: {report['id']})."
        )
        return 0
    except (EOFError, KeyboardInterrupt):
        print("\nДодавання вагової точки скасовано.")
        return 0
    except Exception as error:
        print(f"Помилка: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]) or 0)