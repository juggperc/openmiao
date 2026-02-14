"""Spreadsheet tools for local CSV/XLSX workflows."""

from __future__ import annotations

import csv
import shutil
from pathlib import Path
from typing import Any

from openmiao.agent.tools.base import Tool


def _ensure_allowed(path: Path, allowed_paths: list[Path]) -> None:
    if not allowed_paths:
        return
    resolved = path.resolve()
    for root in allowed_paths:
        root_resolved = root.expanduser().resolve()
        if resolved == root_resolved or root_resolved in resolved.parents:
            return
    raise PermissionError(f"Path {path} is outside allowed sheet paths")


def _resolve_path(path: str, allowed_paths: list[Path]) -> Path:
    p = Path(path).expanduser().resolve()
    _ensure_allowed(p, allowed_paths)
    return p


def _backup_if_needed(path: Path, backup_on_write: bool) -> None:
    if backup_on_write and path.exists():
        backup = path.with_suffix(path.suffix + ".bak")
        shutil.copy2(path, backup)


def _is_csv(path: Path) -> bool:
    return path.suffix.lower() == ".csv"


def _is_xlsx(path: Path) -> bool:
    return path.suffix.lower() in {".xlsx", ".xlsm"}


def _load_openpyxl():
    try:
        from openpyxl import Workbook, load_workbook
        return Workbook, load_workbook
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "openpyxl is required for XLSX operations. Install it with: pip install openpyxl"
        ) from exc


def _sheet_preview_rows(rows: list[list[Any]], max_rows: int = 10) -> str:
    rows = rows[:max_rows]
    if not rows:
        return "(empty sheet)"
    lines = []
    for row in rows:
        lines.append(" | ".join(str(v) if v is not None else "" for v in row))
    return "\n".join(lines)


class SheetCreateTool(Tool):
    def __init__(self, allowed_paths: list[Path] | None = None):
        self.allowed_paths = allowed_paths or []

    @property
    def name(self) -> str:
        return "sheet_create"

    @property
    def description(self) -> str:
        return "Create a local CSV or XLSX spreadsheet with optional headers."

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "headers": {"type": "array", "items": {"type": "string"}},
                "sheet_name": {"type": "string"},
            },
            "required": ["path"],
        }

    async def execute(self, path: str, headers: list[str] | None = None, sheet_name: str = "Sheet1", **_: Any) -> str:
        target = _resolve_path(path, self.allowed_paths)
        target.parent.mkdir(parents=True, exist_ok=True)
        headers = headers or []

        if _is_csv(target):
            with target.open("w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                if headers:
                    writer.writerow(headers)
            return f"Created CSV sheet at {target}"

        if _is_xlsx(target):
            Workbook, _ = _load_openpyxl()
            wb = Workbook()
            ws = wb.active
            ws.title = sheet_name
            if headers:
                ws.append(headers)
            wb.save(target)
            return f"Created XLSX sheet at {target}"

        return "Error: Only .csv and .xlsx/.xlsm are supported"


class SheetReadTool(Tool):
    def __init__(self, allowed_paths: list[Path] | None = None, max_rows_read: int = 200):
        self.allowed_paths = allowed_paths or []
        self.max_rows_read = max_rows_read

    @property
    def name(self) -> str:
        return "sheet_read"

    @property
    def description(self) -> str:
        return "Read rows from a local CSV/XLSX sheet."

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "sheet_name": {"type": "string"},
                "start_row": {"type": "integer", "minimum": 1},
                "end_row": {"type": "integer", "minimum": 1},
            },
            "required": ["path"],
        }

    async def execute(
        self,
        path: str,
        sheet_name: str = "Sheet1",
        start_row: int = 1,
        end_row: int | None = None,
        **_: Any,
    ) -> str:
        target = _resolve_path(path, self.allowed_paths)
        if not target.exists():
            return f"Error: Spreadsheet not found: {target}"

        if end_row is None:
            end_row = start_row + self.max_rows_read - 1
        if end_row < start_row:
            return "Error: end_row must be greater than or equal to start_row"

        if _is_csv(target):
            rows: list[list[str]] = []
            with target.open(newline="", encoding="utf-8") as f:
                reader = csv.reader(f)
                for idx, row in enumerate(reader, start=1):
                    if idx < start_row:
                        continue
                    if idx > end_row:
                        break
                    rows.append(row)
            return _sheet_preview_rows(rows, self.max_rows_read)

        if _is_xlsx(target):
            _, load_workbook = _load_openpyxl()
            wb = load_workbook(target)
            ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
            rows: list[list[Any]] = []
            for idx in range(start_row, end_row + 1):
                values = [ws.cell(row=idx, column=col).value for col in range(1, ws.max_column + 1)]
                if not any(v is not None and str(v).strip() for v in values):
                    continue
                rows.append(values)
            return _sheet_preview_rows(rows, self.max_rows_read)

        return "Error: Only .csv and .xlsx/.xlsm are supported"


class SheetWriteTool(Tool):
    def __init__(self, allowed_paths: list[Path] | None = None, backup_on_write: bool = True):
        self.allowed_paths = allowed_paths or []
        self.backup_on_write = backup_on_write

    @property
    def name(self) -> str:
        return "sheet_write"

    @property
    def description(self) -> str:
        return "Write values to a row in CSV/XLSX. Uses 1-based row index."

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "row": {"type": "integer", "minimum": 1},
                "values": {"type": "array", "items": {"type": "string"}},
                "sheet_name": {"type": "string"},
            },
            "required": ["path", "row", "values"],
        }

    async def execute(
        self,
        path: str,
        row: int,
        values: list[str],
        sheet_name: str = "Sheet1",
        **_: Any,
    ) -> str:
        target = _resolve_path(path, self.allowed_paths)
        if row < 1:
            return "Error: row must be >= 1"

        _backup_if_needed(target, self.backup_on_write)

        if _is_csv(target):
            existing: list[list[str]] = []
            if target.exists():
                with target.open(newline="", encoding="utf-8") as f:
                    existing = list(csv.reader(f))
            while len(existing) < row:
                existing.append([])
            existing[row - 1] = [str(v) for v in values]
            with target.open("w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerows(existing)
            return f"Updated row {row} in {target}"

        if _is_xlsx(target):
            Workbook, load_workbook = _load_openpyxl()
            wb = load_workbook(target) if target.exists() else Workbook()
            ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
            for col, value in enumerate(values, start=1):
                ws.cell(row=row, column=col).value = value
            wb.save(target)
            return f"Updated row {row} in {target}"

        return "Error: Only .csv and .xlsx/.xlsm are supported"


class SheetFormulaTool(Tool):
    def __init__(self, allowed_paths: list[Path] | None = None, backup_on_write: bool = True):
        self.allowed_paths = allowed_paths or []
        self.backup_on_write = backup_on_write

    @property
    def name(self) -> str:
        return "sheet_formula"

    @property
    def description(self) -> str:
        return "Set a formula in an XLSX cell (e.g. cell='D2', formula='=SUM(B2:C2)')."

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "cell": {"type": "string"},
                "formula": {"type": "string"},
                "sheet_name": {"type": "string"},
            },
            "required": ["path", "cell", "formula"],
        }

    async def execute(
        self,
        path: str,
        cell: str,
        formula: str,
        sheet_name: str = "Sheet1",
        **_: Any,
    ) -> str:
        target = _resolve_path(path, self.allowed_paths)
        if not _is_xlsx(target):
            return "Error: Formula editing is supported only for .xlsx/.xlsm files"
        if not target.exists():
            return f"Error: Spreadsheet not found: {target}"
        if not cell or not cell[0].isalpha():
            return "Error: Invalid cell reference"

        _backup_if_needed(target, self.backup_on_write)
        _, load_workbook = _load_openpyxl()
        wb = load_workbook(target)
        ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
        ws[cell.upper()] = formula if formula.startswith("=") else f"={formula}"
        wb.save(target)
        return f"Set formula in {cell.upper()} on {target}"


class SheetPreviewTool(Tool):
    def __init__(self, allowed_paths: list[Path] | None = None, max_rows_read: int = 25):
        self.allowed_paths = allowed_paths or []
        self.max_rows_read = max_rows_read

    @property
    def name(self) -> str:
        return "sheet_preview"

    @property
    def description(self) -> str:
        return "Preview the top rows of a spreadsheet quickly."

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "sheet_name": {"type": "string"},
                "rows": {"type": "integer", "minimum": 1, "maximum": 200},
            },
            "required": ["path"],
        }

    async def execute(self, path: str, sheet_name: str = "Sheet1", rows: int = 10, **_: Any) -> str:
        rows = min(rows, self.max_rows_read)
        reader = SheetReadTool(self.allowed_paths, self.max_rows_read)
        return await reader.execute(path=path, sheet_name=sheet_name, start_row=1, end_row=rows)
