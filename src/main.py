"""Interactive entry point for the scale-database commands."""

import curses
import importlib
import locale
import os
import sys
import termios
import traceback
import tty
import unicodedata

if __package__:
    from .commands._common import require_admin
else:
    from commands._common import require_admin


COMMANDS = (
    ("database_add", "Додати базу даних"),
    ("database_delete", "Видалити базу даних"),
    ("database_list", "Переглянути бази даних"),
    ("subscription_add", "Додати підписку"),
    ("subscription_delete", "Видалити підписку"),
    ("subscription_list", "Переглянути підписки"),
    ("scale_add", "Додати ваги"),
    ("scale_delete", "Видалити ваги"),
    ("scale_list", "Переглянути ваги"),
    ("scale_connect", "Підключити ваги"),
    ("scale_disconnect", "Відключити ваги"),
)


def display_width(text: str) -> int:
    return sum(
        2 if unicodedata.east_asian_width(character) in ("W", "F") else 1
        for character in text
    )


def binary_command_name(module_name: str) -> str:
    name = module_name.replace("_", "-")
    return name if name.startswith("scale-") else f"scale-{name}"


def select_command(
    stdscr: curses.window,
    initial_selection: int = 0,
) -> int | None:
    options = list(COMMANDS) + [(None, "Завершити")]
    selected = min(max(initial_selection, 0), len(options) - 1)
    stdscr.keypad(True)
    try:
        curses.curs_set(0)
    except curses.error:
        pass

    while True:
        stdscr.erase()
        height, width = stdscr.getmaxyx()
        title = "Керування базою даних SCALE"

        if height < 5 or width < 20:
            message = "Збільште розмір вікна термінала"
            row = max(0, height // 2)
            x = max(0, (width - display_width(message)) // 2)
            stdscr.addnstr(row, x, message, max(0, width - x - 1), curses.A_REVERSE)
            stdscr.refresh()
            key = stdscr.getch()
            if key in (ord("q"), ord("Q"), 27):
                return None
            continue

        visible_count = min(len(options), height - 4)
        block_height = visible_count + 4
        block_top = max(0, (height - block_height) // 2)
        first_visible = max(0, selected - visible_count + 1)
        first_visible = min(first_visible, len(options) - visible_count)
        label_width = max(display_width(label) for _, label in options)
        command_width = max(
            display_width(binary_command_name(module_name))
            for module_name, _ in COMMANDS
        )
        menu_width = label_width + 2 + command_width
        menu_x = max(0, (width - menu_width) // 2)

        title_x = max(0, (width - display_width(title)) // 2)
        stdscr.addnstr(
            block_top,
            title_x,
            title,
            max(0, width - title_x - 1),
            curses.A_BOLD,
        )

        for row, (module_name, label) in enumerate(
            options[first_visible : first_visible + visible_count],
            start=block_top + 2,
        ):
            attr = (
                curses.A_REVERSE if first_visible + row - block_top - 2 == selected
                else curses.A_NORMAL
            )
            if module_name is not None:
                binary_name = binary_command_name(module_name)
                padding = " " * (label_width - display_width(label) + 2)
                text = f"{label}{padding}{binary_name}"
            else:
                text = label
            stdscr.addnstr(row, menu_x, text, max(0, width - menu_x - 1), attr)

        footer = "↑/↓: вибір   Enter: виконати   q/Esc: вихід"
        footer_x = max(0, (width - display_width(footer)) // 2)
        footer_y = block_top + visible_count + 3
        stdscr.addnstr(
            footer_y,
            footer_x,
            footer,
            max(0, width - footer_x - 1),
            curses.A_DIM,
        )
        stdscr.refresh()

        key = stdscr.getch()
        if key in (curses.KEY_UP, ord("k")):
            selected = (selected - 1) % len(options)
        elif key in (curses.KEY_DOWN, ord("j")):
            selected = (selected + 1) % len(options)
        elif key in (curses.KEY_ENTER, ord("\n"), ord("\r")):
            return selected if options[selected][0] is not None else None
        elif key in (ord("q"), ord("Q"), 27):
            return None


def wait_to_return() -> bool:
    print("Натисніть Enter, щоб повернутися до меню, або Esc, щоб завершити роботу.", end="", flush=True)
    fd = sys.stdin.fileno()
    previous_settings = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        while True:
            key = os.read(fd, 1)
            if key in (b"\r", b"\n"):
                return True
            if key in (b"\x1b", b"\x03", b""):
                return False
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, previous_settings)
        print()


def run_command(module_name: str, label: str) -> None:
    command_name = binary_command_name(module_name)
    separator = "=" * max(40, display_width(label), display_width(command_name))
    print(f"\n{separator}\n{label}\nКоманда: {command_name}\n{separator}\n", flush=True)

    package = f"{__package__}.commands" if __package__ else "commands"
    try:
        command_module = importlib.import_module(f"{package}.{module_name}")
    except ImportError:
        print(f"Не вдалося завантажити команду {module_name}.")
        traceback.print_exc()
        return

    command_main = getattr(command_module, "main", None)
    if not callable(command_main):
        print(f"Команда {module_name} ще не реалізована.")
        return

    try:
        result = command_main()
    except KeyboardInterrupt:
        print("\nВиконання команди перервано.")
    except Exception:
        traceback.print_exc()
    else:
        if isinstance(result, int) and result != 0:
            print(f"Команда завершилася з кодом {result}.")


def main() -> int:
    if not require_admin():
        return 1

    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error as error:
        print(f"Не вдалося налаштувати локаль термінала: {error}", file=sys.stderr)
        return 1

    selected = 0
    while True:
        try:
            selected = curses.wrapper(select_command, selected)
        except KeyboardInterrupt:
            print("\nЗавершення роботи.")
            return 0
        except curses.error as error:
            print(
                f"Помилка curses: {error}. Запустіть програму в інтерактивному терміналі.",
                file=sys.stderr,
            )
            return 1

        if selected is None:
            return 0

        module_name, label = COMMANDS[selected]
        run_command(module_name, label)
        print()
        if not wait_to_return():
            return 0


if __name__ == "__main__":
    raise SystemExit(main())