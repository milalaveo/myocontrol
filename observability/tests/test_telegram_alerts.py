from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / "telegram_alerts.py"
spec = importlib.util.spec_from_file_location("telegram_alerts", SOURCE)
alerts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(alerts)
TOKEN = "123456:" + "x" * 32  # Synthetic credential, not a Telegram bot.


class TelegramTests(unittest.TestCase):
    def test_chat_selection_requires_one_private_recipient(self):
        updates = [
            {"message": {"chat": {"type": "group", "id": -5}}},
            {"message": {"from": {"username": "alice"}, "chat": {"type": "private", "id": 1}}},
            {"message": {"from": {"username": "bob"}, "chat": {"type": "private", "id": 2}}},
        ]
        with self.assertRaises(alerts.SetupError):
            alerts.find_chat(updates)
        self.assertEqual(1, alerts.find_chat(updates, "@Alice"))
        with self.assertRaises(alerts.SetupError):
            alerts.find_chat(updates, "unknown")

    def test_secret_is_not_embedded_in_config_and_rotation_cannot_overwrite(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "private"
            alerts.write_configuration(directory, TOKEN, 123)
            content = (directory / "alertmanager.yml").read_text()
            self.assertNotIn(TOKEN, content)
            config = json.loads(content)
            receiver = config["receivers"][0]["telegram_configs"][0]
            self.assertEqual(123, receiver["chat_id"])
            self.assertEqual("/run/secrets/telegram_bot_token", receiver["bot_token_file"])
            self.assertTrue(receiver["send_resolved"])
            with self.assertRaises(alerts.SetupError):
                alerts.write_configuration(directory, "654321:" + "y" * 32, 456)
            self.assertEqual(TOKEN, (directory / "bot-token").read_text().strip())

    def test_wrong_bot_is_rejected_without_writing_credentials(self):
        with tempfile.TemporaryDirectory() as temporary:
            token = Path(temporary) / "input"
            token.write_text(TOKEN)
            destination = Path(temporary) / "output"
            with patch.object(alerts, "telegram_call", return_value={"username": "otherbot"}), redirect_stderr(io.StringIO()) as errors:
                result = alerts.main(["setup", "--token-file", str(token), "--output", str(destination)])
            self.assertEqual(1, result)
            self.assertFalse(destination.exists())
            self.assertNotIn(TOKEN, errors.getvalue())

    def test_network_errors_cannot_disclose_the_token(self):
        with patch.object(alerts.urllib.request, "urlopen", side_effect=OSError("failed URL bot" + TOKEN)):
            with self.assertRaises(alerts.SetupError) as error:
                alerts.telegram_call(TOKEN, "getMe")
            self.assertNotIn(TOKEN, str(error.exception))

    def test_delivery_probe_resolves_test_alert_after_success(self):
        responses = [{"config": {"original": "telegram_configs:"}}, None, None]
        before = {"alertmanager_notification_requests_total": 1, "alertmanager_notification_requests_failed_total": 0}
        after = {"alertmanager_notification_requests_total": 2, "alertmanager_notification_requests_failed_total": 0}
        with patch.object(alerts, "http_json", side_effect=responses) as http, patch.object(alerts, "notification_counts", side_effect=[before, after]), redirect_stdout(io.StringIO()) as output:
            result = alerts.main(["send-test"])
        self.assertEqual(0, result)
        self.assertIn("telegram_delivery_accepted", output.getvalue())
        self.assertEqual(3, http.call_count)
        self.assertEqual("/api/v2/alerts", http.call_args.args[1])

    def test_delivery_probe_rejects_an_unconfigured_receiver(self):
        with patch.object(alerts, "http_json", return_value={"config": {"original": "receiver: local"}}) as http, redirect_stderr(io.StringIO()):
            result = alerts.main(["send-test"])
        self.assertEqual(1, result)
        self.assertEqual(1, http.call_count)

    def test_failed_requests_are_not_reported_as_delivery(self):
        before = {"alertmanager_notification_requests_total": 1, "alertmanager_notification_requests_failed_total": 0}
        failed = {"alertmanager_notification_requests_total": 2, "alertmanager_notification_requests_failed_total": 1}
        with patch.object(alerts, "http_json", side_effect=[{"config": {"original": "telegram_configs:"}}, None, None]), patch.object(alerts, "notification_counts", side_effect=[before, failed]), patch.object(alerts.time, "monotonic", side_effect=[0, 0, 100]), patch.object(alerts.time, "sleep"), redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()) as output:
            result = alerts.main(["send-test"])
        self.assertEqual(1, result)
        self.assertNotIn("telegram_delivery_accepted", output.getvalue())


if __name__ == "__main__":
    unittest.main()
