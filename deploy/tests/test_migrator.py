import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch


SOURCE = Path(__file__).resolve().parents[2] / "services/migrator/migrate.py"
spec = importlib.util.spec_from_file_location("migrator", SOURCE)
migrator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migrator)


class ExistingCredentialTests(unittest.TestCase):
    def test_existing_credentials_are_checked_without_role_mutation(self):
        connector = MagicMock()
        cursor = connector.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = (1,)
        settings = {row[2]: "synthetic-password" for row in migrator.SERVICE_LOGINS}
        with patch.dict(os.environ, settings), patch.object(migrator.psycopg, "connect", connector):
            migrator.verify_existing_logins("db.example.test", 5432, "example")
        self.assertEqual(4, connector.call_count)
        self.assertEqual({row[0] for row in migrator.SERVICE_LOGINS}, {call.kwargs["user"] for call in connector.call_args_list})
        self.assertTrue(all(call.args == ("SELECT 1",) for call in cursor.execute.call_args_list))

    def test_failed_existing_login_blocks_deployment(self):
        settings = {row[2]: "synthetic-password" for row in migrator.SERVICE_LOGINS}
        with patch.dict(os.environ, settings), patch.object(migrator.psycopg, "connect", side_effect=RuntimeError("rejected")):
            with self.assertRaises(RuntimeError):
                migrator.verify_existing_logins("db.example.test", 5432, "example")


if __name__ == "__main__":
    unittest.main()
