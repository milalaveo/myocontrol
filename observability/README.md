# Metrics, logs, traces and Telegram alerts

The development Compose `observability` profile contains Prometheus, Grafana, Alertmanager, Jaeger and Loki. Prometheus scrapes four development HTTP services. `prometheus.cloud.yml` scrapes the three cloud HTTP services and Alertmanager; it does not invent a cloud recognition process.

## Telegram: @myocontrolbot

Send `/start` to the bot. Retrieve its token from BotFather and enter it at the hidden prompt:

```sh
python observability/telegram_alerts.py setup --bot myocontrolbot
```

Alternatively use `--token-file /private/token`. Never pass a token as a command argument or commit it. The default output is ignored `data/artifacts/alertmanager-telegram/`, containing a token file and an Alertmanager configuration that references `/run/secrets/telegram_bot_token`. The helper checks the bot identity and chooses a single private recipient. If multiple people have written to the bot, supply `--username <your username>` or an explicit `--chat-id`. An existing bot using webhooks or polling may consume updates; use its known chat ID rather than stopping another application.

The setup refuses to overwrite an existing destination. For rotation, write a new directory, validate it, update mounts and recreate Alertmanager. On Linux the protected parent is mode 0700, while the read-only mounted file is readable by Alertmanager's non-root UID. On Windows protect the directory using filesystem ACLs. The directory is private even though the generated YAML itself contains no token.

For the development stack, set `ALERTMANAGER_CONFIG_DIR` to the absolute generated directory and use:

```sh
docker compose -f compose.yaml -f observability/compose.telegram.yaml --profile observability up -d --build
```

For the existing server, `deploy/install_monitoring.py` securely transfers configuration over SSH stdin, validates it with the pinned Alertmanager `amtool`, and starts the separate monitoring project:

```sh
python deploy/install_monitoring.py --host user@server --identity /private/ssh-key --known-hosts /private/known_hosts
```

The default server directory is `/srv/myocontrol-observability`. Its `.env` contains a generated Grafana password. The installer preserves private files and refuses silent credential replacement. Existing non-secret configuration changes are backed up to `.previous` before replacement. Existing application containers and volumes are not modified. The application Docker network must already exist; customize `APPLICATION_NETWORK` in the server `.env` if needed.

## Delivery verification

Run the probe **inside an application container on the monitoring network**, so Alertmanager's API remains private. From the repository on a POSIX host:

```sh
docker exec -i myocontrol-gateway-1 python - send-test --base http://myocontrol-observability-alertmanager-1:9093 < observability/telegram_alerts.py
```

In PowerShell, pipe `Get-Content -Raw observability/telegram_alerts.py` into the same `docker exec` command. The probe submits a uniquely identified test alert through Alertmanager, waits for a successful Telegram notification counter increase and resolves the test alert. Confirm the corresponding firing/resolved messages in the recipient chat. The counter measures Telegram accepting notifications during the probe; it does not prove a human read them. Never run this real-notification command from CI against the user's bot.

Configured rules cover unavailable HTTP services, failed recognition replays in development, a sustained gateway server-error ratio above 5%, and Telegram delivery failures. Alertmanager groups alerts and repeats unresolved alerts every four hours. A Telegram outage cannot reliably report itself through Telegram; inspect its failure counter in Prometheus/Grafana. Prometheus scrapes Alertmanager to make these failures visible.

## Dashboards and tracing

Grafana: `127.0.0.1:3001`; Prometheus: `127.0.0.1:9090`; Jaeger: `127.0.0.1:16686`. Default Grafana user is `admin`; the password is private server configuration. Use SSH tunnels for remote access, for example:

```sh
ssh -L 3001:127.0.0.1:3001 -L 9090:127.0.0.1:9090 -L 16686:127.0.0.1:16686 user@server
```

The dashboard has service availability, request/error rates, process CPU/memory, experiment and notification metrics. Loki Explore supports structured-log filtering. Correlation IDs and OpenTelemetry connect HTTP traces between gateway and domain services. Enable `OTEL_SDK_DISABLED=false` and `OTEL_LOGS_EXPORTER=otlp` **before starting/recreating the application containers**. Existing applications do not gain exporters merely because monitoring was installed.

For local development, set `GRAFANA_PASSWORD` and the telemetry variables, then run `docker compose --profile observability up -d --build`. After the synthetic flow, `observability/check_telemetry.py` checks metrics, distributed queue traces and centralized logs. Its seven-process synthetic trace expectation belongs to development; use the cloud HTTP services for production tracing.

These are application/process metrics, not host-wide infrastructure monitoring. Recognition timings cover feature extraction and inference only. Jaeger traces are held in memory; this setup is single-node. Logs must not include raw biosignals, passwords or tokens. See the [backend deployment and demo guide](../deploy/README.md) for CI evidence and deployment boundaries.
