"""FastAPI web server for OpenMiao dashboards and APIs."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from openmiao.agent.tools.spreadsheet import (
    SheetCreateTool,
    SheetPreviewTool,
    SheetReadTool,
    SheetWriteTool,
)
from openmiao.business.db import BusinessDB
from openmiao.business.models import AlertRule
from openmiao.config.schema import Config
from openmiao.revenue.alerts import detect_alerts
from openmiao.revenue.digest import build_digest, format_digest_for_channel
from openmiao.revenue.importer import import_revenue_csv
from openmiao.revenue.kpi import calculate_kpis
from openmiao.utils.helpers import get_data_path


class RevenueImportRequest(BaseModel):
    path: str
    source: str = "csv"


class SpreadsheetCreateRequest(BaseModel):
    path: str
    headers: list[str] = Field(default_factory=list)
    sheet_name: str = "Sheet1"


class SpreadsheetEditRequest(BaseModel):
    path: str
    row: int = Field(ge=1)
    values: list[str]
    sheet_name: str = "Sheet1"


class AlertRuleRequest(BaseModel):
    name: str
    metric: str = "gross_revenue"
    operator: str = "drop_pct_gt"
    threshold: float = 20.0
    enabled: bool = True


class AssistantChatRequest(BaseModel):
    message: str


def _allowed_sheet_paths(config: Config) -> list[Path]:
    raw = config.tools.sheets.allowed_paths
    if raw:
        return [Path(p).expanduser() for p in raw]
    default_root = Path(config.finance.default_revenue_sheet_path).expanduser().resolve().parent
    return [default_root]


def create_app(config: Config) -> FastAPI:
    app = FastAPI(title="OpenMiao Dashboard", version="1.0.0")
    data_path = get_data_path()
    db = BusinessDB(data_path / "data" / "openmiao.db")

    sheet_create = SheetCreateTool(allowed_paths=_allowed_sheet_paths(config))
    sheet_write = SheetWriteTool(
        allowed_paths=_allowed_sheet_paths(config),
        backup_on_write=config.tools.sheets.backup_on_write,
    )
    sheet_read = SheetReadTool(
        allowed_paths=_allowed_sheet_paths(config),
        max_rows_read=config.tools.sheets.max_rows_read,
    )
    sheet_preview = SheetPreviewTool(
        allowed_paths=_allowed_sheet_paths(config),
        max_rows_read=config.tools.sheets.max_rows_read,
    )

    @app.get("/", response_class=HTMLResponse)
    async def dashboard_home() -> str:
        return """
<!doctype html>
<html>
<head>
  <meta charset=\"utf-8\" />
  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />
  <title>OpenMiao</title>
  <style>
    :root { --bg: #fff8ef; --fg: #2d2118; --accent: #ff8c42; --card: #ffffff; --muted: #7a685b; }
    body { margin: 0; font-family: ui-rounded, "Avenir Next", "Segoe UI", sans-serif; background: radial-gradient(circle at top right, #ffe1c4, var(--bg)); color: var(--fg); }
    .wrap { max-width: 980px; margin: 0 auto; padding: 24px; }
    .hero { background: var(--card); border-radius: 18px; padding: 20px; box-shadow: 0 8px 20px rgba(0,0,0,.08); }
    h1 { margin: 0; font-size: 2rem; }
    .subtitle { color: var(--muted); margin-top: 8px; }
    .grid { margin-top: 18px; display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 12px; }
    .card { background: var(--card); border-radius: 14px; padding: 14px; box-shadow: 0 5px 14px rgba(0,0,0,.07); }
    .card h2 { font-size: 1rem; margin: 0 0 8px 0; }
    .pill { display: inline-block; padding: 4px 10px; border-radius: 999px; background: #ffe7d6; color: #7b3f1f; font-size: .8rem; }
    a { color: #8f3f00; }
  </style>
</head>
<body>
  <div class=\"wrap\">
    <div class=\"hero\">
      <h1>OpenMiao</h1>
      <div class=\"subtitle\">Your cat assistant for running a small business with less stress.</div>
      <div style=\"margin-top:10px\"><span class=\"pill\">Web + WhatsApp ready</span></div>
    </div>
    <div class=\"grid\">
      <div class=\"card\"><h2>Today cockpit</h2><p>Use <code>/api/kpis?window=30d</code> for live KPI snapshots.</p></div>
      <div class=\"card\"><h2>Spreadsheets</h2><p>Create/edit via <code>/api/spreadsheets/create</code> and <code>/api/spreadsheets/edit</code>.</p></div>
      <div class=\"card\"><h2>Revenue Insights</h2><p>Import CSV via <code>/api/revenue/import</code> and get digest with <code>/api/revenue/digest</code>.</p></div>
      <div class=\"card\"><h2>Automations</h2><p>Use cron commands to schedule daily digests and alert checks.</p></div>
    </div>
  </div>
</body>
</html>
"""

    @app.get("/api/kpis")
    async def get_kpis(window: str = "30d") -> dict:
        records = db.list_revenue_records()
        kpis = calculate_kpis(records, window=window)
        alerts = detect_alerts(kpis, db.list_alert_rules(enabled_only=True))
        return {"kpis": kpis, "alerts": alerts}

    @app.post("/api/revenue/import")
    async def import_revenue(payload: RevenueImportRequest) -> dict:
        records = import_revenue_csv(payload.path, payload.source)
        inserted = db.insert_revenue_records(records)
        db.record_import(import_type="csv", source_name=payload.source, row_count=inserted)
        return {"inserted": inserted, "path": payload.path}

    @app.get("/api/revenue/digest")
    async def revenue_digest(window: str = "30d", channel: str = "") -> dict:
        profile = db.get_business_profile()
        records = db.list_revenue_records()
        kpis = calculate_kpis(records, window=window)
        alerts = detect_alerts(kpis, db.list_alert_rules(enabled_only=True))
        digest = build_digest(kpis, alerts, business_name=profile.name or "your business")
        digest = format_digest_for_channel(digest, channel=channel or None)
        return {"digest": digest, "alerts": alerts, "kpis": kpis}

    @app.post("/api/spreadsheets/create")
    async def api_sheet_create(payload: SpreadsheetCreateRequest) -> dict:
        result = await sheet_create.execute(path=payload.path, headers=payload.headers, sheet_name=payload.sheet_name)
        if result.startswith("Error:"):
            raise HTTPException(status_code=400, detail=result)
        return {"result": result}

    @app.post("/api/spreadsheets/edit")
    async def api_sheet_edit(payload: SpreadsheetEditRequest) -> dict:
        result = await sheet_write.execute(
            path=payload.path,
            row=payload.row,
            values=payload.values,
            sheet_name=payload.sheet_name,
        )
        if result.startswith("Error:"):
            raise HTTPException(status_code=400, detail=result)
        return {"result": result}

    @app.get("/api/spreadsheets/preview")
    async def api_sheet_preview(path: str, sheet_name: str = "Sheet1", rows: int = 10) -> dict:
        result = await sheet_preview.execute(path=path, sheet_name=sheet_name, rows=rows)
        if result.startswith("Error:"):
            raise HTTPException(status_code=400, detail=result)
        return {"preview": result}

    @app.post("/api/alerts/rules")
    async def api_alert_rule(payload: AlertRuleRequest) -> dict:
        saved = db.save_alert_rule(
            AlertRule(
                name=payload.name,
                metric=payload.metric,
                operator=payload.operator,
                threshold=payload.threshold,
                enabled=payload.enabled,
            )
        )
        return {"id": saved.id, "name": saved.name}

    @app.post("/api/assistant/chat")
    async def api_assistant_chat(payload: AssistantChatRequest) -> dict:
        # Keep web endpoint deterministic and lightweight for business workflows.
        if not payload.message.strip():
            raise HTTPException(status_code=400, detail="Message cannot be empty")

        if "kpi" in payload.message.lower() or "revenue" in payload.message.lower():
            records = db.list_revenue_records()
            kpis = calculate_kpis(records, window="30d")
            return {
                "reply": (
                    f"30d gross revenue is ${kpis['gross_revenue']:,.2f}, "
                    f"net is ${kpis['net_revenue']:,.2f}, "
                    f"change is {kpis['mom_delta_pct']:.2f}%."
                )
            }

        return {
            "reply": (
                "OpenMiao heard you. For spreadsheet actions, use the spreadsheet APIs or `openmiao sheets ...` commands."
            )
        }

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"ok": True}

    return app
