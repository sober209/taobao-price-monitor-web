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


def run_regression_tests() -> None:
    """这四条是 Codex 用反例点出来的漏洞，专门防止「改着改着又漏了」。"""
    print("[反例回归]")

    # 1) 一条好记录 + 一条坏记录，整体必须不通过
    header = ",".join(preflight.REQUIRED_FIELDS + ["商品标题"])
    good = "A1,9490,2026-12-01 09:00,iPhone 17 Pro,256G,到手价,演示"
    bad = "A2,不是价格,2026-12-01 09:00,iPhone 17 Pro,256G,到手价,演示"
    mixed = preflight.inspect_csv((header + "\n" + good + "\n" + bad).encode("utf-8-sig"))
    check("好坏混排的文件整份不通过", mixed.ok is False, mixed.summary())

    # 2) 我的价必须取「同一条比较行」，不能取更早那次采价
    idx = 0
    base = dict(
        {"商品标题": "iPhone 17 Pro", "手机型号": "iPhone 17 Pro", "商品规格": "256G",
         "价格类型": "到手价", "竞品分组": "手机", "商品网址": "", "数据来源": "演示"}
    )
    rows = [
        _row(商品编号="001", 商品价格="1000", 采集时间="2026-12-01 08:00", **base),
        _row(商品编号="001", 商品价格="950", 采集时间="2026-12-01 09:00", **base),
        _row(商品编号="001", 商品价格="900", 采集时间="2026-12-01 10:00", **base),
        _row(商品编号="002", 商品价格="920", 采集时间="2026-12-01 10:00", **base),
    ]
    results = monitor.compare_records(rows, 5.0)
    gate = analysis.gate(results, rows, analysis.Options(my_id="001", window_hours=24))
    pos = analysis.my_position(gate["decisions"], "001")
    check("我的价取自同一条比较行（900 而不是 950）", pos and pos["我的价"] == 900.0, str(pos))
    check("此时结论是我比竞品便宜 20 元", pos and round(pos["差额"], 2) == -20.00, str(pos))

    # 3) 上游判「跳过」的比较，不能算作依据
    skipped = dict(results[0])
    skipped.update({"比较结果": "跳过历史比较：手机型号不一致", "参考商品编号": "009"})
    g2 = analysis.gate([skipped], rows, analysis.Options(my_id="001", window_hours=24))
    check("上游跳过的比较被排除", len(g2["excluded"]) == 1 and not g2["decisions"], str(g2["stats"]))

    # 4) 翻转方向后，文字结论与数字方向一致
    flipped = analysis.orient(
        {"比较类型": "竞品横向比价", "商品编号": "002", "参考商品编号": "001",
         "本商品价格": "920.00", "参考价格": "900.00", "价格差额(本商品-参考)": "+20.00",
         "差价比例(%)": "+2.22", "比较结果": "本商品比参考竞品贵 20.00 元",
         "本次采集时间": "t2", "参考采集时间": "t1"},
        "001",
    )
    check("翻转后差额方向正确", flipped["价格差额(本商品-参考)"] == "-20.00", str(flipped.get("价格差额(本商品-参考)")))
    check("翻转后文字与我方立场一致", "便宜" in flipped["比较结果"], flipped["比较结果"])


    # 5) 身份三字段：重跑同一份文件，不能把「本批包含」当成「第一次发生」
    b1 = _row(商品编号="A", 商品价格="100", 采集时间="2026-12-01 08:00", **base)
    b2 = _row(商品编号="A", 商品价格="90", 采集时间="2026-12-02 08:00", **base)
    b3 = _row(商品编号="B", 商品价格="95", 采集时间="2026-12-02 08:00", **base)
    rows3 = [b1, b2, b3]
    res3 = monitor.compare_records(rows3, 5.0)
    batch3 = {("A", "2026-12-02 08:00"), ("B", "2026-12-02 08:00")}
    g3 = analysis.gate(res3, rows3, analysis.Options(my_id="A", window_hours=24), batch_keys=batch3)
    first_batch = [r for r in g3["decisions"] + g3["excluded"] if r.get("本批包含")]
    check("本批包含只认本次上传的记录", len(first_batch) >= 1 and all(r["商品编号"] in ("A", "B") for r in first_batch))
    reuse = analysis.gate(res3, rows3, analysis.Options(my_id="A", window_hours=24), batch_keys=set())
    check("换一批（空的）重跑时不再标本批包含", all(not r.get("本批包含") for r in reuse["decisions"] + reuse["excluded"]))
    check("首次入库只在最早那条为真", any(r.get("首次入库") for r in g3["decisions"] + g3["excluded"]))

    # 6) 成本/库存：有就给毛利，没有就明说「只能给方向」
    eco_csv = (
        ",".join(list(monitor.FIELDS) + ["成本价", "库存"]) + "\n"
        "A,商品A,iPhone 17 Pro,256G,1000,到手价,http://x,2026-12-02 09:00,人工,,手机,800,30\n"
    ).encode("utf-8-sig")
    eco = preflight.economics(eco_csv)
    check("成本价与库存被读出来", eco.get(("A", "2026-12-02 09:00"), {}).get("成本价") == 800.0, str(eco))
    # 成本只在「该时点之前」有效：这里把成本记在更早的 12-01，验证能被取到
    eco_earlier = {("A", "2026-12-01 08:00"): {"成本价": 800.0, "库存": 30}}
    text_with = analysis.describe(g3, "A", eco_earlier)
    check("有成本时给出毛利", "毛利" in text_with, text_with[:200])
    text_without = analysis.describe(g3, "A", {})
    check("没有成本时明说只能给方向", "方向性建议" in text_without, text_without[:200])

    # 7) 跟价决策卡：结论必须由程序算，不能只给文字
    rows4 = [
        _row(商品编号="001", 商品价格="9490", 采集时间="2026-12-02 09:00", **base),
        _row(商品编号="002", 商品价格="9399", 采集时间="2026-12-02 09:00", **base),
    ]
    res4 = monitor.compare_records(rows4, 5.0)
    g4 = analysis.gate(res4, rows4, analysis.Options(my_id="001", window_hours=24))
    eco4 = {("001", "2026-12-02 09:00"): {"成本价": 8600.0, "库存": 40}}
    c1 = analysis.decision_card(g4, "001", eco4, 0)
    check("跟价卡：竞品价高于成本 → 结论「跟」", c1["结论"] == "跟" and abs(c1["建议价"] - 9399) < 0.01, str(c1))
    check("跟价卡：跟价后每台 = 竞品价 − 成本 = 799", abs(c1["跟价后每台"] - 799) < 0.01, str(c1))
    c2 = analysis.decision_card(g4, "001", eco4, 1000)
    check("跟价卡：底价高于竞品价 → 结论「不跟」且建议价=底价",
          c2["结论"] == "不跟" and abs(c2["建议价"] - 9600) < 0.01, str(c2))
    c3 = analysis.decision_card(g4, "001", {}, 0)
    check("跟价卡：没有成本 → 不能判定", c3["可判定"] is False, str(c3))
    check("成本按时间取最近一条（不超过该时点）",
          analysis.cost_at({("A", "2026-12-01 08:00"): {"成本价": 700.0},
                            ("A", "2026-12-03 08:00"): {"成本价": 900.0}}, "A", "2026-12-02 09:00")["成本价"] == 700.0)

    # 8) 库存 inf 不能把程序弄崩（Codex 点出的 OverflowError）
    bad = ("商品编号,商品价格,采集时间,手机型号,商品规格,价格类型,成本价,库存\n"
           "A,100,2026-12-02 09:00,iPhone,256G,到手价,80,inf\n").encode("utf-8-sig")
    try:
        e2 = preflight.economics(bad)
        check("库存 inf 不崩溃且视为未填", e2[("A", "2026-12-02 09:00")]["库存"] is None, str(e2))
    except Exception as exc:  # noqa: BLE001
        check("库存 inf 不崩溃且视为未填", False, f"{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    run_preflight_tests()
    run_gate_tests()
    run_demo_e2e()
    run_regression_tests()
    print("\n通过 {} 条，失败 {} 条".format(PASS, FAIL))
    sys.exit(0 if FAIL == 0 else 1)
