#!/usr/bin/env python3
"""Read and update the scale-database INI configuration."""

import configparser
import os
import sys
import tempfile
from pathlib import Path


def load_config(path: Path) -> configparser.ConfigParser:
    config = configparser.ConfigParser(interpolation=None)
    config.optionxform = str
    with path.open(encoding="utf-8") as config_file:
        config.read_file(config_file)
    return config


def save_config(path: Path, config: configparser.ConfigParser) -> None:
    original_stat = path.stat()
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=path.parent, text=True
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as config_file:
            config.write(config_file)
        os.chown(temporary_name, original_stat.st_uid, original_stat.st_gid)
        os.chmod(temporary_name, original_stat.st_mode)
        os.replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise


def save_credentials(path: Path, user: str, password: str) -> None:
    config = configparser.ConfigParser(interpolation=None)
    config.add_section("credentials")
    config.set("credentials", "admin_user", user)
    config.set("credentials", "admin_password", password)

    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=path.parent, text=True
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as credentials_file:
            config.write(credentials_file)
        os.chmod(temporary_name, 0o600)
        os.replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise


def main() -> int:
    if len(sys.argv) >= 2 and sys.argv[1] == "set-credentials":
        if len(sys.argv) != 3:
            print(f"Usage: {sys.argv[0]} set-credentials FILE", file=sys.stderr)
            return 2
        fields = sys.stdin.buffer.read().split(b"\0")
        if len(fields) != 3 or fields[-1] != b"":
            raise ValueError("credentials input must contain two NUL-delimited values")
        try:
            user, password = (field.decode("utf-8") for field in fields[:2])
        except UnicodeDecodeError as error:
            raise ValueError("credentials must be UTF-8 text") from error
        save_credentials(Path(sys.argv[2]), user, password)
        return 0

    if len(sys.argv) < 5 or sys.argv[1] not in {"get", "set"}:
        print(
            f"Usage: {sys.argv[0]} get FILE SECTION OPTION [DEFAULT]\n"
            f"       {sys.argv[0]} set FILE SECTION OPTION VALUE\n"
            f"       {sys.argv[0]} set-credentials FILE",
            file=sys.stderr,
        )
        return 2

    action, filename, section, option, *arguments = sys.argv[1:]
    path = Path(filename)
    config = load_config(path)

    if action == "get":
        default = arguments[0] if arguments else ""
        print(config.get(section, option, fallback=default))
        return 0

    if len(arguments) != 1:
        print("set requires exactly one value", file=sys.stderr)
        return 2
    if not config.has_section(section):
        config.add_section(section)
    config.set(section, option, arguments[0])
    save_config(path, config)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, configparser.Error, ValueError) as error:
        print(f"scale-database config: {error}", file=sys.stderr)
        raise SystemExit(1)
