import unittest
from unittest.mock import patch

from src.commands import (
    database_add,
    database_delete,
    database_list,
    scale_add,
    scale_connect,
    scale_delete,
    scale_disconnect,
    scale_list,
    subscription_add,
    subscription_delete,
    subscription_list,
)


class CommandCliModeTests(unittest.TestCase):
    def test_all_command_mains_accept_explicit_argv(self):
        modules = (
            database_add,
            database_delete,
            database_list,
            scale_add,
            scale_connect,
            scale_delete,
            scale_disconnect,
            scale_list,
            subscription_add,
            subscription_delete,
            subscription_list,
        )
        for module in modules:
            with self.subTest(module=module.__name__):
                try:
                    with patch.object(module, "require_admin", return_value=True):
                        result = module.main(["--help"])
                except SystemExit as error:
                    result = error.code
                self.assertEqual(result, 0)

    def test_main_modules_export_callable_core_functions(self):
        core_names = (
            ("database_add", "database_add"),
            ("database_delete", "database_delete"),
            ("database_list", "database_list"),
            ("subscription_add", "subscription_add"),
            ("subscription_delete", "delete_subscription_group"),
            ("subscription_list", "list_subscriptions"),
        )
        modules = {
            "database_add": database_add,
            "database_delete": database_delete,
            "database_list": database_list,
            "subscription_add": subscription_add,
            "subscription_delete": subscription_delete,
            "subscription_list": subscription_list,
        }
        for module_name, function_name in core_names:
            with self.subTest(module=module_name):
                self.assertTrue(
                    callable(getattr(modules[module_name], function_name))
                )


if __name__ == "__main__":
    unittest.main()
