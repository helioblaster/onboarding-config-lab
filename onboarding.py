"""Offline customer configuration onboarding and support report (synthetic data)."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

COLUMNS = ("account_code", "plan", "timezone", "channel", "enabled")
PLANS = {"basic", "standard", "premium"}
TIMEZONES = {"UTC", "America/Recife", "America/Sao_Paulo"}
CHANNELS = {"email", "portal"}
BOOL = {"true": 1, "false": 0}
CODE = re.compile(r"LAB-[0-9]{3}\Z")
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
  account_code TEXT PRIMARY KEY,
  plan TEXT NOT NULL CHECK(plan IN ('basic','standard','premium')),
  timezone TEXT NOT NULL,
  channel TEXT NOT NULL CHECK(channel IN ('email','portal')),
  enabled INTEGER NOT NULL CHECK(enabled IN (0,1))
);
CREATE TABLE IF NOT EXISTS imports (
  batch_id TEXT PRIMARY KEY,
  summary TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS issues (
  batch_id TEXT NOT NULL REFERENCES imports(batch_id),
  line INTEGER NOT NULL,
  account_code TEXT NOT NULL,
  reason TEXT NOT NULL,
  PRIMARY KEY(batch_id,line)
);
"""

@dataclass(frozen=True)
class Settings:
    account_code: str
    plan: str
    timezone: str
    channel: str
    enabled: int

    def tuple(self):
        return self.account_code, self.plan, self.timezone, self.channel, self.enabled


def parse(payload: bytes):
    # utf-8-sig permits spreadsheet exports with BOM, but schema is exact.
    decoded = payload.decode("utf-8-sig")
    import io
    reader = csv.DictReader(io.StringIO(decoded, newline=""), strict=True)
    if tuple(reader.fieldnames or ()) != COLUMNS:
        raise ValueError(f"Expected header: {','.join(COLUMNS)}")
    groups = defaultdict(list)
    issues = []
    for row in reader:
        line = reader.line_num
        if None in row or any(row.get(field) is None for field in COLUMNS):
            issues.append((line, "", "column_count"))
            continue
        values = {field: row[field].strip() for field in COLUMNS}
        code = values["account_code"].upper()
        plan = values["plan"].lower()
        timezone = values["timezone"]
        channel = values["channel"].lower()
        enabled = values["enabled"].lower()
        if not CODE.fullmatch(code):
            issues.append((line, "", "invalid_account_code"))
        elif plan not in PLANS:
            issues.append((line, code, "invalid_plan"))
        elif timezone not in TIMEZONES:
            issues.append((line, code, "invalid_timezone"))
        elif channel not in CHANNELS:
            issues.append((line, code, "invalid_channel"))
        elif enabled not in BOOL:
            issues.append((line, code, "invalid_enabled"))
        elif plan == "basic" and channel == "portal":
            issues.append((line, code, "channel_not_allowed_for_plan"))
        else:
            groups[code].append((line, Settings(code, plan, timezone, channel, BOOL[enabled])))
    candidates = []
    for code, rows in groups.items():
        if len({settings for _, settings in rows}) != 1:
            issues.extend((line, code, "batch_conflict") for line, _ in rows)
        else:
            candidates.append(rows[0])
            issues.extend((line, code, "duplicate_row") for line, _ in rows[1:])
    return candidates, issues


def ingest(conn: sqlite3.Connection, payload: bytes):
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    batch_id = hashlib.sha256(payload).hexdigest()
    candidates, issues = parse(payload)
    with conn:
        # BEGIN IMMEDIATE serializes import decisions against concurrent writers.
        conn.execute("BEGIN IMMEDIATE")
        previous = conn.execute("SELECT summary FROM imports WHERE batch_id=?", (batch_id,)).fetchone()
        if previous:
            return dict(json.loads(previous[0]), replay=True)
        inserted = unchanged = 0
        for line, settings in candidates:
            row = conn.execute("SELECT account_code, plan, timezone, channel, enabled FROM settings WHERE account_code=?", (settings.account_code,)).fetchone()
            if row is None:
                conn.execute("INSERT INTO settings VALUES (?,?,?,?,?)", settings.tuple())
                inserted += 1
            elif tuple(row) == settings.tuple():
                unchanged += 1
            else:
                issues.append((line, settings.account_code, "existing_config_conflict"))
        summary = dict(batch_id=batch_id, inserted=inserted, unchanged=unchanged,
                       issues=len(issues), rows=inserted + unchanged + len(issues))
        conn.execute("INSERT INTO imports VALUES (?,?)", (batch_id, json.dumps(summary, sort_keys=True)))
        conn.executemany("INSERT INTO issues VALUES (?,?,?,?)",
                         [(batch_id, line, code, reason) for line, code, reason in sorted(issues)])
        return dict(summary, replay=False)


def write_report(conn, summary, output: Path):
    output.mkdir(parents=True, exist_ok=True)
    with (output / "support_issues.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["line", "account_code", "reason", "recommended_action"])
        actions = {
            "column_count": "Corrigir número de colunas e exportar novamente",
            "invalid_account_code": "Conferir código fictício LAB-nnn",
            "invalid_plan": "Confirmar plano autorizado",
            "invalid_timezone": "Confirmar fuso no cadastro",
            "invalid_channel": "Usar email ou portal",
            "invalid_enabled": "Usar true ou false",
            "channel_not_allowed_for_plan": "Revisar parametrização e contrato fictício",
            "batch_conflict": "Conciliar as versões do mesmo código",
            "duplicate_row": "Remover duplicata exata",
            "existing_config_conflict": "Escalar alteração; não sobrescrever configuração",
        }
        for line, code, reason in conn.execute("SELECT line, account_code, reason FROM issues WHERE batch_id=? ORDER BY line", (summary["batch_id"],)):
            writer.writerow([line, code, reason, actions[reason]])
    (output / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with (output / "active_settings.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(COLUMNS)
        writer.writerows(conn.execute("SELECT account_code,plan,timezone,channel,enabled FROM settings ORDER BY account_code"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        # Parse before opening database to avoid side effects on a malformed file.
        payload = args.input.read_bytes()
        parse(payload)
        with sqlite3.connect(args.db) as conn:
            summary = ingest(conn, payload)
            write_report(conn, summary, args.output)
        print(json.dumps(summary, sort_keys=True))
    except (OSError, ValueError, UnicodeError, sqlite3.Error, csv.Error) as exc:
        parser.exit(2, f"Import rejected: {exc}\n")

if __name__ == "__main__":
    main()
