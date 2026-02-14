"""Alert detection for revenue anomalies."""

from __future__ import annotations

from openmiao.business.models import AlertRule


DEFAULT_THRESHOLDS = {
    "drop_pct_gt": 20.0,
    "spike_pct_gt": 30.0,
}


def detect_alerts(kpis: dict, rules: list[AlertRule] | None = None) -> list[dict]:
    rules = rules or [
        AlertRule(name="Revenue drop", operator="drop_pct_gt", threshold=DEFAULT_THRESHOLDS["drop_pct_gt"]),
        AlertRule(name="Revenue spike", operator="spike_pct_gt", threshold=DEFAULT_THRESHOLDS["spike_pct_gt"]),
    ]

    alerts: list[dict] = []
    delta = float(kpis.get("mom_delta_pct", 0.0))

    for rule in rules:
        if not rule.enabled:
            continue
        if rule.operator == "drop_pct_gt" and delta < 0 and abs(delta) > rule.threshold:
            alerts.append(
                {
                    "severity": "high",
                    "rule": rule.name,
                    "message": f"Revenue is down {abs(delta):.1f}% (threshold {rule.threshold:.1f}%).",
                    "next_action": "Review daily sales by channel and identify top decline drivers.",
                }
            )
        if rule.operator == "spike_pct_gt" and delta > rule.threshold:
            alerts.append(
                {
                    "severity": "info",
                    "rule": rule.name,
                    "message": f"Revenue is up {delta:.1f}% (threshold {rule.threshold:.1f}%).",
                    "next_action": "Capture what worked this period and repeat it next cycle.",
                }
            )
    return alerts
