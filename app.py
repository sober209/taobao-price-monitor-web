"""淘宝手机竞品价格监控 · 网页版（v0.1）

改造思路（面试要能讲清楚）：
- 原程序是「命令行走一遍」的单文件脚本，逻辑没变，只是把入口换成网页。
- 不动 monitor.py 一行代码：分析函数 analyze() 原样调用，报告文件和变更文件重定向到临时目录。
- 网页没有持久磁盘，所以历史库靠「下载 / 再上传」带走——这是 v0.1 的取舍，v0.2 换 Supabase。

为什么先这么做：先让 HR 点开链接看到东西，再谈工程化。重构放到 D3。
"""

from __future__ import annotations

import contextlib
import csv
import io
import os
import re
import tempfile
import time as _time
from pathlib import Path
from urllib.parse import urlparse

import streamlit as st

import ai_analysis
import analysis
import monitor as tb
import preflight
import ui

# 云上跑在 UTC，报告里的「采集时间」会差 8 小时。这里统一切到北京时间。
os.environ.setdefault("TZ", "Asia/Shanghai")
try:
    _time.tzset()
except AttributeError:  # Windows 本地没有 tzset，忽略即可
    pass

# 允许调用的大模型服务商（防止有人把 base_url 改成任意地址来盗刷或做 SSRF）
DEFAULT_BASE = "https://api.openclawplan.com/v1"
ALLOWED_HOSTS = (
    "api.openclawplan.com",
    "api.openai.com",
    "api.deepseek.com",
    "open.bigmodel.cn",
    "dashscope.aliyuncs.com",
)

st.set_page_config(
    page_title="淘宝竞品价格监控 · 姚鸿韬",
    page_icon="📉",
    layout="wide",
    initial_sidebar_state="collapsed",  # HR 打开先看到主界面，参数收起来
)


def _secret(key: str, default: str = "") -> str:
    try:
        return str(st.secrets.get(key, default) or default)
    except Exception:  # noqa: BLE001 - 本地没有 secrets.toml 属正常
        return default


SAMPLE_DIR = Path(__file__).resolve().parent / "sample_data"


def _safe_base(url: str, fallback: str) -> str:
    """只允许白名单里的主机；其他地址一律回落到默认值。

    为什么必须这样：base_url 会出现在网址参数里，任何人改一下就能让
    服务端去请求任意地址（SSRF），或者把你的 Key 发到他自己的服务器。
    """
    url = (url or "").strip()
    if not url:
        return fallback
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:  # noqa: BLE001
        return fallback
    return url if host in ALLOWED_HOSTS else fallback


def run_demo(threshold: float, api_key: str, base_url: str, model: str, my_id: str = "", window: float = 24.0) -> dict:
    """内置两天模拟数据，连跑两次，演示「跨天降价」和「竞品价差」。

    为什么不是一次就能看到：历史比价必须有两个不同时间的采价，
    所以演示必须跑两天——这本身也是这个工具的真实用法。
    """
    day1 = (SAMPLE_DIR / "demo_day1.csv").read_bytes()
    day2 = (SAMPLE_DIR / "demo_day2.csv").read_bytes()
    first = run_analysis(day1, "demo_day1.csv", None, threshold, api_key, base_url, model, my_id, window)
    second = run_analysis(
        day2, "demo_day2.csv", first["db_bytes"], threshold, api_key, base_url, model, my_id, window
    )
    second["log"] = "[第一天 · 12/01]\n" + first["log"] + "\n[第二天 · 12/02]\n" + second["log"]

    # 模型只调一次，但把两天的数据一起给它——这是它唯一能讲出「跨天降了 509 元」的方式。
    # 已确认的事实直接拼进 report 段，不新增函数参数：线上模块可能被缓存成旧版，
    # 多一个关键字参数就会在部署环境里直接 TypeError。
    facts = analysis.describe(second["gate"], my_id, preflight.economics(day2)) if second.get("gate") else ""
    report_for_ai = second["report"]
    if facts:
        report_for_ai += "\n\n【已确认的事实（程序筛过，只能用这些下结论）】\n" + facts
    ai_text, ai_error = ai_analysis.generate(
        api_key,
        base_url,
        model,
        threshold,
        [
            ("2026-12-01", ai_analysis.read_rows(day1)),
            ("2026-12-02", ai_analysis.read_rows(day2)),
        ],
        report_for_ai,
    )
    second["ai_text"], second["ai_error"] = ai_text, ai_error
    second["source"] = "内置演示（两天模拟数据）"
    return second


def run_analysis(
    csv_bytes: bytes,
    csv_name: str,
    db_bytes: bytes | None,
    threshold: float,
    api_key: str,
    base_url: str,
    model: str,
    my_id: str = "",
    window_hours: float = 24.0,
) -> dict:
    """把一次分析跑在临时目录里，返回结果和可下载的文件。"""
    work = Path(tempfile.mkdtemp(prefix="taobao_web_"))
    csv_path = work / (csv_name or "prices.csv")
    csv_path.write_bytes(csv_bytes)

    db_path = work / "history.db"
    if db_bytes:
        db_path.write_bytes(db_bytes)

    # 把模块级的输出路径改到临时目录，避免污染原项目目录
    tb.BASE_DIR = work
    tb.CHANGE_FILE = work / "taobao_price_changes.csv"
    # 只让 monitor 负责算：模型调用挪到 ai_analysis，那里能拿到阈值和两天的数据。
    # 这样 monitor.py 一行不改，也避免「规则 + 模型」糊在一个函数里。
    tb.AI_CONFIG.update(api_key="", base_url="", model="")

    log = io.StringIO()
    error = ""
    with contextlib.redirect_stdout(log):
        try:
            tb.analyze(csv_path, float(threshold), db_path)
        except Exception as exc:  # noqa: BLE001 - 要把失败原因显示给用户
            error = f"{type(exc).__name__}: {exc}"

    report_path = work / "daily_report.md"
    report = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
    changes = work / "taobao_price_changes.csv"

    # 决策资格漏斗：拿历史库里的全部记录重算一遍比价，再筛出"能拿去调价"的那部分。
    # 这一步不改 monitor.py，只是把它的结果重新组织。
    try:
        all_records = tb.load_history_records(db_path)
        results = tb.compare_records(all_records, float(threshold))
        batch = tb.read_records(csv_path)[0]
        batch_keys = {(str(r["商品编号"]).strip(), str(r["采集时间"]).strip()) for r in batch}
        gate = analysis.gate(
            results, all_records, analysis.Options(my_id=my_id, window_hours=float(window_hours)), batch_keys
        )
        records_count = len(all_records)
    except Exception as exc:  # noqa: BLE001 - 漏斗失败不能连带整个分析失败
        gate = {"basis": "—", "decisions": [], "excluded": [], "stats": {}, "error": f"{type(exc).__name__}: {exc}"}
        records_count = 0

    economics = preflight.economics(csv_bytes)
    return {
        "log": log.getvalue(),
        "report": report,
        "error": error,
        "economics": economics,
        "changes_bytes": changes.read_bytes() if changes.exists() else b"",
        "db_bytes": db_path.read_bytes() if db_path.exists() else b"",
        "rows_total": _count_rows(csv_bytes),
        "gate": gate,
        "records_count": records_count,
    }


def _count_rows(csv_bytes: bytes) -> int | None:
    """数一下 CSV 有多少条数据行（不算表头），用来显示「有几条被跳过」。"""
    for enc in ("utf-8-sig", "utf-8", "gb18030", "cp936"):
        try:
            text = csv_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return None
    lines = [x for x in text.splitlines() if x.strip()]
    return max(len(lines) - 1, 0) if lines else 0


def _decisions_csv(gate: dict) -> bytes:
    """把漏斗结论导成一张表：可作为依据的在前，被排除的在后，都带原因。"""
    columns = [
        ("商品编号", "商品编号"), ("商品标题", "商品标题"),
        ("竞品编号", "参考商品编号"), ("竞品标题", "参考商品标题"),
        ("比较类型", "比较类型"), ("比较结果", "比较结果"),
        ("本商品价", "本商品价格"), ("参考价", "参考价格"),
        ("差额", "价格差额(本商品-参考)"), ("比例(%)", "差价比例(%)"),
        ("时间差(小时)", "时间差(小时)"), ("资格", "资格"),
        ("排除原因", "排除原因"), ("条件说明", "条件说明"),
    ]
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([name for name, _ in columns])
    for row in (gate.get("decisions") or []) + (gate.get("excluded") or []):
        writer.writerow([row.get(key, "") for _, key in columns])
    return buffer.getvalue().encode("utf-8-sig")


def parse_metrics(report: str) -> dict:
    """从日报头部的 bullet 里取数字，用来渲染 KPI 卡片。"""
    found = re.findall(r"^-\s*([^：\n]+)：\s*(\d+)\s*$", report, flags=re.MULTILINE)
    return {k.strip(): v for k, v in found}


def meta_line(result: dict) -> str:
    """一行交代清楚：数据从哪来、什么时候采的、有几条没算进去。"""
    report = result.get("report", "")
    hit = re.search(r"生成时间：\s*([\d\-: ]+)", report)
    generated = hit.group(1).strip() if hit else "—"
    metrics = parse_metrics(report)
    valid = metrics.get("本次 CSV 有效记录数", "—")
    total = result.get("rows_total")
    parts = [
        f"数据来源：{result.get('source', '—')}",
        f"生成时间：{generated}",
        f"有效记录：{valid}/{total if total is not None else '—'}",
    ]
    if isinstance(total, int) and str(valid).isdigit():
        skipped = total - int(valid)
        if skipped > 0:
            parts.append(f"跳过：{skipped} 条")
    return " · ".join(parts)


def _param(name: str, default: str = "") -> str:
    """读网址参数；Streamlit 存的是 list 或 str，这里统一成 str。"""
    try:
        raw = st.query_params.get(name, default)
    except Exception:  # noqa: BLE001 - 老版本没有 query_params
        return default
    if isinstance(raw, list):
        return raw[0] if raw else default
    return raw or default


def _remembered() -> dict:
    """刷新前的设置：优先网址参数，其次 secrets，最后内置默认值。

    安全约束：API Key 永远不写进网址。早期版本可能留下过 `?key=`，
    这里读到就立刻抹掉，绝不使用——网址会进浏览器历史、截图、聊天记录。
    """
    keep = _param("keep") == "1"
    if _param("key"):
        try:
            del st.query_params["key"]
        except Exception:  # noqa: BLE001
            pass
    return {
        "keep": keep,
        "base": _safe_base(_param("base"), _secret("OPENAI_BASE_URL", DEFAULT_BASE)),
        "model": _param("model") or _secret("OPENAI_MODEL", "gpt-5.4"),
    }


def _persist(keep: bool, base: str, model: str) -> None:
    """勾了「记住」才把 Base URL 和模型名写进网址；不勾就一个参数都不留。

    原则：地址栏是给 HR 看的。默认打开就该是干净的一行，
    只有使用者主动勾选，才允许出现 `?base=…&model=…`。
    """
    try:
        if not keep:
            if any(_param(k) for k in ("keep", "base", "model", "key")):
                st.query_params.clear()
            return

        if _param("key"):  # 历史遗留的密钥参数，任何时候都抹掉
            del st.query_params["key"]

        want = {
            "keep": "1",
            "base": _safe_base(base, ""),
            "model": (model or "").strip(),
        }
        now = {k: _param(k) for k in ("keep", "base", "model")}
        if all(want.get(k, "") == now.get(k, "") for k in ("keep", "base", "model")):
            return
        for k, v in want.items():
            st.query_params[k] = v
    except Exception:  # noqa: BLE001 - 失败就算了，不打断主流程
        pass


def main() -> None:
    ui.inject()
    ui.hero(
        "淘宝手机竞品价格监控",
        "上传一份采价表，自动算出跨天降价和竞品价差。不抓淘宝，也不登录任何平台。",
    )

    with st.sidebar:
        st.subheader("参数")
        threshold = st.slider("降价提醒阈值（%）", 1.0, 20.0, 5.0, 0.5)

        st.divider()
        st.subheader("谁在比")
        my_id = st.text_input(
            "我经营的商品编号",
            value=st.session_state.get("my_id", ""),
            help="填了按「我 vs 竞品」出结论；留空就是中立的横向对比。",
        ).strip()
        st.session_state["my_id"] = my_id
        window = st.select_slider(
            "可比时间窗（小时）",
            options=[6, 12, 24, 48, 72],
            value=24,
            help="两次采价相隔超过这个窗口，就不放在一起比——跨周的价差多半不是同一个促销条件。",
        )
        st.caption("被时间窗、促销条件排除的数据仍然可以看，但不会被当成调价依据。")
        min_profit = st.number_input(
            "最低每台利润（元）",
            min_value=0.0,
            max_value=100000.0,
            value=0.0,
            step=50.0,
            help="底价 = 成本价 + 这个数。填 0 就是「不亏就行」；填 200 就是「每台至少赚 200 才跟」。",
        )

        st.divider()
        st.subheader("大模型（可选）")
        st.caption("不填也能跑：走本地规则生成摘要，只是没有「人话版分析」。")

        saved = _remembered()
        api_key = st.text_input(
            "API Key",
            type="password",
            value=st.session_state.get("api_key", ""),
            help="只存在这次会话里，不会写进网址、不会上传。刷新或换人打开都要重填。",
        )
        st.session_state["api_key"] = api_key
        keep = st.checkbox(
            "在这台电脑记住 Base URL 和模型名",
            value=saved["keep"],
            help="只记地址和模型名。API Key 永远不进网址——那是别人能截图、能翻历史记录的东西。",
        )
        base_input = st.text_input("Base URL", value=saved["base"])
        model = st.text_input("模型名", value=saved["model"])
        base_url = _safe_base(base_input, DEFAULT_BASE)  # 不在白名单就回落到默认服务商
        _persist(keep, base_url, model)
        if _safe_base(base_input, "") == "":
            st.caption("这个地址不在白名单里，已回落到默认服务商。")
        if keep:
            st.caption("发给别人时用这个干净链接（现在网址里已经没有 Key 了）：")
            st.code("https://taobao-price-monitor.streamlit.app/", language=None)
        if st.button("清除已保存的设置", use_container_width=True):
            for k in ("keep", "key", "base", "model"):
                st.query_params.pop(k, None)
            st.rerun()

        st.divider()
        st.caption("历史库不是必须的。第二次上传时带上它，才能比出「同一商品跨天降了多少」。")

    if st.button("▶ 一键演示（内置两天模拟数据）", type="primary"):
        demo_id = my_id or "001"
        with st.spinner("跑第一天 → 第二天，做历史比价和竞品横比…"):
            result = run_demo(
                threshold, api_key.strip(), base_url.strip(), model.strip(), demo_id, window
            )
        # 只在用户没填编号时，才由演示代填，并在界面上说明
        result["demo_id"] = demo_id if not my_id else ""
        st.session_state["result"] = result

    st.markdown(
        '<p class="row-label">或用自己的采价表</p>',
        unsafe_allow_html=True,
    )
    col1, col2 = st.columns(2)
    with col1:
        price_file = st.file_uploader("本次采价表（CSV）", type=["csv"])
    with col2:
        db_file = st.file_uploader("历史库（.db，可选）", type=["db", "sqlite"])

    # 上传即预检：先说清这份文件能不能算，别等点了分析才给一张空日报。
    ready = False
    if price_file is not None:
        checked = preflight.inspect_csv(price_file.getvalue())
        ready = checked.ok
        if checked.fatal:
            st.error(checked.fatal)
        else:
            st.caption(
                "预检通过：{} · 表头在第 {} 行 · 有效 {} 行".format(
                    checked.encoding, checked.header_line, checked.valid_rows
                )
                if checked.ok
                else "预检没通过：{}".format(checked.summary())
            )
        if checked.issues:
            with st.expander("查看不合格的行（前 {} 条）".format(min(len(checked.issues), 50)), expanded=not checked.ok):
                st.dataframe(
                    [
                        {"行号": i["line"], "字段": i["field"], "问题": i["message"]}
                        for i in checked.issues
                    ],
                    use_container_width=True,
                    hide_index=True,
                )
        if checked.optional_missing:
            st.caption("可选列没填（不影响计算，但会降低可比性）：" + "、".join(checked.optional_missing))
        st.download_button(
            "下载空白模板（含两行示例）",
            preflight.template_csv(),
            file_name="采价表模板.csv",
            mime="text/csv",
            help=preflight.template_readme(),
        )

    if st.button("分析上传的数据", disabled=price_file is not None and not ready):
        if price_file is None:
            st.warning("先上传本次采价表 CSV，或点上面的「一键演示」。")
        else:
            with st.spinner("正在解析、入库、比价…"):
                result = run_analysis(
                    price_file.getvalue(),
                    price_file.name,
                    db_file.getvalue() if db_file else None,
                    threshold,
                    api_key.strip(),
                    base_url.strip(),
                    model.strip(),
                    my_id,
                    window,
                )
                facts = (
                    analysis.describe(result["gate"], my_id, result.get("economics"))
                    if result.get("gate")
                    else ""
                )
                report_for_ai = result["report"]
                if facts:
                    report_for_ai += "\n\n【已确认的事实（程序筛过，只能用这些下结论）】\n" + facts
                ai_text, ai_error = ai_analysis.generate(
                    api_key.strip(),
                    base_url.strip(),
                    model.strip(),
                    threshold,
                    [("本次", ai_analysis.read_rows(price_file.getvalue()))],
                    report_for_ai,
                )
                result["ai_text"], result["ai_error"] = ai_text, ai_error
                result["source"] = f"上传文件：{price_file.name}"
            st.session_state["result"] = result

    result = st.session_state.get("result")
    if not result:
        return

    if result["error"]:
        st.error(f"分析中断：{result['error']}")

    # KPI 只认漏斗结论：日报原文里是全量比较，拿它的数字当决策依据会自相矛盾。
    gate = result.get("gate") or {}
    decisions = gate.get("decisions") or []
    excluded = gate.get("excluded") or []
    stats = gate.get("stats") or {}

    if stats:
        ui.kpis([
            ("可作为依据", stats.get("可作为依据", 0), "条"),
            ("仅供参考", stats.get("仅供参考", 0), "条"),
            ("被排除", stats.get("被排除", 0), "条"),
            ("本次有效记录", result.get("records_count", "—"), "条"),
        ])
    else:
        metrics = parse_metrics(result["report"])
        ui.kpis([
            ("比价结果", metrics.get("比价结果数", "—"), "条"),
            ("本轮降价预警", metrics.get("本轮新增降价预警数", "—"), "条"),
            ("本次有效记录", metrics.get("本次 CSV 有效记录数", "—"), "条"),
            ("累计采价记录", metrics.get("历史库累计采价记录数", "—"), "条"),
        ])
    st.caption(meta_line(result))

    # 演示没人填编号时，默认拿 001 当「我经营的商品」，否则决策链整段看不到；
    # 这只是演示默认值，会在界面上标明，不会偷偷替换用户填的编号。
    active_id = my_id or (result.get("demo_id") or "")
    if result.get("demo_id"):
        st.caption("演示里默认把 **001** 当作「你经营的商品」；填自己的编号会覆盖它。")

    # ---------- 决策层：我的位置 / 本次待办 / 资格明细 ----------
    if gate.get("error"):
        st.caption("决策层降级（不影响上面的规则日报）：" + gate["error"])
    elif not active_id:
        st.caption("在左侧填「我经营的商品编号」，这里会给出你和竞品的价差；现在只做中立横向对比。")

    pos = analysis.my_position(decisions, active_id)
    if pos:
        st.markdown('<p class="row-label">我的位置</p>', unsafe_allow_html=True)
        c1, c2, c3 = st.columns(3)
        c1.metric("我的价", "{:.2f} 元".format(pos["我的价"]))
        if pos["最低可比竞品价"] is None:
            c2.metric("最低可比竞品", "无")
            c3.metric("差额", "—")
            st.caption("没有通过资格检查的竞品，所以不给「最低价」——拿全表最低来比会误导调价。")
        else:
            c2.metric("最低可比竞品", "{:.2f} 元".format(pos["最低可比竞品价"]))
            c3.metric("差额", "{:+.2f} 元".format(pos["差额"]))
            st.caption(
                "差额 = 我的价 − 竞品价 = {:+.2f} 元；比例以竞品价为分母 = {:.2f}%。候选竞品 {} 个。".format(
                    pos["差额"], pos["差价比例"], pos["候选数"]
                )
            )
            note = next(
                (
                    r.get("条件说明", "")
                    for r in decisions
                    if r.get("比较类型") == "竞品横向比价"
                    and str(r.get("商品编号", "")) == active_id
                    and str(r.get("参考商品编号", "")) == str(pos.get("竞品编号", ""))
                    and r.get("条件说明")
                ),
                "",
            )
            if note:
                st.caption("渠道/备注差异（只作提示，不影响可比性）：" + note)

    # 成本与库存：有就换算毛利，没有就明说——这决定 AI 能不能给具体价位。
    economics = result.get("economics") or {}
    eco = analysis.cost_at(economics, active_id, pos.get("采集时间", "")) if pos else {}
    if pos and eco.get("成本价") and pos.get("我的价"):
        cost = eco["成本价"]
        margin = (pos["我的价"] - cost) / pos["我的价"] * 100
        stock = eco.get("库存")
        st.caption(
            "成本 {:.2f} 元 → 毛利 {:.1f}%（每台 {:.2f} 元）{}".format(
                cost, margin, pos["我的价"] - cost, "；库存 {} 台".format(stock) if stock is not None else ""
            )
        )
    elif pos:
        st.caption("这份表没填「成本价 / 库存」，所以只能给方向性建议，给不出「降到多少还有毛利」。")

    # ---------- 跟价决策卡：结论由程序算，AI 只负责解释 ----------
    card = analysis.decision_card(gate, active_id, economics, min_profit)
    if active_id:
        st.markdown('<p class="row-label">跟价决策</p>', unsafe_allow_html=True)
        if card["可判定"]:
            ui.kpis([
                ("结论", card["结论"], ""),
                ("建议价", "{:.0f}".format(card["建议价"]), "元"),
                ("底价", "{:.0f}".format(card["底价"]), "元"),
                ("跟价后每台", "{:.0f}".format(card["跟价后每台"]), "元"),
            ])
            st.caption(
                "{} 现在每台 {:.0f} 元 → 跟价后每台 {:.0f} 元，少赚 {:.0f} 元/台。".format(
                    card["原因"], card["当前每台"], card["跟价后每台"], card["当前每台"] - card["跟价后每台"]
                )
            )
        else:
            st.caption("还不能判定：" + card["原因"])

    todos = analysis.todo_items(decisions, active_id)
    if todos:
        st.markdown('<p class="row-label">本次待办</p>', unsafe_allow_html=True)
        for item in todos:
            st.markdown("**{}** · {}　{}".format(item["类型"], item["对象"], item["事实"]))
            st.caption(item["依据"])
    elif decisions:
        st.markdown('<p class="row-label">本次待办</p>', unsafe_allow_html=True)
        st.caption("没有需要今天处理的：要么没到阈值，要么都因为时间窗/促销条件被排除了（原因见「资格明细」）。")

    body = result["report"]
    ai_text = result.get("ai_text", "")
    reason = result.get("ai_error", "")
    if api_key.strip() and not ai_text:
        msg = "大模型这次没有返回结果，下面显示的是**本地规则版**。"
        if reason:
            msg += f"\n\n原因：{reason}"
        st.warning(msg)
    elif api_key.strip() and ai_text:
        st.success("大模型分析已生成，见「大模型分析」标签页。")

    labels = ["日报"] + (["大模型分析"] if ai_text else []) + ["资格明细", "运行日志", "下载"]
    tabs = st.tabs(labels)
    idx = 0

    with tabs[idx]:  # 日报
        st.caption("日报是规则的完整输出，包含全部比较。要下结论请以「资格明细」为准。")
        st.markdown(body or "（日报为空，看运行日志）")
    idx += 1

    if ai_text:
        with tabs[idx]:  # 大模型分析
            st.markdown(ai_text)
            st.caption("这段由模型基于本次数据生成；数字与结论仍以「运行日志」里的规则计算为准。")
        idx += 1

    with tabs[idx]:  # 资格明细
        st.caption(
            "共 {} 条比较：可作为依据 {} · 仅供参考 {} · 被排除 {}。".format(
                stats.get("总比较条数", len(decisions) + len(excluded)),
                stats.get("可作为依据", 0),
                stats.get("仅供参考", 0),
                stats.get("被排除", 0),
            )
        )
        if decisions:
            show = [
                {
                    "商品编号": r.get("商品编号", ""),
                    "竞品编号": r.get("参考商品编号", ""),
                    "比较": r.get("比较结果", ""),
                    "我的/本商品价": r.get("本商品价格", ""),
                    "参考价": r.get("参考价格", ""),
                    "比例(%)": r.get("差价比例(%)", ""),
                    "时间差(h)": r.get("时间差(小时)", ""),
                    "资格": r.get("资格", ""),
                    "本批": "是" if r.get("本批包含") else "否",
                    "首次入库": "是" if r.get("首次入库") else "否",
                    "关系首次": "是" if r.get("关系首次产生") else "否",
                    "排除原因": r.get("排除原因", ""),
                }
                for r in decisions
            ]
            st.dataframe(show, use_container_width=True, hide_index=True)
        else:
            st.caption("没有可比较的记录。")
        if excluded:
            with st.expander("被排除的 {} 条（这里是「为什么不算」）".format(len(excluded))):
                st.dataframe(
                    [
                        {
                            "商品编号": r.get("商品编号", ""),
                            "竞品编号": r.get("参考商品编号", ""),
                            "参考价": r.get("参考价格", ""),
                            "时间差(h)": r.get("时间差(小时)", ""),
                            "排除原因": r.get("排除原因", ""),
                        }
                        for r in excluded
                    ],
                    use_container_width=True,
                    hide_index=True,
                )
    idx += 1

    with tabs[idx]:  # 运行日志
        st.caption("这段是程序原始输出，出问题时先看这里——它比报错信息有用。")
        st.code(result["log"] or "（无输出）", language="text")
    idx += 1

    with tabs[idx]:  # 下载
        if result["report"]:
            st.download_button(
                "下载日报 Markdown",
                result["report"].encode("utf-8"),
                file_name="daily_report.md",
                mime="text/markdown",
            )
        if gate.get("decisions") or gate.get("excluded"):
            st.download_button(
                "下载决策明细 CSV（带资格与排除原因）",
                _decisions_csv(gate),
                file_name="decision_details.csv",
                mime="text/csv",
            )
        if result["changes_bytes"]:
            st.download_button(
                "下载价格变化明细 CSV",
                result["changes_bytes"],
                file_name="price_changes.csv",
                mime="text/csv",
            )
        if result["db_bytes"]:
            st.download_button(
                "下载更新后的历史库（下次上传它）",
                result["db_bytes"],
                file_name="price_history.db",
                mime="application/octet-stream",
            )


if __name__ == "__main__":
    main()

