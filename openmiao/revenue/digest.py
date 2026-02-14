"""Human-friendly digest formatting for small business owners."""

from __future__ import annotations


def build_digest(kpis: dict, alerts: list[dict], business_name: str = "your business") -> str:
    lines = [
        f"OpenMiao daily digest for {business_name}",
        "",
        f"Gross revenue ({kpis.get('window', '30d')}): ${kpis.get('gross_revenue', 0):,.2f}",
        f"Net revenue: ${kpis.get('net_revenue', 0):,.2f}",
        f"Period change: {kpis.get('mom_delta_pct', 0):.2f}%",
        f"Daily run rate: ${kpis.get('daily_run_rate', 0):,.2f}",
        f"Top category: {kpis.get('top_category', 'n/a')}",
        f"Top source: {kpis.get('top_source', 'n/a')}",
        "",
        f"What changed: {kpis.get('explanation', '')}",
    ]

    if alerts:
        lines.append("")
        lines.append("Alerts:")
        for item in alerts:
            lines.append(f"- {item.get('message')} Next: {item.get('next_action')}")
    else:
        lines.append("")
        lines.append("Alerts: none. You're in a stable range.")

    return "\n".join(lines)


def format_digest_for_channel(digest: str, channel: str | None = None) -> str:
    """Format digest for compact delivery in messaging channels."""
    if not channel:
        return digest
    ch = channel.lower()
    if ch == "whatsapp":
        compact_lines = []
        for line in digest.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("OpenMiao daily digest"):
                compact_lines.append(f"🐈 {line}")
            elif line.startswith("Alerts:"):
                compact_lines.append("⚠️ Alerts:")
            else:
                compact_lines.append(line)
        return "\n".join(compact_lines)
    return digest
