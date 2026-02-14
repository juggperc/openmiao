"""Revenue KPI calculations for OpenMiao."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta

from openmiao.business.models import RevenueRecord


WINDOW_MAP = {
    "7d": 7,
    "30d": 30,
    "90d": 90,
}


def _parse_date(value: str) -> date:
    return datetime.fromisoformat(value[:10]).date()


def calculate_kpis(records: list[RevenueRecord], window: str = "30d") -> dict:
    days = WINDOW_MAP.get(window, 30)
    today = date.today()
    start = today - timedelta(days=days - 1)

    current = [r for r in records if _parse_date(r.date) >= start]
    previous_start = start - timedelta(days=days)
    previous_end = start - timedelta(days=1)
    previous = [r for r in records if previous_start <= _parse_date(r.date) <= previous_end]

    gross = sum(r.gross_revenue for r in current)
    net = sum(r.net_revenue for r in current)
    prev_gross = sum(r.gross_revenue for r in previous)

    mom_delta_pct = ((gross - prev_gross) / prev_gross * 100.0) if prev_gross else 0.0
    daily_run_rate = gross / days if days else 0.0

    by_category: dict[str, float] = defaultdict(float)
    by_source: dict[str, float] = defaultdict(float)
    for r in current:
        by_category[r.category or "general"] += r.gross_revenue
        by_source[r.source or "manual"] += r.gross_revenue

    top_category = max(by_category.items(), key=lambda x: x[1])[0] if by_category else "n/a"
    top_source = max(by_source.items(), key=lambda x: x[1])[0] if by_source else "n/a"

    explanation = _explain_changes(gross, prev_gross, mom_delta_pct, top_category, top_source)

    return {
        "window": window,
        "gross_revenue": round(gross, 2),
        "net_revenue": round(net, 2),
        "mom_delta_pct": round(mom_delta_pct, 2),
        "daily_run_rate": round(daily_run_rate, 2),
        "top_category": top_category,
        "top_source": top_source,
        "by_category": {k: round(v, 2) for k, v in sorted(by_category.items())},
        "by_source": {k: round(v, 2) for k, v in sorted(by_source.items())},
        "explanation": explanation,
    }


def _explain_changes(
    gross: float,
    prev_gross: float,
    mom_delta_pct: float,
    top_category: str,
    top_source: str,
) -> str:
    if prev_gross == 0:
        return (
            f"This is your first full tracked period. Focus on building repeatable revenue in '{top_category}' "
            f"and validate whether '{top_source}' remains your strongest channel."
        )

    if mom_delta_pct < -10:
        return (
            f"Revenue dropped by {abs(mom_delta_pct):.1f}% vs the previous period. "
            f"Check lead volume and conversion in '{top_source}', and review pricing/promotions in '{top_category}'."
        )
    if mom_delta_pct > 10:
        return (
            f"Revenue is up {mom_delta_pct:.1f}% vs last period. "
            f"Double down on '{top_source}' and replicate top-performing offers in '{top_category}'."
        )
    return (
        "Revenue is stable versus the previous period. "
        f"Look for margin improvements in '{top_category}' and reduce churn in '{top_source}'."
    )
