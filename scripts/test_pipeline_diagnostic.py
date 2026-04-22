"""
scripts/test_pipeline_diagnostic.py
────────────────────────────────────
Full end-to-end diagnostic script:
  1. Polls the inbox (exactly like the 5-min scheduler)
  2. Shows RAW extraction output from every attachment
  3. Shows the ETL-mapped record (after golden whitelist)
  4. Shows the final DB rows that were stored

Run from the project root:
    $env:PYTHONPATH="."; python scripts/test_pipeline_diagnostic.py
"""

import logging
import json
import sqlite3
import os
import glob
from datetime import datetime

# ── Pretty terminal colours (works on Windows PowerShell) ────────────────────
RESET  = "\033[0m"
BOLD   = "\033[1m"
GREEN  = "\033[92m"
YELLOW = "\033[93m"
CYAN   = "\033[96m"
RED    = "\033[91m"
GREY   = "\033[90m"

def banner(title: str, colour: str = CYAN):
    w = 65
    print(f"\n{colour}{BOLD}{'=' * w}")
    print(f"  {title}")
    print(f"{'=' * w}{RESET}")

def ok(msg):  print(f"  {GREEN}OK  {RESET}{msg}")
def warn(msg): print(f"  {YELLOW}WARN  {RESET}{msg}")
def err(msg):  print(f"  {RED}ERR  {RESET}{msg}")
def info(msg): print(f"  {GREY}INFO  {RESET}{msg}")

# ── Logging setup ─────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)-8s %(name)s: %(message)s"
)

DB_PATH = "data/finops.db"

# ─────────────────────────────────────────────────────────────────────────────
#  STEP 1 — Poll inbox
# ─────────────────────────────────────────────────────────────────────────────
def step1_poll_inbox():
    banner("STEP 1 — Polling Microsoft 365 Inbox")
    from app.core.graph_monitor import GraphEmailMonitor
    monitor = GraphEmailMonitor()
    info("Running poll_and_process()...")
    monitor.poll_and_process()
    ok("Poll complete. Check logs above for [MATCH] / [Skip] messages.")

# ─────────────────────────────────────────────────────────────────────────────
#  STEP 2 — Show raw extraction for every attachment in data/attachments/
# ─────────────────────────────────────────────────────────────────────────────
def step2_show_raw_extraction():
    banner("STEP 2 — Raw Extraction from Each Attachment")
    from app.core.doc_processor import DocProcessor
    dp = DocProcessor()

    files = sorted(glob.glob("data/attachments/*"), key=os.path.getmtime, reverse=True)
    if not files:
        warn("No attachments found in data/attachments/")
        return

    # Show only the 3 newest
    for path in files[:3]:
        fname = os.path.basename(path)
        ext   = os.path.splitext(fname)[1].upper()
        banner(f"  File: {fname}  ({ext})", YELLOW)

        try:
            records = dp.process(path)
            ok(f"Extractor returned {len(records)} record(s)")

            for i, rec in enumerate(records, 1):
                print(f"\n  {BOLD}── Raw Record {i} ──{RESET}")
                for k, v in rec.items():
                    val_str = str(v)[:120] + "..." if len(str(v)) > 120 else str(v)
                    colour  = GREEN if k in (
                        "Date","Net_Revenue","COGS","OpEx","BU_Name","Target_Revenue"
                    ) else GREY
                    print(f"    {colour}{k:<25}{RESET} {val_str}")
        except Exception as e:
            err(f"Extraction failed: {e}")

# ─────────────────────────────────────────────────────────────────────────────
#  STEP 3 — Show what the Pipeline produces after ETL + whitelist
# ─────────────────────────────────────────────────────────────────────────────
def step3_show_etl_output():
    banner("STEP 3 — ETL + Golden Schema Output (after whitelist)")
    import pandas as pd
    from app.core.doc_processor import DocProcessor
    from app.core.pipeline import FinancialPipeline

    files = sorted(glob.glob("data/attachments/*"), key=os.path.getmtime, reverse=True)
    if not files:
        warn("No attachments found in data/attachments/")
        return

    pipeline = FinancialPipeline()

    for path in files[:3]:
        fname = os.path.basename(path)
        banner(f"  ETL: {fname}", YELLOW)

        try:
            raw_data = pipeline.processor.process(path)
            if not raw_data:
                warn("Extractor returned no data")
                continue

            # Pre-process: text blobs → structured
            structured = []
            for rec in raw_data:
                raw_text = rec.get("Raw_PDF_Text") or rec.get("Raw_OCR_Text")
                if raw_text:
                    parsed = pipeline._parse_unstructured_text(raw_text, fname)
                    structured.append(parsed)
                    info(f"Text parsed → Net_Revenue={parsed.get('Net_Revenue',0)}, "
                         f"COGS={parsed.get('COGS',0)}, Date={parsed.get('Date','?')}")
                else:
                    structured.append(rec)

            if not structured:
                warn("No structured data after parsing")
                continue

            df = pd.DataFrame(structured)
            df = pipeline.refine_data(df)

            ok(f"ETL complete — {len(df)} row(s), {len(df.columns)} column(s) in whitelist")

            # Print as a nice table
            if not df.empty:
                print()
                # Header
                cols = list(df.columns)
                header = "  " + "  ".join(f"{c:<18}" for c in cols)
                print(f"{BOLD}{header}{RESET}")
                print("  " + "-" * min(len(header), 100))
                for _, row in df.iterrows():
                    line = "  " + "  ".join(
                        f"{str(row[c]):<18}" for c in cols
                    )
                    print(line)

        except Exception as e:
            err(f"ETL failed: {e}")
            import traceback; traceback.print_exc()

# ─────────────────────────────────────────────────────────────────────────────
#  STEP 4 — Show what's actually in the DB right now
# ─────────────────────────────────────────────────────────────────────────────
def step4_show_db():
    banner("STEP 4 — Current DB State (finops.db)")

    if not os.path.exists(DB_PATH):
        warn(f"Database not found at: {DB_PATH}")
        return

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    # List all tables
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall()]

    ok(f"Tables ({len(tables)}): {', '.join(tables)}")

    # Show last 5 rows from each _raw and _insights table
    for tbl in tables:
        if tbl.startswith("_") and tbl != "_bu_registry":
            continue
        if "_raw" not in tbl and "_insights" not in tbl and tbl != "_bu_registry":
            continue

        banner(f"  Table: {tbl}  (last 5 rows)", GREY)
        try:
            rows = conn.execute(
                f'SELECT * FROM "{tbl}" ORDER BY rowid DESC LIMIT 5'
            ).fetchall()

            if not rows:
                warn("  Empty table")
                continue

            cols = rows[0].keys()
            ok(f"{len(rows)} row(s) shown | Columns: {list(cols)}")
            print()

            # Header row
            show_cols = [c for c in cols if c not in (
                "AI_Summary", "Forecast_Explanation", "Feature_Importance",
                "Risk_Alert_Type", "Processing_Status", "OCR_Confidence"
            )]
            hdr = "  " + "  ".join(f"{c:<16}" for c in show_cols[:10])
            print(f"{BOLD}{hdr}{RESET}")
            print("  " + "-" * min(len(hdr), 110))

            for row in rows:
                line = "  " + "  ".join(
                    f"{str(row[c] or '')[:14]:<16}" for c in show_cols[:10]
                )
                print(line)
        except Exception as e:
            err(f"  Could not read {tbl}: {e}")

    conn.close()

# ─────────────────────────────────────────────────────────────────────────────
def main():
    print(f"\n{BOLD}{CYAN}{'=' * 65}")
    print("  FinOps Pipeline -- Full Diagnostic")
    print(f"  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'=' * 65}{RESET}")

    step1_poll_inbox()
    step2_show_raw_extraction()
    step3_show_etl_output()
    step4_show_db()

    banner("DONE ✔", GREEN)

if __name__ == "__main__":
    main()
