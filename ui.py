"""界面层：Apple 式克制版式（窄版心、大留白、单一强调色），纯 CSS，无新依赖。

设计约束来自 impeccable 的 craft floor：
- 不用渐变文字、不用玻璃拟态、不用单边色条、不用「大数字 + 小标签」卡片阵列
- 一个动效时刻（首屏淡入），不做无意义循环动画
- 浏览器表面（选中色、焦点环、滚动条、等宽数字）也一并设计
"""

import streamlit as st

ACCENT = "#0071E3"
INK = "#1D1D1F"
MUTED = "#6E6E73"
LINE = "rgba(0,0,0,.09)"
BG = "#FBFBFD"

CSS = f"""
<style>
:root {{
    --ink: {INK}; --muted: {MUTED}; --line: {LINE};
    --accent: {ACCENT}; --bg: {BG};
    --ease: cubic-bezier(0.23, 1, 0.32, 1);
}}

/* ---------- 画布：窄版心、居中，不再铺满整屏 ---------- */
.stApp {{ background: var(--bg); }}
.block-container {{
    max-width: 860px !important;
    padding: 4.4rem 1.5rem 6rem !important;
}}

html, body {{ background: var(--bg); }}
body, p, li, span, label, input, textarea, select, button,
h1, h2, h3, h4, h5, h6, .hero, .kpi {{
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC",
                 "Helvetica Neue", "Microsoft YaHei", Arial, sans-serif;
    -webkit-font-smoothing: antialiased;
    color: var(--ink);
}}

/* 图标字体不能被上面的字体规则覆盖，否则会露出文字（upload → "upload"） */
[data-testid="stIconMaterial"],
span[class*="material-symbols"],
.material-symbols-rounded {{
    font-family: "Material Symbols Rounded", "Material Icons" !important;
    font-feature-settings: "liga" !important;
}}

/* ---------- 浏览器自带的表面，也属于设计 ---------- */
::selection {{ background: rgba(0,113,227,.16); }}
:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 6px; }}
::-webkit-scrollbar {{ width: 10px; height: 10px; }}
::-webkit-scrollbar-thumb {{
    background: rgba(0,0,0,.16); border-radius: 999px; border: 3px solid var(--bg);
}}

/* ---------- 首屏：只有排版层级，没有容器 ---------- */
.hero {{
    margin-bottom: 2.4rem; border-bottom: 1px solid var(--line);
    padding-bottom: 1.6rem;
    animation: enter .34s var(--ease) both;
}}
.hero-title {{
    font-size: 2.55rem; font-weight: 600; letter-spacing: -.033em; line-height: 1.1;
    margin: 0 0 .7rem 0; color: var(--ink);
}}
.hero-sub {{
    font-size: 1.02rem; line-height: 1.7; color: var(--muted);
    margin: 0; max-width: 32em;
}}
.row-label {{
    margin: 3.2rem 0 1.1rem 0; font-size: .82rem; letter-spacing: .06em;
    color: #86868B; font-weight: 400;
}}

/* ---------- 指标：用细线和排版分区，不用卡片 ---------- */
.kpi-grid {{
    display: grid; grid-template-columns: repeat(4, 1fr);
    margin: 2.4rem 0 .2rem 0; border-top: 1px solid var(--line);
}}
.kpi {{ padding: 1.1rem 1.2rem 1.05rem 0; border-bottom: 1px solid var(--line); }}
.kpi + .kpi {{ padding-left: 1.2rem; border-left: 1px solid var(--line); }}
.kpi-label {{ font-size: .78rem; color: var(--muted); margin-bottom: .45rem; }}
.kpi-value {{
    font-size: 1.85rem; font-weight: 600; letter-spacing: -.022em; line-height: 1;
    color: var(--ink); font-variant-numeric: tabular-nums;
}}
.kpi-unit {{ font-size: .8rem; font-weight: 400; color: var(--muted); margin-left: .28rem; }}
@media (max-width: 780px) {{
    .kpi-grid {{ grid-template-columns: repeat(2, 1fr); }}
    .kpi + .kpi {{ padding-left: 0; border-left: none; }}
}}

/* ---------- 按钮：Apple 药丸形，实心单一强调色 ---------- */
.stButton > button {{
    border-radius: 980px; border: 1px solid var(--line); background: #fff; color: var(--ink);
    padding: .58rem 1.3rem; font-weight: 500; font-size: .92rem; box-shadow: none;
    transition: background-color .16s var(--ease), border-color .16s var(--ease);
}}
.stButton > button[kind="primary"] {{
    background: var(--accent); border-color: var(--accent); color: #fff;
}}
@media (hover: hover) and (pointer: fine) {{
    .stButton > button:hover {{ border-color: rgba(0,0,0,.22); }}
    .stButton > button[kind="primary"]:hover {{ background: #0077ED; border-color: #0077ED; }}
}}

/* ---------- 标签页：细下划线，安静 ---------- */
.stTabs [data-baseweb="tab-list"] {{ gap: 1.7rem; border-bottom: 1px solid var(--line); }}
.stTabs [data-baseweb="tab"] {{
    padding: .55rem 0; color: var(--muted); font-size: .9rem; border-radius: 0;
}}
.stTabs [aria-selected="true"] {{ color: var(--ink); }}
.stTabs [data-baseweb="tab-highlight"] {{ background: var(--ink); height: 1.5px; }}

/* ---------- 上传区与提示 ---------- */
[data-testid="stFileUploaderDropzone"] {{
    border: 1px solid var(--line); border-radius: 14px; background: #fff;
    transition: border-color .16s var(--ease);
}}
@media (hover: hover) and (pointer: fine) {{
    [data-testid="stFileUploaderDropzone"]:hover {{ border-color: rgba(0,0,0,.22); }}
}}
[data-testid="stAlert"],
[data-testid="stAlertContainer"] {{
    background: #F5F5F7 !important; border: 1px solid var(--line) !important;
    border-radius: 14px !important; color: var(--muted) !important;
}}
[data-testid="stAlert"] p, [data-testid="stAlert"] span,
[data-testid="stAlertContainer"] p {{ color: var(--muted) !important; }}

/* 主按钮：不拉满整行，居中成一颗药丸 */
[data-testid="stButton"]:has(button[kind="primary"]) {{ display: flex; justify-content: center; }}
.stButton > button[kind="primary"] {{ padding: .68rem 2.1rem; }}

/* ---------- 日报正文：把 Markdown 的默认字号收回来 ---------- */
.stTabs .stMarkdown h1 {{ font-size: 1.5rem; letter-spacing: -.022em; margin: .2rem 0 .9rem; }}
.stTabs .stMarkdown h2 {{ font-size: 1.12rem; letter-spacing: -.015em; margin: 1.6rem 0 .6rem; }}
.stTabs .stMarkdown h3 {{ font-size: .98rem; margin: 1.2rem 0 .4rem; }}
.stTabs .stMarkdown li, .stTabs .stMarkdown p {{ color: #3A3A3C; line-height: 1.7; }}

hr {{ border: none; border-top: 1px solid var(--line); }}

/* ---------- 决策卡：整页唯一有重量的元素 ---------- */
.decision {{
    display: grid; grid-template-columns: 1fr auto; gap: 1.5rem 2.2rem; align-items: start;
    padding: 1.55rem 1.7rem; margin: .3rem 0 .7rem;
    border: 1px solid var(--line); border-radius: 18px; background: #fff;
    box-shadow: 0 1px 2px rgba(0,0,0,.04), 0 10px 28px rgba(0,0,0,.05);
    animation: enter .34s var(--ease) both;
}}
.decision.pass {{ border-color: rgba(29,122,62,.28); }}
.decision.hold {{ border-color: rgba(178,80,0,.30); }}
.d-head {{ display: flex; align-items: center; justify-content: space-between; gap: 1rem; }}
.d-verdict {{ font-size: .76rem; letter-spacing: .07em; color: var(--muted); text-transform: uppercase; }}
.pill {{ display: inline-flex; align-items: center; padding: .22rem .62rem; border-radius: 999px;
         font-size: .78rem; font-weight: 600; letter-spacing: .01em; }}
.pill-pass {{ background: rgba(29,122,62,.12); color: #1D7A3E; }}
.pill-hold {{ background: rgba(178,80,0,.13); color: #B25000; }}
.d-price {{ font-variant-numeric: tabular-nums; font-size: 3.1rem; line-height: 1;
            letter-spacing: -.032em; font-weight: 600; margin: .55rem 0 .35rem; }}
.d-price small {{ font-size: 1.05rem; font-weight: 500; color: var(--muted);
                  margin-left: .38rem; letter-spacing: 0; }}
.d-note {{ font-size: .86rem; color: var(--muted); line-height: 1.62; margin: 0; max-width: 34em; }}
.d-facts {{ display: grid; gap: .55rem; min-width: 11rem; }}
.fact {{ display: flex; justify-content: space-between; gap: 1rem; font-size: .85rem;
         padding-bottom: .55rem; border-bottom: 1px solid var(--line); }}
.fact:last-child {{ border-bottom: 0; padding-bottom: 0; }}
.fact b {{ font-variant-numeric: tabular-nums; font-weight: 600; }}
.num-down {{ color: #1D7A3E; }}
.num-up {{ color: #D70015; }}
@media (max-width: 640px) {{
    .decision {{ grid-template-columns: 1fr; }}
    .d-price {{ font-size: 2.6rem; }}
}}

/* ---------- 一个动效时刻，就这一个 ---------- */
@keyframes enter {{
    from {{ opacity: 0; transform: translateY(8px); }}
    to   {{ opacity: 1; transform: none; }}
}}
@media (prefers-reduced-motion: reduce) {{
    .hero {{ animation: none !important; }}
    .stButton > button, [data-testid="stFileUploaderDropzone"] {{ transition: none !important; }}
}}
</style>
"""


def inject() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def hero(title: str, subtitle: str) -> None:
    """首屏只留两行字：标题 + 一句说明。不放大段描述、不放个人信息。"""
    st.markdown(
        f"""
        <div class="hero">
          <!-- build:v0.3 -->
          <div class="hero-title">{title}</div>
          <p class="hero-sub">{subtitle}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def kpis(items: list[tuple[str, str, str]]) -> None:
    """items: [(标签, 数值, 单位), ...] —— 用排版分区，不用卡片。"""
    cells = "".join(
        f'<div class="kpi"><div class="kpi-label">{label}</div>'
        f'<div class="kpi-value">{value}<span class="kpi-unit">{unit}</span></div></div>'
        for label, value, unit in items
    )
    st.markdown(f'<div class="kpi-grid">{cells}</div>', unsafe_allow_html=True)


def decision_card(card: dict) -> None:
    """跟价决策卡：与 showcase 同一套语汇（结论 pill + 大数字 + 右侧事实列）。"""
    import html as _html

    ok = bool(card.get("可判定"))
    hold = ok and str(card.get("结论", "")) == "不跟"
    cls = "hold" if hold else "pass"
    pill_cls = "pill-hold" if hold else "pill-pass"

    if ok:
        verdict = "可以跟" if str(card.get("结论")) == "跟" else str(card.get("结论"))
        head = f'<span class="pill {pill_cls}">{_html.escape(verdict)}</span>'
        price = "{:,.0f}<small>元</small>".format(card["建议价"])
    else:
        head = '<span class="pill pill-hold">不能判定</span>'
        price = "—"

    note = _html.escape(str(card.get("原因", "")))

    if ok:
        save = card["当前每台"] - card["跟价后每台"]
        facts = [
            ("我的价", "{:,.0f}".format(card["我的价"]), ""),
            ("底价", "{:,.0f}".format(card["底价"]), ""),
            ("跟价后每台", "{:,.0f}".format(card["跟价后每台"]), "num-down"),
            ("比现在少赚" if save >= 0 else "比现在多赚", "{:,.0f}".format(abs(save)), "num-up"),
        ]
        facts_html = "".join(
            f'<div class="fact"><span>{k}</span><b class="{c}">{v}</b></div>' for k, v, c in facts
        )
    else:
        facts_html = (
            '<div class="fact"><span>成本</span><b>未提供</b></div>'
            '<div class="fact"><span>库存</span><b>未提供</b></div>'
        )

    st.markdown(
        f"""
        <div class="decision {cls}">
          <div>
            <div class="d-head"><span class="d-verdict">本轮结论</span>{head}</div>
            <div class="d-price">{price}</div>
            <p class="d-note">{note}</p>
          </div>
          <div class="d-facts">{facts_html}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
