import curses
import unittest
from unittest.mock import Mock, call, patch

from src import main as menu


class MainMenuTests(unittest.TestCase):
    def test_select_command_starts_at_requested_item(self):
        screen = Mock()
        screen.getmaxyx.return_value = (24, 80)
        screen.getch.return_value = curses.KEY_ENTER

        with patch.object(menu.curses, "curs_set"):
            selected = menu.select_command(screen, initial_selection=4)

        self.assertEqual(selected, 4)

    def test_selection_is_preserved_after_returning_from_command(self):
        with (
            patch.object(menu, "require_admin", return_value=True),
            patch.object(menu.locale, "setlocale"),
            patch.object(menu.curses, "wrapper", side_effect=[3, None]) as wrapper,
            patch.object(menu, "run_command") as run_command,
            patch.object(menu, "wait_to_return", return_value=True),
        ):
            result = menu.main()

        self.assertEqual(result, 0)
        self.assertEqual(
            wrapper.call_args_list,
            [
                call(menu.select_command, 0),
                call(menu.select_command, 3),
            ],
        )
        run_command.assert_called_once_with(*menu.COMMANDS[3])


if __name__ == "__main__":
    unittest.main()
