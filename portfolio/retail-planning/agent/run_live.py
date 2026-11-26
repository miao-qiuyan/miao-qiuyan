"""Ask a logged-in model for tool requests; execute only named domain tools locally."""
import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from review import tool, validate

DECISION_FIELDS = {"case_id": "string", "forecast": "integer", "allocated": "integer",
                   "reason": "string", "next_check": "string"}
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["action", "ids", "decisions"],
    "properties": {
        "action": {"type": "string", "enum": ["policy", "screen", "inspect", "finish"]},
        "ids": {"type": "array", "items": {"type": "string"}},
        "decisions": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": list(DECISION_FIELDS),
            "properties": {k: {"type": typ} for k, typ in DECISION_FIELDS.items()},
        }},
    },
}
TASK = """你是零售分货复核助理。你可以向下述业务工具提出请求，宿主程序会执行并回传结果。
你只需输出 JSON，请勿运行 shell 或读取文件。依次查阅 policy（规则）、screen（待核实记录编号），
然后 inspect（ids 取 screen 返回的所有编号），拿到明细后 finish（填写 decisions 数组）。
未用到的 ids 或 decisions 填 []。reason 原样使用规则代码，保留 forecast 和 allocated 件数；
next_check 写一条给计划员的具体中文核查建议。库存、补货时间和异常根因均需核实。
已完成的工具调用及真实返回如下：\n"""


def request(executable, cwd, calls):
    prompt = TASK + json.dumps(calls, ensure_ascii=False)
    out = cwd / "decision.json"
    if out.exists():
        out.unlink()
    cmd = [executable, "exec", "--ephemeral", "--skip-git-repo-check", "--ignore-user-config",
           "--sandbox", "read-only", "--output-schema", str(cwd / "schema.json"),
           "-o", str(out), "-"]
    event = subprocess.run(cmd, input=prompt, cwd=cwd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
    if event.returncode or not out.exists():
        raise RuntimeError("模型没有返回有效输出，请检查 CLI 登录与网络。")
    return json.loads(out.read_text(encoding="utf-8-sig"))


def run(destination):
    executable = shutil.which("codex.cmd" if os.name == "nt" else "codex")
    if not executable:
        raise SystemExit("需要可用的 Codex CLI。无模型环境可运行 review.py replay。")
    calls = []
    with tempfile.TemporaryDirectory(prefix="retail-review-") as scratch:
        cwd = Path(scratch)
        (cwd / "schema.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
        for expected in ("policy", "screen", "inspect", "finish"):
            turn = request(executable, cwd, calls)
            action = turn["action"]
            if action != expected:
                raise ValueError(f"工具请求不符合当前阶段: {action}, 预期 {expected}")
            if action == "finish":
                decisions = turn["decisions"]
                break
            ids = turn["ids"]
            if action == "inspect" and ids != calls[-1]["result"]["flagged_ids"]:
                raise ValueError("请求的编号与筛查结果不符")
            call = {"action": action, "result": tool(action, ids)}
            if ids:
                call["ids"] = ids
            calls.append(call)
    trace = {"mode": "live_codex_cli", "dataset": "合成的门店周分货样例",
             "calls": calls, "decisions": decisions}
    summary = validate(trace)
    with destination.open("x", encoding="utf-8") as report:
        json.dump(trace, report, ensure_ascii=False, indent=2)
        report.write("\n")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path, help="新建的 JSON 轨迹文件名")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("输出文件已存在，请换用新文件名")
    run(args.output)
