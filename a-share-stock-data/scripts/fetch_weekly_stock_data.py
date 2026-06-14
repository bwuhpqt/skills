#!/usr/bin/env python3

from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch the last week of A-share historical data with AKShare.",
    )
    parser.add_argument(
        "--symbol",
        default="600519",
        help="A-share stock code, default: 600519",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=7,
        help="How many calendar days to look back, default: 7",
    )
    parser.add_argument(
        "--adjust",
        default="qfq",
        choices=["", "qfq", "hfq"],
        help="Price adjustment mode, default: qfq",
    )
    parser.add_argument(
        "--output",
        default="output",
        help="Directory for CSV output, default: ./output",
    )
    return parser.parse_args()


def date_range(days: int) -> tuple[str, str]:
    end = dt.date.today()
    start = end - dt.timedelta(days=days)
    return start.strftime("%Y%m%d"), end.strftime("%Y%m%d")


def dataframe_to_csv_rows(frame) -> tuple[list[str], list[list[str]]]:
    columns = [str(col) for col in frame.columns.tolist()]
    rows: list[list[str]] = []
    for row in frame.itertuples(index=False, name=None):
        rows.append(["" if value is None else str(value) for value in row])
    return columns, rows


def fetch_with_fallback(ak, symbol: str, start_date: str, end_date: str, adjust: str):
    try:
        frame = ak.stock_zh_a_hist(
            symbol=symbol,
            period="daily",
            start_date=start_date,
            end_date=end_date,
            adjust=adjust,
        )
        return frame, "eastmoney"
    except Exception as exc:
        market_symbol = f"sh{symbol}" if symbol.startswith("6") else f"sz{symbol}"
        frame = ak.stock_zh_a_hist_tx(
            symbol=market_symbol,
            start_date=start_date,
            end_date=end_date,
            adjust=adjust,
        )
        return frame, f"tencent_fallback_after_{type(exc).__name__}"


def main() -> int:
    args = parse_args()

    try:
        import akshare as ak
    except ImportError:
        print(
            "Missing dependency: akshare. Install with `python3 -m pip install akshare pandas`.",
            file=sys.stderr,
        )
        return 1

    start_date, end_date = date_range(args.days)
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{args.symbol}_{start_date}_{end_date}.csv"

    frame, source = fetch_with_fallback(
        ak=ak,
        symbol=args.symbol,
        start_date=start_date,
        end_date=end_date,
        adjust=args.adjust,
    )

    if frame.empty:
        print(
            f"No data returned for symbol={args.symbol} between {start_date} and {end_date}.",
            file=sys.stderr,
        )
        return 2

    columns, rows = dataframe_to_csv_rows(frame)
    with output_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        writer.writerows(rows)

    print(f"symbol={args.symbol}")
    print(f"start_date={start_date}")
    print(f"end_date={end_date}")
    print(f"source={source}")
    print(f"rows={len(rows)}")
    print(f"output={output_path}")
    print("preview:")
    preview_rows = rows[: min(5, len(rows))]
    print(",".join(columns))
    for row in preview_rows:
        print(",".join(row))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
