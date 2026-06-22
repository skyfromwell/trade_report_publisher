#!/usr/bin/env python3
"""
run_publisher.py
================
Master orchestrator — calls publish_report.py (Arweave + Base + MOAC)
then publish_swtc.js (SWTC/Jingtum) and assembles the final Telegram message.

This is the single entry point for your GitHub Actions workflow.

Usage:
    python run_publisher.py --pdf reports/2026-06-21.pdf \
                            --csv reports/2026-06-21.csv \
                            --date 2026-06-21
"""

import argparse
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

SCRIPTS_DIR      = Path(__file__).parent
TELEGRAM_TOKEN   = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")


def run_python_publisher(pdf, csv, date) -> dict:
    """Run publish_report.py and capture its JSON manifest output."""
    log.info("Running EVM + Arweave publisher...")
    result = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "publish_report.py"),
         "--pdf", pdf, "--csv", csv, "--date", date],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        log.error(f"publish_report.py stderr:\n{result.stderr}")
    # Last line of stdout is the JSON manifest
    lines = [l.strip() for l in result.stdout.strip().splitlines() if l.strip()]
    for line in reversed(lines):
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue
    log.error("Could not parse manifest from publish_report.py output.")
    return {}


def run_swtc_publisher(date, report_hash, arweave_cid, top_picks, selected_count) -> str:
    """Run publish_swtc.js and return the SWTC tx hash."""
    swtc_address = os.getenv("SWTC_ADDRESS")
    if not swtc_address:
        log.warning("[SWTC] SWTC_ADDRESS not set — skipping.")
        return "SKIPPED"

    log.info("Running SWTC publisher...")
    stocks_json = json.dumps(top_picks[:5])  # keep memo compact
    result = subprocess.run(
        ["node", str(SCRIPTS_DIR / "publish_swtc.js"),
         "--date", date,
         "--hash", report_hash,
         "--arweave", arweave_cid,
         "--stocks", stocks_json,
         "--count", str(selected_count)],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        log.error(f"publish_swtc.js stderr:\n{result.stderr}")
        return f"ERROR: {result.stderr.strip()[:100]}"

    lines = [l.strip() for l in result.stdout.strip().splitlines() if l.strip()]
    for line in reversed(lines):
        try:
            data = json.loads(line)
            return data.get("swtc_tx", "unknown")
        except json.JSONDecodeError:
            continue
    return "ERROR: no JSON output"


def send_final_telegram(manifest: dict, swtc_tx: str):
    """Send the unified 4-chain confirmation to Telegram."""
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        log.warning("[Telegram] Not configured — skipping.")
        return

    date          = manifest.get("report_date", "unknown")
    selected      = manifest.get("selected_count", 0)
    picks         = manifest.get("top_picks", [])
    arweave_cid   = manifest.get("arweave_cid", "N/A")
    base_tx       = manifest.get("base_tx", "N/A")
    moac_tx       = manifest.get("moac_tx", "N/A")
    report_hash   = manifest.get("report_hash", "N/A")

    picks_str = ", ".join(picks[:5]) + ("..." if len(picks) > 5 else "")
    short_hash = report_hash[:16] + "..." if len(report_hash) > 16 else report_hash

    msg = (
        f"📊 *AutoTrader Daily Report — {date}*\n\n"
        f"🔢 Stocks selected: *{selected}*\n"
        f"🏆 Top picks: `{picks_str}`\n"
        f"🔏 Report hash: `{short_hash}`\n\n"
        f"🌐 *4-Chain Anchors*\n"
        f"├ 🗄 Arweave: `{arweave_cid}`\n"
        f"├ 🔵 Base: `{base_tx[:20]}...`\n"
        f"├ ⛓ MOAC: `{moac_tx[:20]}...`\n"
        f"└ 🌊 SWTC: `{swtc_tx[:20] if len(swtc_tx) > 20 else swtc_tx}`\n\n"
        f"✅ Immutable. Verifiable. On-chain forever."
    )

    resp = requests.post(
        f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
        json={"chat_id": TELEGRAM_CHAT_ID, "text": msg, "parse_mode": "Markdown"},
    )
    if resp.ok:
        log.info("[Telegram] Final notification sent.")
    else:
        log.error(f"[Telegram] Failed: {resp.text}")


def main():
    parser = argparse.ArgumentParser(description="AutoTrader report publisher — all chains")
    parser.add_argument("--pdf",  required=True)
    parser.add_argument("--csv",  required=True)
    parser.add_argument("--date", required=True)
    args = parser.parse_args()

    log.info(f"=== AutoTrader Report Publisher — {args.date} ===")

    # Step 1: EVM chains + Arweave
    manifest = run_python_publisher(args.pdf, args.csv, args.date)
    if not manifest:
        log.error("EVM publisher returned no manifest — aborting.")
        sys.exit(1)

    # Step 2: SWTC
    swtc_tx = run_swtc_publisher(
        date           = args.date,
        report_hash    = manifest.get("report_hash", ""),
        arweave_cid    = manifest.get("arweave_cid", ""),
        top_picks      = manifest.get("top_picks", []),
        selected_count = manifest.get("selected_count", 0),
    )
    manifest["swtc_tx"] = swtc_tx

    # Step 3: Final Telegram with all 4 anchors
    send_final_telegram(manifest, swtc_tx)

    # Step 4: Save full manifest
    manifest_path = Path(args.pdf).parent / f"{args.date}-full-manifest.json"
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)
    log.info(f"Full manifest → {manifest_path}")

    print(json.dumps(manifest, indent=2))
    log.info("=== All done ===")


if __name__ == "__main__":
    main()
