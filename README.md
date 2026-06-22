# AutoTrader Report Publisher

Anchors daily stock-selection reports immutably across **4 chains**:

| Layer | Chain | Method | Library |
|---|---|---|---|
| Storage | **Arweave** | Permanent file upload | `arweave-python-client` |
| EVM #1 | **Base** | Smart contract | `web3.py` |
| EVM #2 | **MOAC** | Smart contract / raw RPC | `web3.py` |
| Memo | **SWTC** | Payment + Memo field | `@swtc/lib` |

---

## Setup

### 1. Deploy the smart contract

Deploy `contracts/ReportRegistry.sol` on **Base** and **MOAC** using Remix, Hardhat, or Foundry. Record both contract addresses.

```bash
# With Foundry (recommended)
forge create contracts/ReportRegistry.sol:ReportRegistry \
  --rpc-url $BASE_RPC_URL \
  --private-key $EVM_PRIVATE_KEY
```

### 2. Configure environment

```bash
cp config/.env.example .env
# Fill in all values in .env
```

### 3. Install dependencies

```bash
# Python
pip install web3 arweave-python-client requests python-dotenv pandas

# Node.js (for SWTC)
npm install @swtc/lib dotenv minimist
```

### 4. Get an Arweave wallet

- Create one at https://arweave.app
- Export the JSON keyfile → save as `arweave-wallet.json`
- Fund with a small amount of AR (a few USD covers years of daily reports)

### 5. Run manually

```bash
python scripts/run_publisher.py \
  --pdf  reports/2026-06-21.pdf \
  --csv  reports/2026-06-21.csv \
  --date 2026-06-21
```

### 6. GitHub Actions

Add all `.env` values as **Repository Secrets** in GitHub Settings → Secrets.
The workflow in `.github/workflows/publish.yml` triggers automatically after your screener workflow completes.

---

## Output

Each run produces a `YYYY-MM-DD-full-manifest.json`:

```json
{
  "report_date":      "2026-06-21",
  "report_hash":      "sha256...",
  "universe_scanned": 847,
  "selected_count":   12,
  "top_picks":        ["NVDA", "MSFT", "ARM"],
  "arweave_cid":      "ar://abc123...",
  "base_tx":          "0xdef456...",
  "moac_tx":          "0xghi789...",
  "swtc_tx":          "ABC...XYZ",
  "published_at":     "2026-06-21T22:31:00Z"
}
```

---

## MOAC notes

If your MOAC node uses `mc_sendRawTransaction` instead of `eth_sendRawTransaction`, set:
```
MOAC_USE_RAW_RPC=true
```
This switches to the raw JSON-RPC path which uses MOAC's native `mc_` method prefix.

---

## SWTC notes

SWTC does not support smart contracts — data is anchored via the **Memo field** of a small self-payment (0.01 SWT). The full report metadata (date, hash, top picks, Arweave CID) is stored as JSON in the memo, which is permanently recorded on-chain.
