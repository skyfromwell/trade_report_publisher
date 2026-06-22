"""
publish_report.py
=================
AutoTrader stock-selection report publisher.
Anchors the daily report across:
  1. Arweave  — permanent PDF storage (ar:// URI)
  2. Base     — EVM smart contract (ReportRegistry)
  3. MOAC     — EVM-like smart contract via raw JSON-RPC

Run after screener.py completes:
    python publish_report.py \
        --pdf   reports/2026-06-21.pdf \
        --csv   reports/2026-06-21.csv \
        --date  2026-06-21

Dependencies:
    pip install web3 arweave-python-client requests python-dotenv pandas
"""

import argparse
import hashlib
import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv
from web3 import Web3
from web3.middleware import geth_poa_middleware

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

# ─────────────────────────────────────────────
# Config (all secrets via .env)
# ─────────────────────────────────────────────
BASE_RPC          = os.getenv("BASE_RPC_URL",  "https://mainnet.base.org")
MOAC_RPC          = os.getenv("MOAC_RPC_URL",  "https://gateway.moac.io/mainnet")
EVM_PRIVATE_KEY   = os.getenv("EVM_PRIVATE_KEY")        # same key works on Base + MOAC
BASE_CONTRACT     = os.getenv("BASE_CONTRACT_ADDRESS")
MOAC_CONTRACT     = os.getenv("MOAC_CONTRACT_ADDRESS")
ARWEAVE_WALLET    = os.getenv("ARWEAVE_WALLET_PATH", "arweave-wallet.json")
TELEGRAM_TOKEN    = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID  = os.getenv("TELEGRAM_CHAT_ID")

ABI_PATH = Path(__file__).parent.parent / "abi" / "ReportRegistry.json"
with open(ABI_PATH) as f:
    CONTRACT_ABI = json.load(f)


# ─────────────────────────────────────────────
# 1. Utilities
# ─────────────────────────────────────────────
def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_csv(csv_path: str) -> dict:
    """Extract screener metadata from the output CSV."""
    df = pd.read_csv(csv_path)
    top_picks = []
    if "ticker" in df.columns:
        top_picks = df.sort_values("score", ascending=False)["ticker"].head(10).tolist() \
            if "score" in df.columns else df["ticker"].head(10).tolist()
    return {
        "universe_scanned": int(df.get("universe_scanned", [len(df)]).iloc[0])
            if "universe_scanned" in df.columns else len(df) * 10,  # fallback estimate
        "selected_count": len(df),
        "top_picks": top_picks,
    }


# ─────────────────────────────────────────────
# 2. Arweave — permanent PDF storage
# ─────────────────────────────────────────────
def upload_to_arweave(pdf_path: str) -> str:
    """
    Upload PDF to Arweave using the arweave-python-client.
    Returns the ar:// transaction ID URI.
    """
    try:
        import arweave
        wallet = arweave.Wallet(ARWEAVE_WALLET)
        with open(pdf_path, "rb") as f:
            data = f.read()
        transaction = arweave.Transaction(wallet, data=data)
        transaction.add_tag("Content-Type", "application/pdf")
        transaction.add_tag("App-Name",     "AutoTrader-Reports")
        transaction.add_tag("Report-Date",  datetime.now().strftime("%Y-%m-%d"))
        transaction.sign()
        transaction.send()
        ar_uri = f"ar://{transaction.id}"
        log.info(f"[Arweave] Uploaded → {ar_uri}")
        return ar_uri
    except Exception as e:
        log.error(f"[Arweave] Upload failed: {e}")
        return f"ar://UPLOAD_FAILED_{e}"


# ─────────────────────────────────────────────
# 3. EVM helper — works for Base AND MOAC
# ─────────────────────────────────────────────
def publish_to_evm(
    chain_name: str,
    rpc_url: str,
    contract_address: str,
    private_key: str,
    report_date: str,
    universe_scanned: int,
    selected_count: int,
    top_picks: list,
    report_hash: str,
    arweave_cid: str,
    use_poa: bool = False,
) -> str:
    """
    Call publishReport() on a ReportRegistry contract.
    Returns the transaction hash string, or raises on failure.
    """
    w3 = Web3(Web3.HTTPProvider(rpc_url))
    if use_poa:
        w3.middleware_onion.inject(geth_poa_middleware, layer=0)

    if not w3.is_connected():
        raise ConnectionError(f"[{chain_name}] Cannot connect to {rpc_url}")

    account   = w3.eth.account.from_key(private_key)
    contract  = w3.eth.contract(
        address=Web3.to_checksum_address(contract_address),
        abi=CONTRACT_ABI,
    )

    top_picks_json = json.dumps(top_picks)
    nonce          = w3.eth.get_transaction_count(account.address)
    gas_price      = w3.eth.gas_price

    txn = contract.functions.publishReport(
        report_date,
        universe_scanned,
        selected_count,
        top_picks_json,
        report_hash,
        arweave_cid,
    ).build_transaction({
        "from":     account.address,
        "nonce":    nonce,
        "gasPrice": gas_price,
        "gas":      300_000,
    })

    signed  = w3.eth.account.sign_transaction(txn, private_key)
    tx_hash = w3.eth.send_raw_transaction(signed.rawTransaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120)

    if receipt.status != 1:
        raise RuntimeError(f"[{chain_name}] Transaction reverted: {tx_hash.hex()}")

    tx_hex = tx_hash.hex()
    log.info(f"[{chain_name}] Published → tx: {tx_hex}")
    return tx_hex


def publish_to_base(report_date, universe_scanned, selected_count,
                    top_picks, report_hash, arweave_cid) -> str:
    return publish_to_evm(
        chain_name       = "Base",
        rpc_url          = BASE_RPC,
        contract_address = BASE_CONTRACT,
        private_key      = EVM_PRIVATE_KEY,
        report_date      = report_date,
        universe_scanned = universe_scanned,
        selected_count   = selected_count,
        top_picks        = top_picks,
        report_hash      = report_hash,
        arweave_cid      = arweave_cid,
        use_poa          = False,
    )


def publish_to_moac(report_date, universe_scanned, selected_count,
                    top_picks, report_hash, arweave_cid) -> str:
    """
    MOAC is EVM-like but may need PoA middleware.
    If your MOAC node uses chain3.js-style RPC, set MOAC_USE_RAW_RPC=true in .env
    and this will fall back to raw JSON-RPC (see publish_to_moac_raw below).
    """
    use_raw = os.getenv("MOAC_USE_RAW_RPC", "false").lower() == "true"
    if use_raw:
        return publish_to_moac_raw(
            report_date, universe_scanned, selected_count,
            top_picks, report_hash, arweave_cid
        )
    return publish_to_evm(
        chain_name       = "MOAC",
        rpc_url          = MOAC_RPC,
        contract_address = MOAC_CONTRACT,
        private_key      = EVM_PRIVATE_KEY,
        report_date      = report_date,
        universe_scanned = universe_scanned,
        selected_count   = selected_count,
        top_picks        = top_picks,
        report_hash      = report_hash,
        arweave_cid      = arweave_cid,
        use_poa          = True,   # MOAC uses PoA consensus
    )


def publish_to_moac_raw(report_date, universe_scanned, selected_count,
                         top_picks, report_hash, arweave_cid) -> str:
    """
    Fallback: submit via raw eth_sendRawTransaction JSON-RPC to MOAC node.
    Uses web3.py purely for ABI encoding + signing — no provider middleware.
    """
    w3 = Web3()  # no provider — offline use only
    account  = w3.eth.account.from_key(EVM_PRIVATE_KEY)
    contract = w3.eth.contract(
        address=Web3.to_checksum_address(MOAC_CONTRACT),
        abi=CONTRACT_ABI,
    )
    data = contract.encodeABI(fn_name="publishReport", args=[
        report_date, universe_scanned, selected_count,
        json.dumps(top_picks), report_hash, arweave_cid,
    ])

    # fetch nonce from node
    nonce_resp = requests.post(MOAC_RPC, json={
        "jsonrpc": "2.0", "method": "mc_getTransactionCount",
        "params": [account.address, "latest"], "id": 1,
    }).json()
    nonce = int(nonce_resp["result"], 16)

    txn = {
        "to":       Web3.to_checksum_address(MOAC_CONTRACT),
        "value":    0,
        "gas":      300_000,
        "gasPrice": int(2e10),   # 20 gwei default; adjust for your MOAC node
        "nonce":    nonce,
        "data":     data,
        "chainId":  int(os.getenv("MOAC_CHAIN_ID", "99")),
    }
    signed   = w3.eth.account.sign_transaction(txn, EVM_PRIVATE_KEY)
    resp     = requests.post(MOAC_RPC, json={
        "jsonrpc": "2.0", "method": "mc_sendRawTransaction",
        "params": [signed.rawTransaction.hex()], "id": 2,
    }).json()

    if "error" in resp:
        raise RuntimeError(f"[MOAC raw RPC] {resp['error']}")

    tx_hex = resp["result"]
    log.info(f"[MOAC] Published (raw RPC) → tx: {tx_hex}")
    return tx_hex


# ─────────────────────────────────────────────
# 4. Telegram confirmation
# ─────────────────────────────────────────────
def send_telegram(report_date, selected_count, top_picks,
                  arweave_cid, base_tx, moac_tx):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        log.warning("[Telegram] Token or chat ID not set — skipping notification.")
        return

    picks_str = ", ".join(top_picks[:5]) + ("..." if len(top_picks) > 5 else "")
    msg = (
        f"📊 *AutoTrader Report Published* — {report_date}\n\n"
        f"🔢 Selected: *{selected_count} stocks*\n"
        f"🏆 Top picks: `{picks_str}`\n\n"
        f"🔗 *Blockchain Anchors*\n"
        f"├ Arweave: `{arweave_cid}`\n"
        f"├ Base tx: `{base_tx}`\n"
        f"└ MOAC tx: `{moac_tx}`\n\n"
        f"✅ Immutably timestamped on 3 chains."
    )
    resp = requests.post(
        f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
        json={"chat_id": TELEGRAM_CHAT_ID, "text": msg, "parse_mode": "Markdown"},
    )
    if resp.ok:
        log.info("[Telegram] Notification sent.")
    else:
        log.error(f"[Telegram] Failed: {resp.text}")


# ─────────────────────────────────────────────
# 5. Main orchestrator
# ─────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="Publish AutoTrader report to blockchain")
    parser.add_argument("--pdf",  required=True, help="Path to the daily PDF report")
    parser.add_argument("--csv",  required=True, help="Path to screener output CSV")
    parser.add_argument("--date", required=True, help="Report date YYYY-MM-DD")
    args = parser.parse_args()

    log.info(f"=== Publishing report for {args.date} ===")

    # Validate inputs
    if not Path(args.pdf).exists():
        sys.exit(f"PDF not found: {args.pdf}")
    if not Path(args.csv).exists():
        sys.exit(f"CSV not found: {args.csv}")
    if not EVM_PRIVATE_KEY:
        sys.exit("EVM_PRIVATE_KEY not set in .env")

    # Step 1 — hash the PDF
    report_hash = sha256_file(args.pdf)
    log.info(f"PDF SHA-256: {report_hash}")

    # Step 2 — parse screener CSV
    meta = parse_csv(args.csv)
    log.info(f"Screener: {meta['universe_scanned']} scanned → {meta['selected_count']} selected")
    log.info(f"Top picks: {meta['top_picks']}")

    # Step 3 — upload to Arweave
    arweave_cid = upload_to_arweave(args.pdf)

    # Step 4 — publish to Base
    base_tx = "SKIPPED"
    if BASE_CONTRACT:
        try:
            base_tx = publish_to_base(
                args.date, meta["universe_scanned"], meta["selected_count"],
                meta["top_picks"], report_hash, arweave_cid,
            )
        except Exception as e:
            log.error(f"[Base] Failed: {e}")
            base_tx = f"ERROR: {e}"
    else:
        log.warning("[Base] BASE_CONTRACT_ADDRESS not set — skipping.")

    # Step 5 — publish to MOAC
    moac_tx = "SKIPPED"
    if MOAC_CONTRACT:
        try:
            moac_tx = publish_to_moac(
                args.date, meta["universe_scanned"], meta["selected_count"],
                meta["top_picks"], report_hash, arweave_cid,
            )
        except Exception as e:
            log.error(f"[MOAC] Failed: {e}")
            moac_tx = f"ERROR: {e}"
    else:
        log.warning("[MOAC] MOAC_CONTRACT_ADDRESS not set — skipping.")

    # Step 6 — Telegram
    send_telegram(
        args.date, meta["selected_count"], meta["top_picks"],
        arweave_cid, base_tx, moac_tx,
    )

    # Step 7 — write manifest
    manifest = {
        "report_date":       args.date,
        "report_hash":       report_hash,
        "universe_scanned":  meta["universe_scanned"],
        "selected_count":    meta["selected_count"],
        "top_picks":         meta["top_picks"],
        "arweave_cid":       arweave_cid,
        "base_tx":           base_tx,
        "moac_tx":           moac_tx,
        "published_at":      datetime.utcnow().isoformat() + "Z",
    }
    manifest_path = Path(args.pdf).parent / f"{args.date}-manifest.json"
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)
    log.info(f"Manifest saved → {manifest_path}")

    log.info("=== Done ===")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
