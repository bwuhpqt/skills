#!/usr/bin/env python3

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Any

import requests


TOP100_URL = (
    "https://82.push2.eastmoney.com/api/qt/clist/get"
    "?pn=1&pz=100&po=1&np=1&ut=bd1d9ddb04089700cf9c27f6f7426281"
    "&fltt=2&invt=2&fid=f20"
    "&fs=m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048"
    "&fields=f12,f14,f2,f20"
)
TENCENT_URL = "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get"
INDUSTRY_FIELD_NAME = "所属行业"

CATEGORIES = {
    "银行股": ["601398", "601939", "601288", "601988", "600036", "601658", "601328", "601998", "601166", "600000", "000001", "002142", "600919", "601818"],
    "医药股": ["688235", "600276", "603259", "300760", "600436"],
    "保险股": ["601318", "601628", "601601", "601319", "601336"],
    "券商金融科技": ["600030", "601211", "300059", "300033"],
    "半导体芯片": ["688981", "688256", "688041", "002371", "688820", "688795", "688008", "301666", "688802", "688012", "603986", "688347", "301308", "600584"],
    "通信运营": ["600941", "601728", "000063"],
    "通信电子": ["601138", "300308", "300502", "002475", "002384", "300476", "300394", "601869", "002415", "002916", "600183", "002938", "002463", "300433", "600487", "600522"],
    "白酒食品": ["600519", "000858", "603288", "600887"],
    "石油石化": ["601857", "600938", "600028"],
    "煤炭电力公用": ["601088", "600900", "600930", "003816", "601225", "601898", "600188", "601985", "600025", "600406", "600886"],
    "有色化工材料": ["601899", "603993", "002379", "600309", "600989", "600111", "601600", "000792"],
    "汽车新能源": ["300750", "002594", "300274", "002050", "601127", "600418"],
    "高端制造": ["600150", "000338", "300124", "600031", "302132"],
    "家电股": ["000333", "000651", "600690"],
    "交通物流": ["601816", "601919", "002352"],
    "农业畜牧": ["002714"],
    "基建工程": ["601668"],
    "科技": ["002261"],
}
SYMBOL_TO_INDUSTRY = {
    symbol: industry for industry, symbols in CATEGORIES.items() for symbol in symbols
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Import top 100 A-share stocks into Feishu Bitable")
    parser.add_argument("--years", type=int, default=10, help="How many years of history to fetch")
    parser.add_argument("--limit", type=int, default=100, help="How many stocks from the top list to process")
    parser.add_argument("--sleep", type=float, default=0.6, help="Sleep seconds between yearly requests")
    parser.add_argument(
        "--output-dir",
        default=os.environ.get("STOCK_DATA_OUTPUT_DIR", "output"),
        help="Directory for intermediate files",
    )
    return parser.parse_args()


def require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"missing env: {name}")
    return value


def request_json(url: str, *, headers: dict[str, str] | None = None, retries: int = 5) -> dict[str, Any]:
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            resp = requests.get(url, headers=headers, timeout=25)
            resp.raise_for_status()
            return resp.json()
        except Exception as err:  # noqa: BLE001
            last_err = err
            time.sleep(min(1.5 * (attempt + 1), 5))
    raise RuntimeError(f"request failed after retries: {last_err}")


def fetch_top100(cache_path: Path | None = None) -> list[dict[str, Any]]:
    if cache_path and cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    data = request_json(
        TOP100_URL,
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/center/gridlist.html"},
    )
    rows = data.get("data", {}).get("diff", [])
    result = []
    for idx, row in enumerate(rows, 1):
        result.append(
            {
                "rank": idx,
                "symbol": str(row["f12"]),
                "name": str(row["f14"]),
                "latest_price": float(row["f2"]),
                "market_cap": float(row["f20"]),
            }
        )
    return result


def tx_market_symbol(symbol: str) -> str:
    return f"sh{symbol}" if symbol.startswith("6") else f"sz{symbol}"


def year_windows(years: int) -> list[tuple[str, str]]:
    today = dt.date.today()
    start_year = today.year - years + 1
    windows = []
    for year in range(start_year, today.year + 1):
        start = dt.date(year, 1, 1)
        end = dt.date(year, 12, 31)
        if year == today.year:
            end = today
        windows.append((start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")))
    return windows


def fetch_history_one_year(symbol: str, start_date: str, end_date: str) -> list[dict[str, Any]]:
    params = {
        "_var": f"kline_dayqfq{start_date[:4]}",
        "param": f"{tx_market_symbol(symbol)},day,{start_date},{end_date},640,qfq",
        "r": "0.8205512681390605",
    }
    last_err: Exception | None = None
    for attempt in range(5):
        try:
            resp = requests.get(TENCENT_URL, params=params, timeout=25, headers={"User-Agent": "Mozilla/5.0"})
            resp.raise_for_status()
            text = resp.text
            payload = json.loads(text[text.find("={") + 1 :])
            data = payload["data"][tx_market_symbol(symbol)]
            key = "qfqday" if "qfqday" in data else "day"
            rows = data.get(key, [])
            result = []
            start_bound = dt.datetime.strptime(start_date, "%Y-%m-%d").date()
            end_bound = dt.datetime.strptime(end_date, "%Y-%m-%d").date()
            for row in rows:
                row_date = dt.datetime.strptime(row[0], "%Y-%m-%d").date()
                if row_date < start_bound or row_date > end_bound:
                    continue
                result.append(
                    {
                        "date": row[0],
                        "open": float(row[1]),
                        "close": float(row[2]),
                        "high": float(row[3]),
                        "low": float(row[4]),
                        "amount": float(row[5]),
                    }
                )
            return result
        except Exception as err:  # noqa: BLE001
            last_err = err
            time.sleep(min(1.2 * (attempt + 1), 4))
    raise RuntimeError(f"history fetch failed for {symbol} {start_date}-{end_date}: {last_err}")


def load_existing_keys(app_token: str, table_id: str, headers: dict[str, str]) -> tuple[set[tuple[str, int]], list[str]]:
    keys: set[tuple[str, int]] = set()
    record_ids: list[str] = []
    page_token = ""
    while True:
        params = {"page_size": 500}
        if page_token:
            params["page_token"] = page_token
        resp = requests.get(
            f"https://open.feishu.cn/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/records",
            headers=headers,
            params=params,
            timeout=25,
        )
        resp.raise_for_status()
        data = resp.json()["data"]
        for item in data.get("items", []):
            record_ids.append(item["record_id"])
            fields = item.get("fields", {})
            symbol = fields.get("股票代码")
            date_value = fields.get("日期")
            if symbol and date_value:
                keys.add((str(symbol), int(date_value)))
        if not data.get("has_more"):
            break
        page_token = data.get("page_token", "")
    return keys, record_ids


def batch_create_records(app_token: str, table_id: str, headers: dict[str, str], records: list[dict[str, Any]]) -> None:
    url = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/records/batch_create"
    for i in range(0, len(records), 500):
        batch = records[i : i + 500]
        payload = {"records": [{"fields": record} for record in batch]}
        for attempt in range(5):
            resp = requests.post(url, headers=headers, json=payload, timeout=30)
            if resp.status_code == 429:
                time.sleep(min(2 * (attempt + 1), 10))
                continue
            resp.raise_for_status()
            body = resp.json()
            if body.get("code", 0) != 0:
                raise RuntimeError(f"batch create failed: {body}")
            break
        time.sleep(0.5)


def to_date_millis(date_str: str) -> int:
    d = dt.datetime.strptime(date_str, "%Y-%m-%d").date()
    return int(dt.datetime(d.year, d.month, d.day).timestamp() * 1000)


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def save_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def get_tenant_access_token(app_id: str, app_secret: str) -> str:
    resp = requests.post(
        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        json={"app_id": app_id, "app_secret": app_secret},
        timeout=20,
    )
    resp.raise_for_status()
    body = resp.json()
    if body.get("code") != 0:
        raise RuntimeError(f"token failed: {body}")
    return body["tenant_access_token"]


def main() -> int:
    args = parse_args()
    output_dir = Path(args.output_dir)

    app_id = require_env("FEISHU_APP_ID")
    app_secret = require_env("FEISHU_APP_SECRET")
    app_token = require_env("BITABLE_APP_TOKEN")
    table_id = require_env("BITABLE_TABLE_ID")

    top100_cache = output_dir / "top100_current_market_cap.json"
    top100 = fetch_top100(cache_path=top100_cache)[: args.limit]
    save_json(top100_cache, top100)
    print(f"[stage1] top list ready: {len(top100)}", flush=True)
    print(f"[stage1] top3: {top100[:3]}", flush=True)

    windows = year_windows(args.years)
    all_rows: list[dict[str, Any]] = []
    for idx, stock in enumerate(top100, 1):
        symbol = stock["symbol"]
        name = stock["name"]
        market_cap = stock["market_cap"]
        industry = SYMBOL_TO_INDUSTRY.get(symbol, "")
        stock_rows: list[dict[str, Any]] = []
        print(f"[stage2] {idx}/{len(top100)} {symbol} {name} start", flush=True)
        for start_date, end_date in windows:
            year_rows = fetch_history_one_year(symbol, start_date, end_date)
            for row in year_rows:
                stock_rows.append(
                    {
                        "股票代码": symbol,
                        "公司名称": name,
                        "日期": to_date_millis(row["date"]),
                        "股价": row["close"],
                        "市值": market_cap,
                        INDUSTRY_FIELD_NAME: industry,
                    }
                )
            print(f"[stage2] {symbol} {start_date[:4]} rows={len(year_rows)}", flush=True)
            time.sleep(args.sleep)
        dedup = {(r["股票代码"], r["日期"]): r for r in stock_rows}
        stock_rows = sorted(dedup.values(), key=lambda x: (x["股票代码"], x["日期"]))
        save_csv(output_dir / "per_stock" / f"{symbol}.csv", stock_rows)
        all_rows.extend(stock_rows)
        print(f"[stage2] {symbol} done total_rows={len(stock_rows)}", flush=True)

    save_csv(output_dir / "top100_last10y_prices.csv", all_rows)
    print(f"[stage2] all history rows={len(all_rows)}", flush=True)

    token = get_tenant_access_token(app_id, app_secret)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    existing_keys, _ = load_existing_keys(app_token, table_id, headers)
    pending = [row for row in all_rows if (row["股票代码"], row["日期"]) not in existing_keys]
    print(f"[stage3] existing_keys={len(existing_keys)} pending_insert={len(pending)}", flush=True)
    batch_create_records(app_token, table_id, headers, pending)
    print(f"[stage3] inserted={len(pending)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
