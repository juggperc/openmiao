from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("starlette")

from fastapi.testclient import TestClient

from openmiao.config.schema import Config
from openmiao.web import server


def _make_client(tmp_path: Path) -> TestClient:
    cfg = Config()
    cfg.tools.sheets.allowed_paths = [str(tmp_path)]
    cfg.finance.default_revenue_sheet_path = str(tmp_path / "revenue.csv")
    server.get_data_path = lambda: tmp_path  # patch storage root for test isolation
    app = server.create_app(cfg)
    return TestClient(app)


def test_staff_cannot_update_business_profile(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    payload = {
        "name": "Miao LLC",
        "timezone": "America/New_York",
        "currency": "USD",
        "industry": "Retail",
        "owner_name": "Owner",
    }
    r = client.put("/api/business/profile", json=payload, headers={"x-openmiao-role": "staff"})
    assert r.status_code == 403


def test_owner_can_update_business_profile(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    payload = {
        "name": "Miao LLC",
        "timezone": "America/New_York",
        "currency": "USD",
        "industry": "Retail",
        "owner_name": "Owner",
    }
    r = client.put("/api/business/profile", json=payload, headers={"x-openmiao-role": "owner"})
    assert r.status_code == 200
    body = client.get("/api/business/profile").json()
    assert body["name"] == "Miao LLC"


def test_sheet_edit_row1_requires_force(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    sheet_path = str(tmp_path / "sample.csv")
    create = client.post("/api/spreadsheets/create", json={"path": sheet_path, "headers": ["a", "b"]})
    assert create.status_code == 200

    edit = client.post(
        "/api/spreadsheets/edit",
        json={"path": sheet_path, "row": 1, "values": ["x", "y"], "sheet_name": "Sheet1", "force": False},
    )
    assert edit.status_code == 400

    edit_force = client.post(
        "/api/spreadsheets/edit",
        json={"path": sheet_path, "row": 1, "values": ["x", "y"], "sheet_name": "Sheet1", "force": True},
    )
    assert edit_force.status_code == 200
