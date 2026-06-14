---
name: a-share-stock-data
description: Fetch and maintain China A-share stock data using AKShare, Eastmoney, Tencent Finance, and optional Feishu Bitable sync. Use when the user asks for A-share/A股 stock prices, historical daily prices, current market capitalization, market-cap top lists, stock CSV exports, or writing stock data into Feishu/Lark Bitable.
---

# A-Share Stock Data

Use the bundled scripts for deterministic stock data workflows. Prefer running scripts from the skill directory so relative output paths stay contained.

## Setup

Create a virtual environment when dependencies are missing:

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install akshare pandas requests
```

Use a local output directory unless the user specifies another path:

```bash
mkdir -p output
```

## Fetch Recent Data

Use `scripts/fetch_weekly_stock_data.py` for quick validation or one stock:

```bash
python3 scripts/fetch_weekly_stock_data.py --symbol 600519 --days 7 --output output
```

It uses `ak.stock_zh_a_hist` first and falls back to Tencent's AKShare endpoint.

## Import Market-Cap Top A-Shares To Bitable

Use `scripts/import_top100_a_share_to_bitable.py` when the user asks for A-share market-cap top lists, multi-year price history, CSV export, or Feishu Bitable insertion.

Required environment variables for Bitable writes:

```bash
export FEISHU_APP_ID=cli_xxx
export FEISHU_APP_SECRET=xxx
export BITABLE_APP_TOKEN=app_token
export BITABLE_TABLE_ID=table_id
```

Run:

```bash
python3 scripts/import_top100_a_share_to_bitable.py --limit 100 --years 10 --output-dir output
```

The script writes per-stock CSV files under `output/per_stock/`, a top-list JSON cache, and a merged CSV before inserting missing rows into Bitable.

## Daily Update

Use `scripts/daily_update_top100.py` when maintaining an existing Bitable app with a summary table and per-company tables.

Required environment variables:

```bash
export FEISHU_APP_ID=cli_xxx
export FEISHU_APP_SECRET=xxx
export BITABLE_APP_TOKEN=app_token
```

Optional configuration:

```bash
export STOCK_DATA_OUTPUT_DIR=output
export STOCK_DATA_SUMMARY_TABLE="数据总表"
```

Run a dry run first:

```bash
python3 scripts/daily_update_top100.py --date 2026-06-14 --dry-run
```

Then run without `--dry-run` to write Bitable records.

## Notes

- Treat market-cap values from different providers carefully. Historical rows may use current market cap unless the script fetches a dated valuation.
- Do not commit generated `output/`, `.venv/`, `logs/`, or credential files.
- For Feishu/Lark operations, verify the target Bitable app and table IDs with the user before writing.
