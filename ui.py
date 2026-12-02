"""界面层：把 Streamlit 默认样式换掉，做成「深色玻璃 + 流光」的观感。

为什么不用 rareui / shadcn 那些组件：
    Rare UI 是 React + Tailwind + Motion 的 shadcn 注册表，组件是 JSX，
    Streamlit 的页面是 Python 渲染的，直接塞不进去。要在 Streamlit 里用它们，
    得自己写一个 Streamlit Component 再打包发布，成本远超收益。
    所以这里只借它的视觉语言（玻璃卡片、渐变描边、流动光晕、数字滚动感），
    用纯 CSS 实现——没有依赖、不会因为 Streamlit 升级就崩。

注意：所有样式都挂在自建的 class 上（.hero / .kpi / .chip），
只有按钮和标签页动了 Streamlit 的内部选择器，那部分是唯一可能随版本失效的地方。
"""

from __future__ import annotations

import streamlit as st

# 主色：靛蓝 → 青色，和「价格监控」的冷色调匹配
GRAD = "linear-gradient(120deg, #6366F1 0%, #22D3EE 45%, #A78BFA 100%)"

CSS = f"""
<style>
/* ---------- 全局底色：深色 + 两团流动光晕 ---------- */
[data-testid="stAppViewContainer"] {{
    background:
        radial-gradient(900px 600px at 12% -8%, rgba(99,102,241,.28), transparent 60%),
        radial-gradient(820px 620px at 88% 4%, rgba(34,211,238,.20), transparent 62%),
        radial-gradient(700px 500px at 50% 110%, rgba(167,139,250,.16), transparent 60%),
        #0A0E17;
    background-attachment: fixed;
}}
[data-testid="stHeader"] {{ background: transparent; }}
[data-testid="stSidebar"] {{
    background: rgba(13,18,30,.86);
    border-right: 1px solid rgba(148,163,184,.14);
    backdrop-filter: blur(12px);
}}
.block-container {{ padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1180px; }}

/* ---------- 正文与标题 ---------- */
html, body, [class*="css"] {{
    font-family: "Segoe UI", "Microsoft YaHei", system-ui, -apple-system, sans-serif;
    color: #E6EDF7;
}}
h1, h2, h3 {{ color: #F1F5FF; letter-spacing: -0.02em; }}
p, li, span, label {{ color: #C7D2E4; }}

/* ---------- 首屏 HERO ---------- */
.hero {{
    position: relative;
    padding: 34px 38px;
    border-radius: 22px;
    background: linear-gradient(160deg, rgba(30,41,59,.72), rgba(15,23,42,.55));
    border: 1px solid rgba(148,163,184,.18);
    box-shadow: 0 24px 60px -30px rgba(0,0,0,.9), inset 0 1px 0 rgba(255,255,255,.06);
    overflow: hidden;
    animation: rise .7s cubic-bezier(.22,1,.36,1) both;
}}
.hero::before {{
    content: ""; position: absolute; inset: -2px; border-radius: 24px; z-index: -1;
    background: {GRAD}; opacity: .22; filter: blur(26px);
    animation: breathe 7s ease-in-out infinite;
}}
.hero-title {{
    font-size: 2.35rem; font-weight: 800; line-height: 1.15; margin: 0 0 10px 0;
    background: {GRAD}; -webkit-background-clip: text; background-clip: text;
    -webkit-text-fill-color: transparent; background-size: 200% 200%;
    animation: shift 9s ease infinite;
}}
.hero-sub {{ font-size: 1rem; color: #A8B6CC; margin: 0 0 16px 0; line-height: 1.7; }}
.hero-meta {{ font-size: .9rem; color: #8FA0BA; }}

/* ---------- 标签 chip ---------- */
.chip-row {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }}
.chip {{
    font-size: .78rem; padding: 5px 11px; border-radius: 999px;
    color: #CBD5E1; background: rgba(148,163,184,.10);
    border: 1px solid rgba(148,163,184,.22);
    transition: color .18s ease, border-color .18s ease, background-color .18s ease;
}}
@media (hover: hover) and (pointer: fine) {{
    .chip:hover {{ color: #fff; border-color: rgba(34,211,238,.55); background: rgba(34,211,238,.12); }}
}}

/* ---------- KPI 卡片 ---------- */
.kpi-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin: 18px 0 6px 0; }}
.kpi {{
    position: relative; padding: 18px 20px; border-radius: 16px;
    background: linear-gradient(160deg, rgba(30,41,59,.66), rgba(15,23,42,.5));
    border: 1px solid rgba(148,163,184,.16);
    transition: transform .18s cubic-bezier(.23,1,.32,1), border-color .18s cubic-bezier(.23,1,.32,1), box-shadow .18s cubic-bezier(.23,1,.32,1);
    animation: rise .6s cubic-bezier(.23,1,.32,1) both;
}}
.kpi:nth-child(2) {{ animation-delay: 40ms; }}
.kpi:nth-child(3) {{ animation-delay: 80ms; }}
.kpi:nth-child(4) {{ animation-delay: 120ms; }}
@media (hover: hover) and (pointer: fine) {{
    .kpi:hover {{
        transform: translateY(-4px);
        border-color: rgba(34,211,238,.45);
        box-shadow: 0 18px 40px -22px rgba(34,211,238,.55);
    }}
}}
.kpi-label {{ font-size: .78rem; color: #8FA0BA; margin-bottom: 8px; letter-spacing: .04em; }}
.kpi-value {{
    font-size: 1.9rem; font-weight: 800; line-height: 1;
    background: {GRAD}; -webkit-background-clip: text; background-clip: text;
    -webkit-text-fill-color: transparent;
}}
.kpi-unit {{ font-size: .8rem; color: #7C8CA6; margin-left: 4px; -webkit-text-fill-color: #7C8CA6; }}
@media (max-width: 900px) {{ .kpi-grid {{ grid-template-columns: repeat(2, 1fr); }} }}

/* ---------- 按钮：渐变主按钮 ---------- */
.stButton > button {{
    border-radius: 14px; border: 1px solid rgba(148,163,184,.28);
    background: rgba(30,41,59,.6); color: #E6EDF7;
    padding: .62rem 1.1rem; font-weight: 600; letter-spacing: .01em;
    transition: transform .16s cubic-bezier(.23,1,.32,1), box-shadow .16s cubic-bezier(.23,1,.32,1), border-color .16s cubic-bezier(.23,1,.32,1);
}}
@media (hover: hover) and (pointer: fine) {{
    .stButton > button:hover {{ transform: translateY(-2px); border-color: rgba(34,211,238,.5); }}
}}
.stButton > button[kind="primary"] {{
    background: {GRAD}; background-size: 180% 180%;
    border: none; color: #06121F; font-weight: 800;
    box-shadow: 0 16px 38px -18px rgba(99,102,241,.85);
    animation: shift 8s ease infinite;
}}
@media (hover: hover) and (pointer: fine) {{
    .stButton > button[kind="primary"]:hover {{
        transform: translateY(-2px);
        box-shadow: 0 22px 48px -18px rgba(34,211,238,.75);
    }}
}}

/* ---------- 标签页 ---------- */
.stTabs [data-baseweb="tab-list"] {{ gap: 6px; border-bottom: 1px solid rgba(148,163,184,.16); }}
.stTabs [data-baseweb="tab"] {{
    border-radius: 10px 10px 0 0; padding: 8px 16px; color: #8FA0BA;
    transition: color .16s ease, background-color .16s ease;
}}
.stTabs [aria-selected="true"] {{ color: #22D3EE; background: rgba(34,211,238,.08); }}
.stTabs [data-baseweb="tab-highlight"] {{ background: {GRAD}; }}

/* ---------- 上传区 / 提示条 ---------- */
[data-testid="stFileUploaderDropzone"] {{
    border: 1px dashed rgba(148,163,184,.35); border-radius: 14px;
    background: rgba(15,23,42,.45); transition: border-color .18s ease, background-color .18s ease;
}}
@media (hover: hover) and (pointer: fine) {{
    [data-testid="stFileUploaderDropzone"]:hover {{ border-color: rgba(34,211,238,.55); }}
}}
[data-testid="stFileUploaderDropzone"] small,
[data-testid="stFileUploaderDropzone"] span {{ color: #8FA0BA !important; }}

/* 提示条：深色底，避免白底白字 */
[data-testid="stAlert"] {{
    background: rgba(30,41,59,.72) !important;
    border: 1px solid rgba(148,163,184,.22) !important;
    border-left: 3px solid #22D3EE !important;
    border-radius: 12px !important;
}}
[data-testid="stAlert"] p, [data-testid="stAlert"] span, [data-testid="stAlert"] div {{
    color: #D7E2F2 !important;
}}

hr {{ border-color: rgba(148,163,184,.14) !important; }}
[data-testid="stCode"] {{ background: rgba(13,18,30,.7); border-radius: 12px; }}

/* ---------- 报告区 ---------- */
.report-wrap {{
    margin-top: 8px; padding: 22px 26px; border-radius: 18px;
    background: rgba(13,18,30,.62);
    border: 1px solid rgba(148,163,184,.14);
    box-shadow: inset 0 1px 0 rgba(255,255,255,.04);
}}

/* ---------- 动画 ---------- */
@keyframes rise {{ from {{ opacity: 0; transform: translateY(14px); }} to {{ opacity: 1; transform: none; }} }}
@keyframes shift {{ 0%,100% {{ background-position: 0% 50%; }} 50% {{ background-position: 100% 50%; }} }}
@keyframes breathe {{ 0%,100% {{ opacity: .16; }} 50% {{ opacity: .30; }} }}
@keyframes fade {{ from {{ opacity: 0; }} to {{ opacity: 1; }} }}

/* 减弱动态：保留「淡入」帮理解，去掉位移与循环动画 */
@media (prefers-reduced-motion: reduce) {{
    .hero, .kpi {{ animation: fade .45s ease both !important; }}
    .hero::before, .hero-title, .stButton > button, .stButton > button[kind="primary"] {{ animation: none !important; }}
    .chip, .kpi, .stButton > button, [data-testid="stFileUploaderDropzone"] {{ transition: none !important; }}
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
    """items: [(标签, 数值, 单位), ...]"""
    cards = "".join(
        f'<div class="kpi"><div class="kpi-label">{label}</div>'
        f'<div class="kpi-value">{value}<span class="kpi-unit">{unit}</span></div></div>'
        for label, value, unit in items
    )
    st.markdown(f'<div class="kpi-grid">{cards}</div>', unsafe_allow_html=True)


def section(title: str) -> None:
    st.markdown(
        f'<div style="margin:26px 0 10px 0;font-size:.82rem;letter-spacing:.12em;'
        f'color:#7C8CA6;text-transform:uppercase;">{title}</div>',
        unsafe_allow_html=True,
    )
