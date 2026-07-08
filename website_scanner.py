"""
官網掃描器：抓取公司首頁 HTML，用「特徵字串比對」判斷是否具備
LINE 官方帳號、CRM/MarTech 工具、電商、會員系統等訊號。

這一層完全不需要 AI，用規則比對就能穩定判斷，成本最低，
所以放在 pipeline 最前面，先過濾掉明顯不合格的名單。
"""
import time
import logging
import requests
import yaml
from pathlib import Path

logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; LeadResearchBot/1.0; contact=you@yourcompany.com)"
}

_CONFIG_PATH = Path(__file__).resolve().parent.parent.parent / "config" / "keywords.yaml"


def _load_signatures() -> dict:
    with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)["website_signatures"]


def scan_website(url: str, delay_seconds: float = 2.0, timeout: int = 10) -> dict:
    """
    回傳:
    {
        "reachable": bool,
        "has_line_oa": bool,
        "has_crm_or_martech": bool,
        "has_ecommerce": bool,
        "has_membership": bool,
        "error": str | None
    }

    注意：實際部署前請確認目標網站的 robots.txt 與服務條款允許爬取，
    並保留合理的請求間隔（delay_seconds），避免對對方伺服器造成負擔。
    """
    signatures = _load_signatures()
    result = {
        "reachable": False,
        "has_line_oa": False,
        "has_crm_or_martech": False,
        "has_ecommerce": False,
        "has_membership": False,
        "error": None,
    }

    if not url.startswith("http"):
        url = "https://" + url

    try:
        time.sleep(delay_seconds)  # 節流，避免過度頻繁請求
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        resp.raise_for_status()
        html_lower = resp.text.lower()
        result["reachable"] = True

        result["has_line_oa"] = any(sig in html_lower for sig in signatures["line_oa"])
        result["has_crm_or_martech"] = any(sig in html_lower for sig in signatures["crm_or_martech"])
        result["has_ecommerce"] = any(sig in html_lower for sig in signatures["ecommerce"])
        result["has_membership"] = any(sig in html_lower for sig in signatures["membership"])

    except requests.RequestException as e:
        result["error"] = str(e)
        logger.warning("網站掃描失敗 %s: %s", url, e)

    return result


if __name__ == "__main__":
    # 簡單自我測試（實際使用時換成真實網址）
    import sys
    logging.basicConfig(level=logging.INFO)
    test_url = sys.argv[1] if len(sys.argv) > 1 else "https://example.com"
    print(scan_website(test_url))
