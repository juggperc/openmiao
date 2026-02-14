"""Data models for business-facing OpenMiao features."""

from dataclasses import dataclass


@dataclass
class BusinessProfile:
    name: str = ""
    timezone: str = "America/New_York"
    currency: str = "USD"
    industry: str = "General"
    owner_name: str = ""


@dataclass
class StaffUser:
    user_id: str
    display_name: str
    role: str = "staff"  # owner | staff
    channel: str = "web"


@dataclass
class RevenueRecord:
    date: str
    gross_revenue: float
    net_revenue: float
    source: str = "manual"
    category: str = "general"
    notes: str = ""


@dataclass
class AlertRule:
    id: int | None = None
    name: str = ""
    metric: str = "gross_revenue"
    operator: str = "drop_pct_gt"
    threshold: float = 20.0
    enabled: bool = True
