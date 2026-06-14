#!/usr/bin/env python3

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import time
from pathlib import Path
from typing import Any

import akshare as ak
import os
import requests


APP_TOKEN = os.environ.get("BITABLE_APP_TOKEN", "")
OUTPUT_DIR = Path(os.environ.get("STOCK_DATA_OUTPUT_DIR", "output"))
PER_STOCK_DIR = OUTPUT_DIR / "per_stock"
TOP100_PATH = OUTPUT_DIR / "top100_current_market_cap.json"
STATE_PATH = OUTPUT_DIR / "daily_update_state.json"
INDUSTRY_FIELD_NAME = "所属行业"
EXTRA_WATCHLIST = [
    {"symbol": "601127", "name": "赛力斯"},
    {"symbol": "600436", "name": "片仔癀"},
    {"symbol": "601288", "name": "农业银行"},
    {"symbol": "002261", "name": "拓维信息"},
    {"symbol": "600584", "name": "长电科技"},
    {"symbol": "600418", "name": "江淮汽车"},
    {"symbol": "600522", "name": "中天科技"},
    {"symbol": "600886", "name": "国投电力"},
]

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


def log(message: str) -> None:
    print(message, flush=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Daily update for top100 A-share bitable")
    parser.add_argument("--date", help="Target trading date in YYYY-MM-DD, default: today")
    parser.add_argument("--dry-run", action="store_true", help="Run without writing Feishu tables")
    parser.add_argument("--limit", type=int, help="Only process the first N stocks for testing")
    parser.add_argument("--symbols", help="Only process specific symbols, comma-separated")
    parser.add_argument("--summary-table", default=os.environ.get("STOCK_DATA_SUMMARY_TABLE", "数据总表"), help="Bitable summary table name")
    return parser.parse_args()


def target_date_from_args(raw: str | None) -> dt.date:
    if raw:
        return dt.datetime.strptime(raw, "%Y-%m-%d").date()
    return dt.date.today()


def tenant_token() -> str:
    app_id = os.environ.get("FEISHU_APP_ID")
    app_secret = os.environ.get("FEISHU_APP_SECRET")
    if not app_id or not app_secret:
        raise RuntimeError("missing env: FEISHU_APP_ID and FEISHU_APP_SECRET")
    resp = requests.post(
        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        json={"app_id": app_id, "app_secret": app_secret},
        timeout=20,
    )
    resp.raise_for_status()
    body = resp.json()
    if body.get("code") != 0:
        raise RuntimeError(f"token error: {body}")
    return body["tenant_access_token"]


def headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {tenant_token()}", "Content-Type": "application/json"}


def feishu_get(url: str, hdrs: dict[str, str], params: dict[str, Any] | None = None) -> dict[str, Any]:
    resp = requests.get(url, headers=hdrs, params=params, timeout=30)
    resp.raise_for_status()
    body = resp.json()
    if body.get("code", 0) != 0:
        raise RuntimeError(f"GET failed: {body}")
    return body


def feishu_post(url: str, hdrs: dict[str, str], payload: dict[str, Any]) -> dict[str, Any]:
    resp = requests.post(url, headers=hdrs, json=payload, timeout=60)
    resp.raise_for_status()
    body = resp.json()
    if body.get("code", 0) != 0:
        raise RuntimeError(f"POST failed: {body}")
    return body


def feishu_put(url: str, hdrs: dict[str, str], payload: dict[str, Any]) -> dict[str, Any]:
    resp = requests.put(url, headers=hdrs, json=payload, timeout=60)
    resp.raise_for_status()
    body = resp.json()
    if body.get("code", 0) != 0:
        raise RuntimeError(f"PUT failed: {body}")
    return body


def list_tables(hdrs: dict[str, str]) -> list[dict[str, Any]]:
    if not APP_TOKEN:
        raise RuntimeError("missing env: BITABLE_APP_TOKEN")
    body = feishu_get(
        f"https://open.feishu.cn/open-apis/bitable/v1/apps/{APP_TOKEN}/tables",
        hdrs,
        {"page_size": 500},
    )
    return body["data"].get("items", [])


def list_fields(hdrs: dict[str, str], table_id: str) -> list[dict[str, Any]]:
    body = feishu_get(
        f"https://open.feishu.cn/open-apis/bitable/v1/apps/{APP_TOKEN}/tables/{table_id}/fields",
        hdrs,
        {"page_size": 500},
    )
    return body["data"].get("items", [])


def list_all_records(hdrs: dict[str, str], table_id: str) -> list[dict[str, Any]]:
    url = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{APP_TOKEN}/tables/{table_id}/records"
    page_token = ""
    items: list[dict[str, Any]] = []
    while True:
        params = {"page_size": 500}
        if page_token:
            params["page_token"] = page_token
        body = feishu_get(url, hdrs, params)
        data = body["data"]
        items.extend(data.get("items", []))
        if not data.get("has_more"):
            break
        page_token = data.get("page_token", "")
    return items


def create_table(hdrs: dict[str, str], table_name: str) -> str:
    body = feishu_post(
        f"https://open.feishu.cn/open-apis/bitable/v1/apps/{APP_TOKEN}/tables",
        hdrs,
        {"table": {"name": table_name}},
    )
    return body["data"]["table_id"]


def delete_records(hdrs: dict[str, str], table_id: str, record_ids: list[str]) -> None:
    if not record_ids:
        return
    url = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{APP_TOKEN}/tables/{table_id}/records/batch_delete"
    for i in range(0, len(record_ids), 500):
        feishu_post(url, hdrs, {"records": record_ids[i : i + 500]})
        time.sleep(0.2)


def batch_create_records(hdrs: dict[str, str], table_id: str, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    url = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{APP_TOKEN}/tables/{table_id}/records/batch_create"
    for i in range(0, len(rows), 500):
        feishu_post(url, hdrs, {"records": [{"fields": row} for row in rows[i : i + 500]]})
        time.sleep(0.2)


def load_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return {"company_last_date": {}, "summary_last_date": ""}
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def save_state(state: dict[str, Any]) -> None:
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def safe_table_name(symbol: str, name: str) -> str:
    return f"{symbol}_{re.sub(r'\\s+', '', name)}"


def resolve_summary_table_id(hdrs: dict[str, str], tables: list[dict[str, Any]], table_name: str) -> str:
    match = next((item for item in tables if item["name"] == table_name), None)
    if match:
        return match["table_id"]
    raise RuntimeError(f"summary table not found: {table_name}")


def ensure_company_table(hdrs: dict[str, str], tables: list[dict[str, Any]], symbol: str, name: str) -> str:
    expected = safe_table_name(symbol, name)
    direct = next((item for item in tables if item["name"] == expected), None)
    if direct:
        return direct["table_id"]

    fallback = next((item for item in tables if str(item["name"]).startswith(f"{symbol}_")), None)
    if fallback:
        return fallback["table_id"]

    table_id = create_table(hdrs, expected)
    time.sleep(0.5)

    fields = list_fields(hdrs, table_id)
    primary = next((field for field in fields if field.get("is_primary")), None)
    if primary:
        feishu_put(
            f"https://open.feishu.cn/open-apis/bitable/v1/apps/{APP_TOKEN}/tables/{table_id}/fields/{primary['field_id']}",
            hdrs,
            {"field_name": "股票代码", "type": 1},
        )
    default_records = list_all_records(hdrs, table_id)
    delete_records(hdrs, table_id, [item["record_id"] for item in default_records])

    existing_names = {item["field_name"] for item in list_fields(hdrs, table_id)}
    for field_name, field_type in [("公司名称", 1), ("日期", 5), ("股价", 2), ("市值", 2), (INDUSTRY_FIELD_NAME, 1)]:
        if field_name in existing_names:
            continue
        feishu_post(
            f"https://open.feishu.cn/open-apis/bitable/v1/apps/{APP_TOKEN}/tables/{table_id}/fields",
            hdrs,
            {"field_name": field_name, "type": field_type},
        )
        time.sleep(0.2)

    return table_id


def company_table_has_industry_field(hdrs: dict[str, str], table_id: str) -> bool:
    fields = list_fields(hdrs, table_id)
    return any(item["field_name"] == INDUSTRY_FIELD_NAME for item in fields)


def trading_calendar() -> list[dt.date]:
    cal = ak.tool_trade_date_hist_sina()
    return list(cal["trade_date"])


def is_trading_day(target: dt.date, cal: list[dt.date]) -> bool:
    return target in set(cal)


def is_first_trading_day_of_month(target: dt.date, cal: list[dt.date]) -> bool:
    month_days = [day for day in cal if day.year == target.year and day.month == target.month]
    return bool(month_days) and month_days[0] == target


def tx_market_symbol(symbol: str) -> str:
    return f"sh{symbol}" if symbol.startswith("6") else f"sz{symbol}"


def fetch_close_for_date(symbol: str, target: dt.date) -> float | None:
    year = target.year
    params = {
        "_var": f"kline_dayqfq{year}",
        "param": f"{tx_market_symbol(symbol)},day,{year}-01-01,{target.strftime('%Y-%m-%d')},640,qfq",
        "r": "0.8205512681390605",
    }
    resp = requests.get(
        "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get",
        params=params,
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=25,
    )
    resp.raise_for_status()
    text = resp.text
    payload = json.loads(text[text.find("={") + 1 :])
    data = payload["data"][tx_market_symbol(symbol)]
    key = "qfqday" if "qfqday" in data else "day"
    for row in data.get(key, []):
        if row[0] == target.strftime("%Y-%m-%d"):
            return float(row[2])
    return None


def fetch_market_cap_for_date(symbol: str, target: dt.date) -> float | None:
    df = ak.stock_zh_valuation_baidu(symbol=symbol, indicator="总市值", period="近一年")
    filtered = df[df["date"] <= target]
    if filtered.empty:
        return None
    latest = filtered.iloc[-1]
    if latest["date"] != target:
        log(f"[warn] {symbol} valuation latest date={latest['date']} target={target}")
    return float(latest["value"])


def load_top100() -> list[dict[str, Any]]:
    return json.loads(TOP100_PATH.read_text(encoding="utf-8"))


def load_update_universe() -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for item in load_top100():
        merged[str(item["symbol"])] = item
    for item in EXTRA_WATCHLIST:
        merged.setdefault(item["symbol"], item)
    return list(merged.values())


def read_company_csv(symbol: str) -> list[dict[str, Any]]:
    csv_path = PER_STOCK_DIR / f"{symbol}.csv"
    if not csv_path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with csv_path.open("r", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            rows.append(
                {
                    "股票代码": row["股票代码"],
                    "公司名称": row["公司名称"],
                    "日期": int(row["日期"]),
                    "股价": float(row["股价"]),
                    "市值": float(row["市值"]),
                }
            )
    return rows


def write_company_csv(symbol: str, rows: list[dict[str, Any]]) -> None:
    csv_path = PER_STOCK_DIR / f"{symbol}.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=["股票代码", "公司名称", "日期", "股价", "市值"])
        writer.writeheader()
        writer.writerows(rows)


def timestamp_ms(day: dt.date) -> int:
    return int(dt.datetime(day.year, day.month, day.day).timestamp() * 1000)


def main() -> int:
    args = parse_args()
    target = target_date_from_args(args.date)
    target_str = target.strftime("%Y-%m-%d")
    cal = trading_calendar()
    if not is_trading_day(target, cal):
        log(f"[skip] {target} is not a trading day")
        return 0

    first_trading = is_first_trading_day_of_month(target, cal)
    state = load_state()
    hdrs = headers()
    tables = list_tables(hdrs)
    summary_table_id = resolve_summary_table_id(hdrs, tables, args.summary_table)
    summary_keys: set[tuple[str, int]] = set()
    if first_trading and state.get("summary_last_date") != target_str:
        summary_records = list_all_records(hdrs, summary_table_id)
        summary_keys = {
            (str(item.get("fields", {}).get("股票代码")), int(item.get("fields", {}).get("日期")))
            for item in summary_records
            if item.get("fields", {}).get("股票代码") and item.get("fields", {}).get("日期")
        }

    target_ms = timestamp_ms(target)
    summary_new_rows: list[dict[str, Any]] = []
    processed = 0

    universe = load_update_universe()
    if args.symbols:
        wanted = {item.strip() for item in args.symbols.split(",") if item.strip()}
        universe = [item for item in universe if str(item["symbol"]) in wanted]
    if args.limit:
        universe = universe[: args.limit]

    for stock in universe:
        symbol = stock["symbol"]
        name = stock["name"]
        industry = SYMBOL_TO_INDUSTRY.get(symbol, "")
        close_price = fetch_close_for_date(symbol, target)
        market_cap = fetch_market_cap_for_date(symbol, target)
        if close_price is None or market_cap is None:
            log(f"[warn] skip {symbol} {name} missing close_or_cap")
            continue

        rows = read_company_csv(symbol)
        existing_dates = {int(item["日期"]) for item in rows}
        new_row = {
            "股票代码": symbol,
            "公司名称": name,
            "日期": target_ms,
            "股价": close_price,
            "市值": market_cap,
        }
        feishu_row = {
            **new_row,
            INDUSTRY_FIELD_NAME: industry,
        }
        if target_ms not in existing_dates:
            rows.append(new_row)
            rows.sort(key=lambda x: x["日期"])
            write_company_csv(symbol, rows)
            log(f"[local] appended {symbol} {target}")
        else:
            log(f"[local] exists {symbol} {target}")

        table_id = ensure_company_table(hdrs, tables, symbol, name)
        has_industry_field = company_table_has_industry_field(hdrs, table_id)
        company_last_date = state.get("company_last_date", {}).get(symbol, "")
        should_verify_remote = company_last_date != target_str and target_ms in existing_dates
        remote_has_target = False
        if should_verify_remote:
            table_records = list_all_records(hdrs, table_id)
            remote_has_target = any(int(item.get("fields", {}).get("日期")) == target_ms for item in table_records if item.get("fields", {}).get("日期"))

        if company_last_date != target_str and not remote_has_target:
            if not args.dry_run:
                batch_create_records(hdrs, table_id, [feishu_row if has_industry_field else new_row])
                state.setdefault("company_last_date", {})[symbol] = target_str
                save_state(state)
            log(f"[company] inserted {symbol} table={table_id}")
        else:
            log(f"[company] exists {symbol} table={table_id}")

        if first_trading and (symbol, target_ms) not in summary_keys:
            summary_new_rows.append(feishu_row)
        processed += 1

    if first_trading:
        if summary_new_rows:
            if not args.dry_run:
                batch_create_records(hdrs, summary_table_id, summary_new_rows)
                state["summary_last_date"] = target_str
                save_state(state)
            log(f"[summary] inserted {len(summary_new_rows)} monthly rows for {target}")
        else:
            log(f"[summary] no new monthly rows for {target}")
    else:
        log(f"[summary] {target} is not first trading day of month")

    log(f"[done] processed={processed} target={target} dry_run={args.dry_run}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
