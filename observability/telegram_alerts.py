"""Configure Telegram without writing tokens into YAML, logs, or command arguments."""

import argparse
from datetime import datetime, timedelta, timezone
import getpass
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


class SetupError(Exception):
    pass


def telegram_call(token, method, data=None):
    # Telegram includes the token in the URL: never print urllib exceptions.
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=urllib.parse.urlencode(data or {}).encode(),
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.load(response)
    except (OSError, ValueError):
        raise SetupError(f"Telegram {method} failed; check connectivity and bot credentials") from None
    if not result.get("ok"):
        raise SetupError(f"Telegram {method} was rejected; check bot settings")
    return result["result"]


def find_chat(updates, username=None):
    chats = {}
    for update in updates:
        message = update.get("message", {})
        chat = message.get("chat", {})
        sender = message.get("from", {})
        # A private chat is unambiguous; never silently subscribe a group.
        if chat.get("type") != "private" or sender.get("is_bot"):
            continue
        if username and sender.get("username", "").casefold() != username.lstrip("@").casefold():
            continue
        if type(chat.get("id")) is int:
            chats[chat["id"]] = chat
    if len(chats) != 1:
        raise SetupError(
            "Send /start to the bot. If multiple users wrote to it, supply --username or --chat-id."
        )
    return next(iter(chats))


def configuration(chat_id):
    if type(chat_id) is not int or chat_id == 0:
        raise SetupError("chat_id must be a nonzero integer")
    return {
        "global": {"resolve_timeout": "5m"},
        "route": {
            "receiver": "telegram",
            "group_by": ["alertname", "service", "instance"],
            "group_wait": "10s",
            "group_interval": "1m",
            "repeat_interval": "4h",
        },
        "receivers": [{
            "name": "telegram",
            "telegram_configs": [{
                "bot_token_file": "/run/secrets/telegram_bot_token",
                "chat_id": chat_id,
                "send_resolved": True,
                "parse_mode": "",
                "message": (
                    '[{{ .Status | toUpper }}] MyoControl\n'
                    '{{ range .Alerts }}{{ .Labels.alertname }}\n'
                    '{{ .Annotations.summary }}\n'
                    '{{ if .Labels.instance }}Instance: {{ .Labels.instance }}\n{{ end }}'
                    '{{ end }}'
                ),
            }],
        }],
    }


def write_configuration(directory, token, chat_id):
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]{20,}", token):
        raise SetupError("Invalid Telegram bot token format")
    directory = Path(directory)
    if directory.exists():
        raise SetupError("Destination already exists; choose a fresh directory for a credential rotation")
    directory.mkdir(parents=True, mode=0o700)
    # Alertmanager runs as uid 65534. A protected parent plus a read-only bind
    # permits that container to read the token without running it as root.
    for name, value in (
        ("bot-token", token + "\n"),
        ("alertmanager.yml", json.dumps(configuration(chat_id), indent=2) + "\n"),
    ):
        path = directory / name
        with path.open("x", encoding="utf-8") as output:
            output.write(value)
        path.chmod(0o644)


def setup(args):
    token = args.token_file.read_text(encoding="utf-8-sig").strip() if args.token_file else getpass.getpass("Telegram bot token: ").strip()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]{20,}", token):
        raise SetupError("Invalid Telegram bot token format")
    bot = telegram_call(token, "getMe")
    if bot.get("username", "").casefold() != args.bot.lstrip("@").casefold():
        raise SetupError("Token belongs to a different bot; no configuration was written")
    chat_id = args.chat_id
    if chat_id is None:
        chat_id = find_chat(telegram_call(token, "getUpdates", {"timeout": 0}), args.username)
    else:
        # Verify the explicit recipient before configuring notifications.
        telegram_call(token, "getChat", {"chat_id": chat_id})
    write_configuration(args.output, token, chat_id)
    print(json.dumps({"event": "telegram_configured", "bot": bot["username"], "directory": str(args.output.resolve())}))


def http_json(base, path, body=None):
    request = urllib.request.Request(
        base.rstrip("/") + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        content = response.read()
    return json.loads(content) if content else None


def notification_counts(base):
    with urllib.request.urlopen(base.rstrip("/") + "/metrics", timeout=10) as response:
        content = response.read().decode()
    counts = {}
    # Request counters are updated after Notify returns. Pipeline attempts are
    # incremented before the HTTP call and cannot prove delivery completed.
    for metric in ("alertmanager_notification_requests_total", "alertmanager_notification_requests_failed_total"):
        counts[metric] = sum(
            float(line.rsplit(" ", 1)[1])
            for line in content.splitlines()
            if line.startswith(metric + "{") and 'integration="telegram"' in line
        )
    return counts


def send_test(args):
    status = http_json(args.base, "/api/v2/status")
    # Fail before posting if Telegram is not the active receiver.
    if "telegram_configs:" not in status.get("config", {}).get("original", ""):
        raise SetupError("Alertmanager has no active Telegram receiver")
    before = notification_counts(args.base)
    now = datetime.now(timezone.utc)
    identity = uuid.uuid4().hex
    alert = {
        "labels": {"alertname": "MyoControlTelegramDeliveryTest", "severity": "info", "instance": identity},
        "annotations": {"summary": "Test notification from MyoControl Alertmanager"},
        "startsAt": now.isoformat(),
        "endsAt": (now + timedelta(minutes=2)).isoformat(),
    }
    try:
        http_json(args.base, "/api/v2/alerts", [alert])
        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            after = notification_counts(args.base)
            attempts = after["alertmanager_notification_requests_total"] - before["alertmanager_notification_requests_total"]
            failures = after["alertmanager_notification_requests_failed_total"] - before["alertmanager_notification_requests_failed_total"]
            if attempts > failures:
                print(json.dumps({"event": "telegram_delivery_accepted", "test_id": identity, "note": "Telegram accepted a notification during this probe; confirm the test message in the recipient chat."}))
                return
            time.sleep(1)
        raise SetupError("No successful Telegram delivery observed before timeout")
    finally:
        alert["endsAt"] = datetime.now(timezone.utc).isoformat()
        http_json(args.base, "/api/v2/alerts", [alert])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    configure = commands.add_parser("setup")
    configure.add_argument("--bot", default="myocontrolbot")
    configure.add_argument("--token-file", type=Path)
    configure.add_argument("--username")
    configure.add_argument("--chat-id", type=int)
    configure.add_argument("--output", type=Path, default=Path("data/artifacts/alertmanager-telegram"))
    configure.set_defaults(operation=setup)
    probe = commands.add_parser("send-test", help="Send a real test alert through Alertmanager")
    probe.add_argument("--base", default="http://alertmanager:9093")
    probe.add_argument("--timeout", type=int, default=45, choices=range(15, 61), metavar="15..60")
    probe.set_defaults(operation=send_test)
    args = parser.parse_args(argv)
    try:
        args.operation(args)
    except (SetupError, OSError, ValueError) as error:
        # urllib exceptions can contain a token-bearing URL; never interpolate them.
        message = str(error) if isinstance(error, SetupError) else "Operation failed; check private files and service connectivity"
        print(json.dumps({"event": "telegram_setup_error", "detail": message}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
