"""
新聞信號爬蟲：搜尋公司相關新聞，判斷是否有募資、展店、
數位轉型等 Buying Signal。

建議實作方式（依優先順序）：
  1. Google News RSS（合法、免費、結構穩定）：
     https://news.google.com/rss/search?q={公司名}+募資&hl=zh-TW&gl=TW
  2. 特定媒體（動腦、數位時代、Cnews 等）的官方 RSS
  3. 新聞聚合 API（如有預算，NewsAPI 等付費服務結構更穩定）

本檔案示範用 Google News RSS，因為它是公開、允許程式化存取的
標準 RSS feed，不需另外談授權，且不易因網站改版而失效。
"""
import time
import logging
import requests
import xml.etree.ElementTree as ET
import yaml
from pathlib import Path
from urllib.parse import quote

logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; LeadResearchBot/1.0; contact=you@yourcompany.com)"
}

_CONFIG_PATH = Path(__file__).resolve().parent.parent.parent / "config" / "keywords.yaml"

GOOGLE_NEWS_RSS = "https://news.google.com/rss/search?q={query}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"


def _load_news_keywords() -> dict:
    with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)["news_signals"]


def _fetch_rss(query: str, delay_seconds: float, timeout: int) -> list:
    """回傳新聞標題清單"""
    url = GOOGLE_NEWS_RSS.format(query=quote(query))
    time.sleep(delay_seconds)
    resp = requests.get(url, headers=HEADERS, timeout=timeout)
    resp.raise_for_status()
    root = ET.fromstring(resp.content)
    titles = [item.findtext("title") or "" for item in root.iter("item")]
    return titles


def search_news_for_company(company_name: str, delay_seconds: float = 2.0,
                             timeout: int = 10, max_titles: int = 30) -> dict:
    """
    回傳:
    {
        "fundraising": bool,
        "expansion": bool,
        "digital_transformation": bool,
        "matched_titles": [str, ...],
        "error": str | None
    }
    """
    keywords = _load_news_keywords()
    result = {
        "fundraising": False,
        "expansion": False,
        "digital_transformation": False,
        "matched_titles": [],
        "error": None,
    }

    try:
        titles = _fetch_rss(company_name, delay_seconds, timeout)[:max_titles]
        for title in titles:
            for category, kw_list in keywords.items():
                if any(kw in title for kw in kw_list):
                    result[category] = True
                    if title not in result["matched_titles"]:
                        result["matched_titles"].append(title)
    except (requests.RequestException, ET.ParseError) as e:
        result["error"] = str(e)
        logger.warning("新聞搜尋失敗 %s: %s", company_name, e)

    return result


if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO)
    name = sys.argv[1] if len(sys.argv) > 1 else "測試公司"
    print(search_news_for_company(name))
