"""Linux CI: real Alertmanager, fake local Telegram API; never sends real messages."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import time
import urllib.parse
import uuid


SOURCE = Path(__file__).resolve().parents[1] / "telegram_alerts.py"
spec = importlib.util.spec_from_file_location("telegram_alerts", SOURCE)
alerts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(alerts)
MESSAGES = []


class TelegramAPI(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        if not self.path.endswith("/sendMessage"):
            self.send_error(404)
            return
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if "application/json" in self.headers.get("Content-Type", ""):
            message = json.loads(body)
        else:
            message = {key: values[0] for key, values in urllib.parse.parse_qs(body.decode()).items()}
        MESSAGES.append(message)
        response = json.dumps({"ok": True, "result": {"message_id": len(MESSAGES), "date": int(time.time()), "chat": {"id": 123, "type": "private"}, "text": message.get("text", "")}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), TelegramAPI)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    name = "myocontrol-telegram-test-" + uuid.uuid4().hex[:8]
    base = f"http://127.0.0.1:{port}"
    try:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "private"
            alerts.write_configuration(directory, "123456:" + "x" * 32, 123)
            config = alerts.configuration(123)
            config["route"].update(group_wait="1s", group_interval="1s")
            config["receivers"][0]["telegram_configs"][0]["api_url"] = f"http://127.0.0.1:{server.server_port}"
            (directory / "alertmanager.yml").write_text(json.dumps(config))
            subprocess.run(["docker", "run", "--detach", "--name", name, "--network", "host", "--mount", f"type=bind,source={directory / 'alertmanager.yml'},target=/etc/alertmanager/alertmanager.yml,readonly", "--mount", f"type=bind,source={directory / 'bot-token'},target=/run/secrets/telegram_bot_token,readonly", "prom/alertmanager:v0.28.1", "--config.file=/etc/alertmanager/alertmanager.yml", f"--web.listen-address=127.0.0.1:{port}", "--cluster.listen-address="], check=True)
            deadline = time.monotonic() + 30
            while True:
                try:
                    alerts.http_json(base, "/api/v2/status")
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.5)
            assert alerts.main(["send-test", "--base", base]) == 0
            deadline = time.monotonic() + 15
            while not any("RESOLVED" in message.get("text", "") for message in MESSAGES):
                if time.monotonic() >= deadline:
                    raise AssertionError("No resolved notification delivered through real Alertmanager")
                time.sleep(0.5)
            assert any("FIRING" in message.get("text", "") and "MyoControlTelegramDeliveryTest" in message.get("text", "") for message in MESSAGES)
            print(json.dumps({"event": "telegram_integration_passed", "firing_and_resolved_verified": True, "real_telegram_messages_sent": 0}))
    finally:
        subprocess.run(["docker", "logs", name], check=False)
        subprocess.run(["docker", "rm", "--force", name], check=False)
        server.shutdown()


if __name__ == "__main__":
    main()
