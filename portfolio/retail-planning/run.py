from pathlib import Path
import argparse
import hashlib
import json
import sqlite3
import urllib.request
from zipfile import ZipFile

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
DATA_URL = "https://archive.ics.uci.edu/static/public/352/online+retail.zip"
SHA256 = "f5385cbb54bbebf7196389109c6b0621faab0c304e3702548165e71c84aede8b"
BEGIN = "2010-12-06"
VALIDATION = "2011-09-12"
TEST = "2011-10-10"
END = "2011-12-05"
FORECASTS = ("last_week", "mean_4wk")
POLICIES = ("equal", "training_share", "recent_4wk_share")


def load_transactions(archive):
    if not archive.exists():
        archive.parent.mkdir(parents=True, exist_ok=True)
        partial = archive.with_suffix(".partial")
        urllib.request.urlretrieve(DATA_URL, partial)
        if hashlib.sha256(partial.read_bytes()).hexdigest() != SHA256:
            raise ValueError("下载内容的 SHA-256 与 UCI 原件不一致")
        partial.replace(archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
        raise ValueError("数据归档与 UCI 原件不一致")
    fields = ["InvoiceNo", "InvoiceDate", "Country", "StockCode", "Quantity", "UnitPrice"]
    with ZipFile(archive) as zipped, zipped.open("Online Retail.xlsx") as workbook:
        raw = pd.read_excel(workbook, usecols=fields, engine="openpyxl",
                           dtype={"StockCode": str, "InvoiceNo": str})
    raw_count = len(raw)
    pos = raw.loc[(raw.Quantity > 0) & (raw.UnitPrice > 0)
                  & raw.StockCode.str.fullmatch(r"[0-9]{5}[A-Za-z]*", na=False)
                  & ~raw.InvoiceNo.str.upper().str.startswith("C", na=False)
                  & ~raw.Country.isin(["United Kingdom", "Unspecified",
                                       "European Community"])].copy()
    week = pos.InvoiceDate.dt.to_period("W-SUN").dt.start_time
    pos["week"] = week.dt.strftime("%Y-%m-%d")
    pos["StockCode"] = pos.StockCode.str.upper()
    pos = pos.loc[(pos.week >= BEGIN) & (pos.week < END)]
    return pos[["InvoiceNo", "Country", "StockCode", "Quantity", "week"]], raw_count


def weekly_matrix(transactions):
    with sqlite3.connect(":memory:") as db:
        transactions.to_sql("sales", db, index=False)
        db.executescript((ROOT/"weekly.sql").read_text(encoding="utf-8")
                         .replace(":validation_start", "'" + VALIDATION + "'"))
        data = pd.read_sql_query("SELECT * FROM demand ORDER BY week, sku, market", db)
        markets = [r[0] for r in db.execute("SELECT market FROM markets ORDER BY market")]
        skus = [r[0] for r in db.execute("SELECT sku FROM products ORDER BY sku")]
    weeks = pd.date_range(BEGIN, END, freq="W-MON", inclusive="left").strftime("%Y-%m-%d")
    index = pd.MultiIndex.from_product([weeks, skus, markets], names=["week", "sku", "market"])
    units = data.set_index(["week","sku","market"]).units.reindex(index,fill_value=0)
    return weeks.tolist(), skus, markets, units.to_numpy(dtype=int).reshape(len(weeks),len(skus),len(markets))


def allocate(units, weights, fallback):
    """按权重分配整数件，余数由小数部分最大者优先领取，同分按市场名。"""
    allocation = np.zeros(weights.shape, dtype=int)
    for i, supply in enumerate(units):
        w = weights[i]
        if w.sum() == 0:
            w = fallback[i]
        if w.sum() == 0:
            w = np.ones(w.shape)
        quotas = supply * w / w.sum()
        base = np.floor(quotas).astype(int)
        remaining = int(supply - base.sum())
        order = np.argsort(-(quotas - base), kind="stable")
        base[order[:remaining]] += 1
        allocation[i] = base
    assert np.all(allocation >= 0) and np.array_equal(allocation.sum(axis=1), units)
    return allocation


def backtest(weeks, sales):
    first = weeks.index(VALIDATION)
    train_sales = sales[:first].sum(axis=0)
    forecast_rows, policy_rows = [], []
    for t in range(first, len(weeks)):
        week = weeks[t]
        split = "test" if week >= TEST else "validation"
        actual = sales[t]
        recent = sales[t-4:t].mean(axis=0)
        demand = int(actual.sum())
        for name, pred in zip(FORECASTS,(sales[t-1],recent)):
            forecast_rows.append(dict(split=split,week=week,method=name,units=demand,
                                      absolute_error=float(np.abs(pred-actual).sum())))
        for fraction in (0.6,0.8,1.0):
            supply = np.floor(recent.sum(axis=1)*fraction).astype(int)
            for name, weights in zip(POLICIES,(np.ones(recent.shape),train_sales,recent)):
                allotted = allocate(supply,weights,train_sales)
                served = int(np.minimum(allotted,actual).sum())
                policy_rows.append(dict(split=split,week=week,supply_ratio=fraction,policy=name,
                                        units=demand,supplied=int(supply.sum()),fulfilled=served,
                                        unfilled=demand-served,leftover=int(supply.sum())-served))
    return pd.DataFrame(forecast_rows),pd.DataFrame(policy_rows)


def main():
    parser = argparse.ArgumentParser(description="公开零售交易的周销量预测与有限分货回测")
    parser.add_argument("--archive", type=Path, default=Path.home()/".cache"/"retail-planning"/"online-retail.zip")
    args = parser.parse_args()
    transactions, raw_count = load_transactions(args.archive)
    weeks, skus, markets, sales = weekly_matrix(transactions)
    forecast, policies = backtest(weeks,sales)
    eligible = forecast.groupby(["split","method"])[["absolute_error","units"]].sum()
    eligible["wape"] = eligible.absolute_error / eligible.units
    policy = policies.groupby(["split","supply_ratio","policy"])[["units","supplied","fulfilled","unfilled","leftover"]].sum()
    policy["fill_rate"] = policy.fulfilled / policy.units
    chosen_forecast = eligible.loc["validation"].wape.idxmin()
    chosen_policy = policy.loc[("validation",0.8)].fill_rate.idxmax()
    test_forecast = eligible.loc["test"].reset_index()
    test_policies = policy.loc[("test",0.8)].reset_index()
    summary = dict(source_rows=raw_count, market_count=len(markets), markets=markets, sku_count=len(skus),
                   skus=skus, train_start=BEGIN, validation_start=VALIDATION,test_start=TEST,
                   last_test_week=weeks[-1], test_weeks=len(set(forecast[forecast.split=="test"].week)),
                   selected_forecast=str(chosen_forecast), selected_policy=str(chosen_policy),
                   test_forecast=test_forecast.to_dict("records"),test_policies=test_policies.to_dict("records"))
    out=ROOT/"results"
    out.mkdir(exist_ok=True)
    forecast.to_csv(out/"weekly_forecast.csv",index=False)
    policies.to_csv(out/"weekly_allocation.csv",index=False)
    eligible.to_csv(out/"forecast_summary.csv")
    policy.to_csv(out/"allocation_summary.csv")
    (out/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
