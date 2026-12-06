"""Read-only cloud monitoring verification, executed inside the gateway container."""

import argparse
from datetime import datetime, timedelta, timezone
import json
import time
import urllib.parse
import urllib.request


def get_json(url, query=None):
    if query:
        url += "?" + urllib.parse.urlencode(query)
    with urllib.request.urlopen(url, timeout=5) as response:
        return json.load(response)


def verify(require_logs=False, require_traces=False):
    targets = get_json("http://prometheus:9090/api/v1/query", {"query": 'up{job="myocontrol-services"}'})["data"]["result"]
    if len(targets) != 3 or not all(item["value"][1] == "1" for item in targets):
        raise ValueError("Three cloud HTTP metrics targets must be healthy")
    if get_json("http://prometheus:9090/api/v1/query", {"query": 'up{job="alertmanager"}'})["data"]["result"][0]["value"][1] != "1":
        raise ValueError("Alertmanager metrics target is unhealthy")
    groups = get_json("http://prometheus:9090/api/v1/rules")["data"]["groups"]
    rules = [rule for group in groups for rule in group["rules"]]
    if not rules or any(rule["health"] != "ok" for rule in rules):
        raise ValueError("Prometheus rules have evaluation errors")
    receivers = get_json("http://alertmanager:9093/api/v2/receivers")
    if not any(item["name"] == "telegram" for item in receivers):
        raise ValueError("Telegram receiver is not active")
    result = {"cloud_http_targets": 3, "alertmanager_target": "up", "healthy_rules": len(rules), "telegram_receiver": "active"}
    if require_logs:
        logs = get_json("http://loki:3100/loki/api/v1/query_range", {"query": '{service_name="gateway"}', "limit": 1})
        if not logs["data"]["result"]:
            raise ValueError("No recent gateway logs in Loki")
        result["gateway_logs"] = "present"
    if require_traces:
        now = datetime.now(timezone.utc)
        query = {"query.service_name": "gateway", "query.start_time_min": (now - timedelta(minutes=10)).isoformat(), "query.start_time_max": (now + timedelta(minutes=1)).isoformat(), "query.search_depth": "100"}
        with urllib.request.urlopen("http://jaeger:16686/api/v3/traces?" + urllib.parse.urlencode(query), timeout=5) as response:
            traces = response.read().decode()
        if not any("gateway" in line and ("data-protocol" in line or "ml-experiments" in line) for line in traces.splitlines()):
            raise ValueError("No recent distributed cloud HTTP trace")
        result["distributed_http_trace"] = "present"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-logs", action="store_true")
    parser.add_argument("--require-traces", action="store_true")
    args = parser.parse_args()
    deadline = time.monotonic() + 40
    while True:
        try:
            result = verify(args.require_logs, args.require_traces)
            print(json.dumps({"event": "cloud_monitoring_verified", "checked_at": datetime.now(timezone.utc).isoformat(), **result}))
            return
        except (OSError, ValueError, KeyError, IndexError):
            if time.monotonic() >= deadline:
                raise SystemExit("Cloud monitoring verification failed; inspect private monitoring endpoints") from None
            time.sleep(2)


if __name__ == "__main__":
    main()
