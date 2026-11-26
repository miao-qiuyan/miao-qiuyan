"""Tool surface for a synthetic retail allocation review. Python 3.9+."""
import argparse
import csv
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
POLICY = {
    "min_forecast": 20,
    "min_coverage_pct": 70,
    "rules": {
        "LOW_COVERAGE": "预测量至少 20 件且分货量低于预测量的 70%，复核短缺。",
        "ZERO_FORECAST": "预测量为 0 且分货量大于 0，复核分货依据。",
    },
    "unit": "件/店/SKU/周",
}


def rows():
    with (BASE / "sample.csv").open(encoding="utf-8-sig", newline="") as source:
        records = list(csv.DictReader(source))
    assert len({r["case_id"] for r in records}) == len(records)
    for r in records:
        for field in ("forecast", "allocated"):
            r[field] = int(r[field])
            assert r[field] >= 0
    return records


def reason(row):
    demand, allocation = row["forecast"], row["allocated"]
    if demand == 0 and allocation > 0:
        return "ZERO_FORECAST"
    if demand >= POLICY["min_forecast"] and allocation * 100 < demand * POLICY["min_coverage_pct"]:
        return "LOW_COVERAGE"
    return None


def tool(action, ids=()):
    if action == "policy":
        return POLICY
    data = rows()
    if action == "screen":
        return {"scanned": len(data), "flagged_ids": [r["case_id"] for r in data if reason(r)]}
    if action != "inspect":
        raise ValueError(action)
    by_id = {r["case_id"]: r for r in data}
    return [dict(by_id[key], reason=reason(by_id[key])) for key in ids]


def validate(trace):
    calls = trace["calls"]
    if [c["action"] for c in calls] != ["policy", "screen", "inspect"]:
        raise ValueError("工具顺序应为 policy、screen、inspect")
    for call in calls:
        if tool(call["action"], call.get("ids", [])) != call["result"]:
            raise ValueError(f"工具结果与回放不一致: {call['action']}")
    expected = set(tool("screen")["flagged_ids"])
    details = {r["case_id"]: r for r in calls[-1]["result"]}
    decisions = trace["decisions"]
    if set(details) != expected or {d["case_id"] for d in decisions} != expected or len(decisions) != len(expected):
        raise ValueError("复核清单遗漏、重复或包含未触发项")
    for d in decisions:
        row = details[d["case_id"]]
        if any(d[k] != row[k] for k in ("forecast", "allocated", "reason")):
            raise ValueError(f"指标或规则错误: {d['case_id']}")
        if not d["next_check"].strip():
            raise ValueError("缺少人工下一步")
    return {"scanned": len(rows()), "review_count": len(decisions), "result": "与当前输入、规则一致"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["policy", "screen", "inspect", "replay"])
    parser.add_argument("args", nargs="*")
    options = parser.parse_args()
    if options.action == "replay":
        path = Path(options.args[0]) if options.args else BASE / "example_trace.json"
        result = validate(json.loads(path.read_text(encoding="utf-8-sig")))
    elif options.action == "inspect" and not options.args:
        parser.error("inspect 需要工单编号")
    else:
        result = tool(options.action, options.args)
    # ASCII escaping keeps PowerShell and POSIX tool stdout equivalent.
    print(json.dumps(result, ensure_ascii=True))
