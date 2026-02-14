"""FastAPI web server for OpenMiao dashboards and APIs."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from openmiao.agent.tools.spreadsheet import (
    SheetCreateTool,
    SheetPreviewTool,
    SheetReadTool,
    SheetWriteTool,
)
from openmiao.business.db import BusinessDB
from openmiao.business.models import AlertRule, BusinessProfile, StaffUser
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
    force: bool = False


class AlertRuleRequest(BaseModel):
    name: str
    metric: str = "gross_revenue"
    operator: str = "drop_pct_gt"
    threshold: float = 20.0
    enabled: bool = True


class AssistantChatRequest(BaseModel):
    message: str


class BusinessProfileRequest(BaseModel):
    name: str
    timezone: str
    currency: str
    industry: str
    owner_name: str


class StaffRequest(BaseModel):
    user_id: str
    display_name: str
    role: str = "staff"
    channel: str = "web"


def _resolve_role(x_openmiao_role: str | None) -> str:
    role = (x_openmiao_role or "owner").strip().lower()
    return "owner" if role == "owner" else "staff"


def _require_owner(role: str) -> None:
    if role != "owner":
        raise HTTPException(status_code=403, detail="owner role required for this action")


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
    app.state.web_agent = None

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
    :root { --bg: #fef7ef; --fg: #2c2119; --card: #fff; --muted: #7b6d61; --line: #e9ddcf; --accent: #ff8f45; --accent-2: #ffc089; }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: ui-rounded, "Avenir Next", "Segoe UI", sans-serif; color: var(--fg); background: radial-gradient(circle at 5% 5%, #ffe9d1, var(--bg)); }
    .wrap { max-width: 1100px; margin: 0 auto; padding: 20px; }
    .hero { background: linear-gradient(120deg, #fff, #fff4e8); border-radius: 18px; border: 1px solid var(--line); padding: 20px; }
    .hero h1 { margin: 0; font-size: 2rem; }
    .sub { color: var(--muted); margin-top: 6px; }
    .tabs { margin-top: 12px; display: flex; gap: 8px; flex-wrap: wrap; }
    .tab { border: 1px solid var(--line); background: #fff; border-radius: 999px; padding: 7px 12px; font-size: .88rem; }
    .grid { margin-top: 14px; display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(245px, 1fr)); }
    .card { background: var(--card); border-radius: 14px; border: 1px solid var(--line); padding: 14px; min-height: 140px; }
    h2 { margin: 0 0 8px 0; font-size: 1rem; }
    .kpi { font-size: 1.4rem; font-weight: 700; margin: 6px 0; }
    .muted { color: var(--muted); font-size: .9rem; }
    .row { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 10px; }
    input, select, button { border-radius: 10px; border: 1px solid var(--line); padding: 8px 10px; font: inherit; }
    button { background: linear-gradient(120deg, var(--accent), var(--accent-2)); border: none; color: #3b2311; font-weight: 600; cursor: pointer; }
    pre { white-space: pre-wrap; background: #fff8f2; border: 1px solid var(--line); border-radius: 10px; padding: 10px; max-height: 240px; overflow: auto; }
    .full { grid-column: 1 / -1; }
  </style>
</head>
<body>
  <div class=\"wrap\">
    <div class=\"hero\">
      <h1>OpenMiao</h1>
      <div class=\"sub\">a lightweight operating copilot for small business owners.</div>
      <div class=\"tabs\">
        <div class=\"tab\">today cockpit</div>
        <div class=\"tab\">spreadsheet workspace</div>
        <div class=\"tab\">revenue insights</div>
        <div class=\"tab\">automations</div>
      </div>
    </div>
    <div class=\"grid\">
      <div class=\"card\">
        <h2>today cockpit</h2>
        <div class=\"muted\">30d gross revenue</div>
        <div id=\"kpiGross\" class=\"kpi\">-</div>
        <div id=\"kpiDelta\" class=\"muted\">-</div>
        <div id=\"kpiAlert\" class=\"muted\">loading alerts...</div>
      </div>

      <div class=\"card\">
        <h2>spreadsheet workspace</h2>
        <div class=\"muted\">preview a local csv/xlsx file</div>
        <div class=\"row\">
          <input id=\"sheetPath\" placeholder=\"/path/to/file.csv\" style=\"flex:1\" />
          <button onclick=\"previewSheet()\">preview</button>
        </div>
        <pre id=\"sheetPreview\">no preview yet.</pre>
      </div>

      <div class=\"card\">
        <h2>revenue insights</h2>
        <div class=\"row\">
          <select id=\"digestWindow\">
            <option value=\"7d\">7d</option>
            <option value=\"30d\" selected>30d</option>
            <option value=\"90d\">90d</option>
          </select>
          <button onclick=\"loadDigest()\">generate digest</button>
        </div>
        <pre id=\"digestText\">digest will appear here.</pre>
      </div>

      <div class=\"card\">
        <h2>automations</h2>
        <div class=\"muted\">daily digest and anomaly checks are configured from cli cron + heartbeat.</div>
        <div class=\"row\">
          <button onclick=\"pingHealth()\">health check</button>
        </div>
        <pre id=\"healthText\">status unknown.</pre>
      </div>

      <div class=\"card full\">
        <h2>assistant chat</h2>
        <div class=\"row\">
          <input id=\"chatInput\" placeholder=\"ask for revenue, sheets, or priorities...\" style=\"flex:1\" />
          <button onclick=\"askAssistant()\">send</button>
        </div>
        <pre id=\"chatReply\">no message yet.</pre>
      </div>
    </div>
  </div>
  <script>
    async function fetchJson(url, opts) {
      const r = await fetch(url, opts);
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || 'request failed');
      return data;
    }
    async function loadKpis() {
      try {
        const data = await fetchJson('/api/kpis?window=30d');
        document.getElementById('kpiGross').innerText = '$' + Number(data.kpis.gross_revenue || 0).toLocaleString();
        document.getElementById('kpiDelta').innerText = 'period change: ' + data.kpis.mom_delta_pct + '%';
        document.getElementById('kpiAlert').innerText = data.alerts.length ? data.alerts[0].message : 'no active alerts.';
      } catch (e) {
        document.getElementById('kpiAlert').innerText = e.message;
      }
    }
    async function previewSheet() {
      const path = document.getElementById('sheetPath').value.trim();
      if (!path) return;
      try {
        const data = await fetchJson('/api/spreadsheets/preview?path=' + encodeURIComponent(path));
        document.getElementById('sheetPreview').innerText = data.preview;
      } catch (e) {
        document.getElementById('sheetPreview').innerText = e.message;
      }
    }
    async function loadDigest() {
      try {
        const window = document.getElementById('digestWindow').value;
        const data = await fetchJson('/api/revenue/digest?window=' + encodeURIComponent(window));
        document.getElementById('digestText').innerText = data.digest;
      } catch (e) {
        document.getElementById('digestText').innerText = e.message;
      }
    }
    async function pingHealth() {
      try {
        const data = await fetchJson('/healthz');
        document.getElementById('healthText').innerText = JSON.stringify(data, null, 2);
      } catch (e) {
        document.getElementById('healthText').innerText = e.message;
      }
    }
    async function askAssistant() {
      const message = document.getElementById('chatInput').value.trim();
      if (!message) return;
      try {
        const data = await fetchJson('/api/assistant/chat', {
          method: 'POST',
          headers: {'content-type': 'application/json'},
          body: JSON.stringify({message})
        });
        document.getElementById('chatReply').innerText = data.reply;
      } catch (e) {
        document.getElementById('chatReply').innerText = e.message;
      }
    }
    loadKpis();
  </script>
</body>
</html>
"""

    async def _chat_via_agent(message: str, role: str) -> str | None:
        """Route web chat through the existing agent/session flow when configured."""
        try:
            if app.state.web_agent is None:
                from openmiao.bus.queue import MessageBus
                from openmiao.agent.loop import AgentLoop
                from openmiao.providers.litellm_provider import LiteLLMProvider

                provider_cfg = config.get_provider()
                if not (provider_cfg and provider_cfg.api_key):
                    return None
                provider = LiteLLMProvider(
                    api_key=provider_cfg.api_key,
                    api_base=config.get_api_base(),
                    default_model=config.agents.defaults.model,
                    extra_headers=provider_cfg.extra_headers,
                    provider_name=config.get_provider_name(),
                )
                app.state.web_agent = AgentLoop(
                    bus=MessageBus(),
                    provider=provider,
                    workspace=config.workspace_path,
                    model=config.agents.defaults.model,
                    temperature=config.agents.defaults.temperature,
                    max_tokens=config.agents.defaults.max_tokens,
                    max_iterations=config.agents.defaults.max_tool_iterations,
                    memory_window=config.agents.defaults.memory_window,
                    brave_api_key=config.tools.web.search.api_key or None,
                    exec_config=config.tools.exec,
                    sheets_config=config.tools.sheets,
                    restrict_to_workspace=config.tools.restrict_to_workspace,
                )
            return await app.state.web_agent.process_direct(
                message,
                session_key=f"web:{role}",
                channel="web",
                chat_id=role,
            )
        except Exception:
            return None

    @app.get("/api/kpis")
    async def get_kpis(window: str = "30d") -> dict:
        records = db.list_revenue_records()
        kpis = calculate_kpis(records, window=window)
        alerts = detect_alerts(kpis, db.list_alert_rules(enabled_only=True))
        return {"kpis": kpis, "alerts": alerts}

    @app.post("/api/revenue/import")
    async def import_revenue(payload: RevenueImportRequest, x_openmiao_role: str | None = Header(default=None)) -> dict:
        _require_owner(_resolve_role(x_openmiao_role))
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
        if payload.row == 1 and not payload.force:
            raise HTTPException(
                status_code=400,
                detail="editing row 1 requires force=true to prevent accidental header overwrite",
            )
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

    @app.get("/api/business/profile")
    async def api_business_profile() -> dict:
        profile = db.get_business_profile()
        return {
            "name": profile.name,
            "timezone": profile.timezone,
            "currency": profile.currency,
            "industry": profile.industry,
            "ownerName": profile.owner_name,
        }

    @app.put("/api/business/profile")
    async def api_business_profile_update(
        payload: BusinessProfileRequest,
        x_openmiao_role: str | None = Header(default=None),
    ) -> dict:
        _require_owner(_resolve_role(x_openmiao_role))
        db.upsert_business_profile(
            BusinessProfile(
                name=payload.name,
                timezone=payload.timezone,
                currency=payload.currency,
                industry=payload.industry,
                owner_name=payload.owner_name,
            )
        )
        return {"ok": True}

    @app.get("/api/staff")
    async def api_staff_list() -> dict:
        users = db.list_staff_users()
        return {
            "staff": [
                {
                    "userId": u.user_id,
                    "displayName": u.display_name,
                    "role": u.role,
                    "channel": u.channel,
                }
                for u in users
            ]
        }

    @app.post("/api/staff")
    async def api_staff_create(payload: StaffRequest, x_openmiao_role: str | None = Header(default=None)) -> dict:
        _require_owner(_resolve_role(x_openmiao_role))
        role = payload.role if payload.role in {"owner", "staff"} else "staff"
        db.upsert_staff_user(
            StaffUser(
                user_id=payload.user_id,
                display_name=payload.display_name,
                role=role,
                channel=payload.channel,
            )
        )
        return {"ok": True, "userId": payload.user_id}

    @app.post("/api/alerts/rules")
    async def api_alert_rule(payload: AlertRuleRequest, x_openmiao_role: str | None = Header(default=None)) -> dict:
        _require_owner(_resolve_role(x_openmiao_role))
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
    async def api_assistant_chat(payload: AssistantChatRequest, x_openmiao_role: str | None = Header(default=None)) -> dict:
        if not payload.message.strip():
            raise HTTPException(status_code=400, detail="Message cannot be empty")
        role = _resolve_role(x_openmiao_role)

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

        routed_reply = await _chat_via_agent(payload.message, role=role)
        if routed_reply:
            return {"reply": routed_reply}

        return {
            "reply": (
                "OpenMiao heard you. For spreadsheet actions, use the spreadsheet APIs or `openmiao sheets ...` commands."
            )
        }

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"ok": True}

    return app
