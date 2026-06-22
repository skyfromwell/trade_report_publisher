#!/usr/bin/env node
/**
 * publish_swtc.js
 * ===============
 * Anchors an AutoTrader report hash onto the SWTC (Jingtum) blockchain
 * via a self-payment with the report data embedded in the Memo field.
 *
 * SWTC does not support EVM smart contracts — Memos are the standard
 * pattern for on-chain data anchoring on this chain.
 *
 * Usage:
 *   node publish_swtc.js \
 *     --date 2026-06-21 \
 *     --hash <sha256> \
 *     --arweave ar://... \
 *     --stocks '["NVDA","MSFT"]' \
 *     --count 12
 *
 * Install:
 *   npm install @swtc/lib dotenv minimist
 */

require("dotenv").config();
const minimist = require("minimist");
const { Remote } = require("@swtc/lib");

const SWTC_SERVER   = process.env.SWTC_SERVER   || "ws://ts5.jingtum.com:5020";
const SWTC_ADDRESS  = process.env.SWTC_ADDRESS;   // your j... address
const SWTC_SECRET   = process.env.SWTC_SECRET;    // your s... secret

async function publishToSwtc({ date, hash, arweave, stocks, count }) {
  if (!SWTC_ADDRESS || !SWTC_SECRET) {
    throw new Error("SWTC_ADDRESS and SWTC_SECRET must be set in .env");
  }

  const memo = JSON.stringify({
    app:     "AutoTrader",
    type:    "StockReport",
    date,
    count:   parseInt(count),
    stocks:  typeof stocks === "string" ? JSON.parse(stocks) : stocks,
    hash,
    arweave,
  });

  const remote = new Remote({ server: SWTC_SERVER });

  await remote.connectPromise();
  console.log(`[SWTC] Connected to ${SWTC_SERVER}`);

  try {
    const result = await remote
      .buildPaymentTx({
        source:      SWTC_ADDRESS,
        to:          SWTC_ADDRESS,   // self-payment — standard memo anchoring pattern
        amount: {
          value:    "0.01",
          currency: "SWT",
          issuer:   "",
        },
      })
      .submitPromise(SWTC_SECRET, memo);

    if (result.engine_result !== "tesSUCCESS") {
      throw new Error(`SWTC transaction failed: ${result.engine_result} — ${result.engine_result_message}`);
    }

    const txHash = result.tx_json?.hash || result.hash || "unknown";
    console.log(`[SWTC] Published → tx: ${txHash}`);
    return txHash;

  } finally {
    remote.disconnect();
  }
}

async function main() {
  const argv = minimist(process.argv.slice(2));
  const { date, hash, arweave, stocks, count } = argv;

  if (!date || !hash) {
    console.error("Usage: node publish_swtc.js --date YYYY-MM-DD --hash <sha256> [--arweave ar://...] [--stocks '[...]'] [--count N]");
    process.exit(1);
  }

  try {
    const txHash = await publishToSwtc({ date, hash, arweave: arweave || "", stocks: stocks || "[]", count: count || 0 });
    // Output JSON so Python can capture it
    console.log(JSON.stringify({ swtc_tx: txHash, date, success: true }));
  } catch (err) {
    console.error(`[SWTC] Error: ${err.message}`);
    console.log(JSON.stringify({ swtc_tx: `ERROR: ${err.message}`, date, success: false }));
    process.exit(1);
  }
}

main();
