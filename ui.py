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
    margin-bottom: 2.5rem; border-bottom: 1px solid var(--line);
    padding-bottom: 1.8rem;
    animation: enter .34s var(--ease) both;
}}
.hero-title {{
    font-size: 2.85rem; font-weight: 600; letter-spacing: -.032em; line-height: 1.07;
    margin: 0 0 .85rem 0; color: var(--ink);
}}
.hero-sub {{
    font-size: 1.05rem; line-height: 1.62; color: var(--muted);
    margin: 0 0 1.1rem 0; max-width: 34em;
}}
.hero-meta {{ font-size: .86rem; color: var(--muted); letter-spacing: .005em; }}
.chip-row {{ display: flex; gap: .55rem; flex-wrap: wrap; margin-top: 1.15rem; }}
.chip {{ font-size: .78rem; color: var(--muted); }}
.chip + .chip::before {{ content: "·"; margin-right: .55rem; color: rgba(0,0,0,.22); }}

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


def hero(title: str, subtitle: str, meta: str, chips: list[str]) -> None:
    chips_html = "".join(f'<span class="chip">{c}</span>' for c in chips)
    st.markdown(
        f"""
        <div class="hero">
          <div class="hero-title">{title}</div>
          <p class="hero-sub">{subtitle}</p>
          <div class="hero-meta">{meta}</div>
          <div class="chip-row">{chips_html}</div>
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
