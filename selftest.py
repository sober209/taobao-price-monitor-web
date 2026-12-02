"""本地自检：不依赖 Streamlit、不联网，直接跑分析内核。

用法：python selftest.py
它同时是「面试可展示的 25 条自动化测试」之外的第二套检查，
专门盯决策资格漏斗的四个坑：方向、去重、时间窗、可比性。
"""

from __future__ import annotations

import io
import sys
import tempfile
from pathlib import Path

import analysis
import monitor
import preflight

PASS = 0
FAIL = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print("  ok   {}".format(name))
    else:
        FAIL += 1
        print("  FAIL {} {}".format(name, detail))


def run_preflight_tests() -> None:
    print("[预检]")
    good = preflight.inspect_csv(preflight.template_csv())
    check("模板能通过预检", good.ok and good.invalid_rows == 0, good.summary())
    check("模板 2 行有效", good.valid_rows == 2, str(good.valid_rows))
    check("模板编码是 utf-8-sig", good.encoding == "utf-8-sig", good.encoding)

    bad_header = "商品编号,价格,采集时间\n001,9999,2026-12-01\n".encode("utf-8")
    result = preflight.inspect_csv(bad_header)
    check("缺型号/规格/价格类型 → 不通过", not result.ok, result.summary())
    check("缺列被点名", "手机型号" in result.missing_columns, str(result.missing_columns))

    bad_rows = (
        "商品编号,商品标题,手机型号,商品规格,商品价格,价格类型,商品链接,采集时间,数据来源,备注,竞品分组\n"
        "001,A,iPhone 17 Pro,256GB,9999,到手价,u,2026-12-01 09:00,人工,,g1\n"
        "002,B,iPhone 17 Pro,256GB,abc,到手价,u,2026-12-01 09:00,人工,,g1\n"
        "003,C,iPhone 17 Pro,256GB,9490,到手价,u,12/1,人工,,g1\n"
    ).encode("utf-8")
    result = preflight.inspect_csv(bad_rows)
    check("坏价格被拦下", result.valid_rows == 1 and result.invalid_rows == 2, result.summary())
    check("错误定位到行号", {i["line"] for i in result.issues} == {3, 4}, str(result.issues))

    empty = preflight.inspect_csv(b"")
    check("空文件有明确提示", (not empty.ok) and "空" in empty.fatal, empty.fatal)

    # 价格是 NaN / inf 也必须拦
    weird = (
        "商品编号,商品标题,手机型号,商品规格,商品价格,价格类型,商品链接,采集时间,数据来源,备注,竞品分组\n"
        "001,A,iPhone 17 Pro,256GB,nan,到手价,u,2026-12-01 09:00,人工,,g1\n"
    ).encode("utf-8")
    check("nan 价格被拦下", preflight.inspect_csv(weird).invalid_rows == 1)


def _row(**kwargs) -> dict:
    row = {f: "" for f in monitor.FIELDS}
    row.update(kwargs)
    row["_price"] = monitor.parse_price(row["商品价格"])
    row["_time"] = monitor.parse_time(row["采集时间"])
    return row


def run_gate_tests() -> None:
    print("[决策资格]")
    records = [
        _row(商品编号="001", 商品标题="我家", 手机型号="iP17", 商品规格="256", 商品价格="9999",
             价格类型="到手价", 采集时间="2026-12-01 09:00", 数据来源="人工", 备注="官方店", 竞品分组="g1"),
        _row(商品编号="002", 商品标题="对手A", 手机型号="iP17", 商品规格="256", 商品价格="9490",
             价格类型="到手价", 采集时间="2026-12-01 09:00", 数据来源="人工", 备注="官方店", 竞品分组="g1"),
        _row(商品编号="003", 商品标题="对手B（旧）", 手机型号="iP17", 商品规格="256", 商品价格="9200",
             价格类型="到手价", 采集时间="2026-11-01 09:00", 数据来源="人工", 备注="官方店", 竞品分组="g1"),
    ]

    results = monitor.compare_records(records)
    gate = analysis.gate(results, records, analysis.Options(my_id="001", window_hours=24))

    horizontal = [r for r in gate["decisions"] + gate["excluded"] if r["比较类型"] == analysis.HORIZONTAL]
    check("横向比价去掉反向重复", len(horizontal) == 3, "拿到 {} 条".format(len(horizontal)))
    check("过期记录被排除", any("过期" in r.get("排除原因", "") or "相隔" in r.get("排除原因", "") for r in gate["excluded"]))
    check("方向固定为我→竞品", all(r["商品编号"] == "001" for r in horizontal if r["资格"] != analysis.EXCLUDED))

    pos = analysis.my_position(gate["decisions"], "001")
    check("我的价比最低可比竞品贵 509", pos and round(pos["差额"], 2) == 509.00, str(pos))
    check("差价比例以竞品价为分母", pos and round(pos["差价比例"], 2) == round(509 / 9490 * 100, 2), str(pos))

    # 无可比竞品时不能退回全表最低价
    lonely = analysis.my_position([r for r in gate["decisions"] if r["资格"] == analysis.REFERENCE], "001")
    check("没有合格竞品时不编造最低价", lonely is None or lonely["最低可比竞品价"] is None, str(lonely))


def run_demo_e2e() -> None:
    print("[端到端]")
    day1 = Path("sample_data/demo_day1.csv")
    day2 = Path("sample_data/demo_day2.csv")
    if not day1.exists() or not day2.exists():
        check("演示数据存在", False, "缺 sample_data")
        return
    work = Path(tempfile.mkdtemp(prefix="selftest_"))
    monitor.BASE_DIR = work
    monitor.CHANGE_FILE = work / "taobao_price_changes.csv"
    monitor.AI_CONFIG.update(api_key="", base_url="", model="")
    out = io.StringIO()
    import contextlib

    with contextlib.redirect_stdout(out):
        monitor.analyze(day1, 5.0, work / "h.db")
        monitor.analyze(day2, 5.0, work / "h.db")
    report = (work / "daily_report.md").read_text(encoding="utf-8")
    check("第二天报出 5.09% 降价", "5.09" in report, report[:200])
    check("报出 91 元价差", "91.00" in report, "未找到")
    check("没有大模型章节时明确标注", "规则驱动版" in report)


if __name__ == "__main__":
    run_preflight_tests()
    run_gate_tests()
    run_demo_e2e()
    print("\n通过 {} 条，失败 {} 条".format(PASS, FAIL))
    sys.exit(0 if FAIL == 0 else 1)
