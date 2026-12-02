"""数据来源层：把「价格数据从哪来」和「怎么分析」解耦。

为什么单独一层：
    分析逻辑（去重、历史比价、竞品横比、降价预警）是你真正的资产，
    它不应该被「数据是用 CSV 手填的，还是抓来的」绑死。
    换来源 = 换一个类，分析代码一行不动。

当前实现：
    CsvSource       —— 手工采价表（现在用的，零风险）
    DemoSource      —— 内置两天示例（网页演示用）
    Crawl4AISource  —— 网页抓取（可选依赖，默认不装；装了才启用）

关于 Crawl4AISource 的边界（面试要能讲清）：
    Crawl4AI 解决的是「怎么把网页变成干净 Markdown / 结构化数据」，
    以及反爬的分层回退（代理轮换、浏览器指纹、重试升级）。
    它不解决合规问题和登录态：
      - 淘宝、京东的商品页在登录后才完整，且有人机校验；
      - 平台《用户协议》禁止自动化抓取，这类数据不要用于对外产品。
    所以这个实现只建议用于「公开、无需登录、允许抓取」的页面，
    并且要在页面上明确标注数据来源与采集时间。

用法：
    from sources import CsvSource, DemoSource, collect
    rows = collect(CsvSource("sample_data/demo_day1.csv"))
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

# 与 monitor.py 的 FIELDS 保持一致（多一列少一列都会被表头识别判为异常）
FIELDS = [
    "商品编号", "商品标题", "手机型号", "商品规格", "商品价格",
    "价格类型", "商品链接", "采集时间", "数据来源", "备注", "竞品分组",
]


class DataSource(Protocol):
    """任何数据源只要实现 fetch()，就能接到分析层。"""

    name: str

    def fetch(self) -> list[dict]:
        ...


@dataclass
class CsvSource:
    """手工采价表。最稳的一条路，也是最容易讲清楚的一条。"""

    path: str | Path
    name: str = "手工 CSV"

    def fetch(self) -> list[dict]:
        raw = Path(self.path).read_bytes()
        # 编码探测顺序与 monitor.py 一致，避免两边行为不一致
        for enc in ("utf-8-sig", "utf-8", "gb18030", "cp936"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ValueError(f"无法识别编码：{self.path}")

        reader = csv.DictReader(io.StringIO(text))
        return [row for row in reader if any((v or "").strip() for v in row.values())]


@dataclass
class DemoSource:
    """内置示例：两天同样的两个商品，第一天到第二天降了 5.09%。"""

    day: int = 1
    base_dir: Path = Path(__file__).resolve().parent / "sample_data"
    name: str = "内置示例"

    def fetch(self) -> list[dict]:
        return CsvSource(self.base_dir / f"demo_day{self.day}.csv", self.name).fetch()


@dataclass
class Crawl4AISource:
    """网页抓取（可选）。需要先 pip install crawl4ai && playwright install chromium。

    这里只做一个最小可用版本：给定 URL 列表和 CSS 选择器，抓出价格与标题。
    真实使用还需要处理：登录态、分页、动态加载、限速。
    """

    urls: list[str]
    price_selector: str = ".price"
    title_selector: str = "h1"
    name: str = "网页抓取"

    def fetch(self) -> list[dict]:
        try:
            from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig
        except ImportError as exc:  # pragma: no cover - 取决于本地是否安装
            raise RuntimeError(
                "未安装 crawl4ai。启用网页抓取前先执行：\n"
                "  pip install crawl4ai\n"
                "  playwright install chromium"
            ) from exc

        import asyncio

        async def _run() -> list[dict]:
            browser = BrowserConfig(headless=True, verbose=False)
            run_cfg = CrawlerRunConfig(verbose=False)
            rows: list[dict] = []
            async with AsyncWebCrawler(config=browser) as crawler:
                for url in self.urls:
                    result = await crawler.arun(url=url, config=run_cfg)
                    if not result.success:
                        continue
                    price = _first_text(result, self.price_selector)
                    title = _first_text(result, self.title_selector)
                    rows.append({
                        "商品编号": url.rstrip("/").split("/")[-1][:32] or url,
                        "商品标题": title or result.metadata.get("title", "") or url,
                        "商品价格": price,
                        "商品链接": url,
                        "采集时间": _now(),
                        "数据来源": "网页抓取",
                        "备注": "自动抓取，需人工复核",
                    })
            return rows

        return asyncio.run(_run())


def _first_text(result, selector: str) -> str:
    """从抓取结果里按选择器取第一段文本；取不到返回空串。"""
    html = getattr(result, "html", "") or ""
    if not html:
        return ""
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        return ""
    node = BeautifulSoup(html, "lxml").select_one(selector)
    return node.get_text(strip=True) if node else ""


def _now() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def collect(source: DataSource) -> list[dict]:
    """统一入口：不管什么来源，都返回符合 FIELDS 的行。"""
    rows = source.fetch()
    cleaned = []
    for row in rows:
        cleaned.append({k: (row.get(k) or "").strip() for k in FIELDS})
    return cleaned


def rows_to_csv(rows: list[dict]) -> bytes:
    """转成 monitor.py 能吃的 CSV（utf-8-sig，Excel 打开不乱码）。"""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


if __name__ == "__main__":
    for src in (DemoSource(day=1), DemoSource(day=2)):
        rows = collect(src)
        print(f"{src.name} day{src.day}: {len(rows)} 行, "
              f"{rows[0]['商品编号']} = {rows[0]['商品价格']} 元")
