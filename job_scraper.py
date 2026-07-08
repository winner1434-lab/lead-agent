"""
職缺爬蟲：搜尋招募網站上，特定公司是否正在招募 CRM / 客服 / MarTech 相關職位。

⚠️ 重要提醒：
104、1111、CakeResume 等網站的 HTML 結構會不定期改版，且部分平台
提供官方「企業/職缺搜尋 API」或允許透過關鍵字搜尋頁直接查詢。
正式上線前請：
  1. 先檢查目標網站的 robots.txt 與服務條款是否允許程式化存取，
     優先使用官方 API（若有提供）。
  2. 用瀏覽器開發者工具確認目前的 CSS selector，填入下方
     SITE_CONFIGS，而不要直接假設本檔案的 selector 永遠有效。
  3. 保留 delay_seconds 節流，避免高頻率請求。

本檔案提供的是「可運作的架構」，實際 selector 需依照你要串接
的招募網站現況調整測試後再上線。
"""
import time
import logging
import requests
from bs4 import BeautifulSoup
import yaml
from pathlib import Path

logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; LeadResearchBot/1.0; contact=you@yourcompany.com)"
}

_CONFIG_PATH = Path(__file__).resolve().parent.parent.parent / "config" / "keywords.yaml"

# 每個招募網站的搜尋 URL 樣板與結果列表的 CSS selector。
# 這裡先放一個「通用範例」設定，實際上線時請依照你要用的網站更新。
SITE_CONFIGS = {
    "example_job_board": {
        "search_url_template": "https://example-job-board.com/search?q={company_name}",
        "result_item_selector": ".job-card",
        "title_selector": ".job-title",
        "company_selector": ".company-name",
    }
    # 可依需求加入 "104": {...}, "1111": {...}, "cakeresume": {...}
}


def _load_job_keywords() -> dict:
    with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)["job_titles"]


def _classify_title(title: str, keywords: dict) -> list:
    """比對職缺標題屬於哪個類別（crm / customer_service / martech）"""
    matched = []
    title_lower = title.lower()
    for category, kw_list in keywords.items():
        if any(kw.lower() in title_lower for kw in kw_list):
            matched.append(category)
    return matched


def search_jobs_for_company(company_name: str, site_key: str = "example_job_board",
                             delay_seconds: float = 2.0, timeout: int = 10) -> dict:
    """
    回傳:
    {
        "hiring_crm": bool,
        "hiring_customer_service": bool,
        "hiring_martech": bool,
        "matched_titles": [str, ...],
        "error": str | None
    }
    """
    keywords = _load_job_keywords()
    result = {
        "hiring_crm": False,
        "hiring_customer_service": False,
        "hiring_martech": False,
        "matched_titles": [],
        "error": None,
    }

    config = SITE_CONFIGS.get(site_key)
    if not config:
        result["error"] = f"未設定站台 {site_key} 的 selector，請先於 SITE_CONFIGS 補上設定"
        return result

    url = config["search_url_template"].format(company_name=company_name)

    try:
        time.sleep(delay_seconds)
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "lxml")

        items = soup.select(config["result_item_selector"])
        for item in items:
            title_el = item.select_one(config["title_selector"])
            if not title_el:
                continue
            title = title_el.get_text(strip=True)
            categories = _classify_title(title, keywords)
            if categories:
                result["matched_titles"].append(title)
                if "crm" in categories:
                    result["hiring_crm"] = True
                if "customer_service" in categories:
                    result["hiring_customer_service"] = True
                if "martech" in categories:
                    result["hiring_martech"] = True

    except requests.RequestException as e:
        result["error"] = str(e)
        logger.warning("職缺搜尋失敗 %s: %s", company_name, e)

    return result


if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO)
    name = sys.argv[1] if len(sys.argv) > 1 else "測試公司"
    print(search_jobs_for_company(name))
