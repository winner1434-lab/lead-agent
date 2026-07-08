"""
名單發掘（Company Discovery）：這是取代「手動維護 companies.csv」的關鍵模組。

資料來源：經濟部商業發展署「商工行政資料開放平臺」，公開的 OData 風格 API，
不需申請金鑰即可查詢（截至撰寫時已於 data.gov.tw 公開文件確認端點格式）：

  範例（F 開頭的細項營業項目代碼 —— 零售、批發、餐飲業）：
  https://data.gcis.nat.gov.tw/od/data/api/C8782705-DA48-4897-8537-9F7B0FC463EF
      ?$format=json&$filter=Business_Item eq F101040&$skip=0&$top=50

  欄位：
    Business_Accounting_NO -> 統一編號
    Company_Name           -> 公司名稱
    Company_Location       -> 公司地址
    Capital_Stock_Amount   -> 資本總額

不同「行業別分類」（F零售批發餐飲、I資訊服務、J文化運動休閒服務…等）
各自有獨立的 resource_id，需要到 data.gov.tw 搜尋「公司登記(依營業項目別)」
系列資料集，找到你想鎖定的產業對應的 resource_id 與允許查詢的代碼開頭。
本檔案的 config/industries.yaml 已預留設定格式，找到新的 resource_id 後
直接加進去即可，不需要改程式碼。

⚠️ 若查詢量很大（例如要跑全台灣某個大分類的所有公司），該平臺文件提到
高流量介接需要填寫「使用告知書」並提供外部 IP 做白名單設定，請參考
https://data.gcis.nat.gov.tw/od/rule 的說明，避免無預警被限流。
"""
import time
import logging
import requests

logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; LeadResearchBot/1.0; contact=you@yourcompany.com)"
}


def discover_by_business_item_code(resource_id: str, business_item_code: str,
                                    top: int = 50, skip: int = 0,
                                    delay_seconds: float = 2.0, timeout: int = 15) -> list:
    """
    依「營業項目代碼」查詢核准設立的公司清單。

    回傳:
    [
        {"name": str, "tax_id": str, "address": str, "capital": float},
        ...
    ]
    """
    url = f"https://data.gcis.nat.gov.tw/od/data/api/{resource_id}"
    params = {
        "$format": "json",
        "$filter": f"Business_Item eq {business_item_code}",
        "$skip": skip,
        "$top": top,
    }

    time.sleep(delay_seconds)
    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, ValueError) as e:
        logger.warning("名單發掘 API 查詢失敗 (code=%s): %s", business_item_code, e)
        return []

    # 部分 OData 端點會包成 {"data": [...]}，部分直接回傳 list，兩種都相容
    records = data.get("data", data) if isinstance(data, dict) else data

    companies = []
    for row in records:
        companies.append({
            "name": row.get("Company_Name", "").strip(),
            "tax_id": row.get("Business_Accounting_NO", ""),
            "address": row.get("Company_Location", ""),
            "capital": row.get("Capital_Stock_Amount"),
        })
    return companies


def discover_by_industries(industry_configs: list, per_code_limit: int = 50,
                            delay_seconds: float = 2.0) -> list:
    """
    industry_configs 範例（來自 config/industries.yaml）：
    [
        {"resource_id": "C8782705-DA48-4897-8537-9F7B0FC463EF", "code": "F101040", "label": "零售業"},
        ...
    ]
    回傳去重後（依統編）的公司清單。
    """
    seen_tax_ids = set()
    all_companies = []

    for cfg in industry_configs:
        logger.info("查詢產業別：%s (%s)", cfg.get("label", cfg["code"]), cfg["code"])
        companies = discover_by_business_item_code(
            cfg["resource_id"], cfg["code"], top=per_code_limit, delay_seconds=delay_seconds
        )
        for c in companies:
            if c["tax_id"] and c["tax_id"] not in seen_tax_ids:
                seen_tax_ids.add(c["tax_id"])
                c["source_industry"] = cfg.get("label", cfg["code"])
                all_companies.append(c)

    logger.info("名單發掘完成，共取得 %d 家去重後的公司", len(all_companies))
    return all_companies


def resolve_domain_google_cse(company_name: str, api_key: str = None, cx: str = None,
                               delay_seconds: float = 1.0, timeout: int = 10) -> str:
    """
    用 Google Custom Search JSON API 猜測公司官網網域（選用，需要自行申請
    GOOGLE_CSE_API_KEY 與 GOOGLE_CSE_CX：https://programmablesearchengine.google.com/）。

    這是官方 API，比直接爬搜尋引擎結果頁更穩定、更不容易觸犯服務條款。
    若沒有設定金鑰，回傳 None，讓 pipeline 改用「公司名稱」本身當作暫時識別，
    後續可以在 CRM 裡由業務手動補上正確網址。
    """
    import os
    api_key = api_key or os.environ.get("GOOGLE_CSE_API_KEY")
    cx = cx or os.environ.get("GOOGLE_CSE_CX")
    if not api_key or not cx:
        logger.info("未設定 GOOGLE_CSE_API_KEY / GOOGLE_CSE_CX，略過網域自動解析")
        return None

    time.sleep(delay_seconds)
    try:
        resp = requests.get(
            "https://www.googleapis.com/customsearch/v1",
            params={"key": api_key, "cx": cx, "q": f"{company_name} 官方網站"},
            timeout=timeout,
        )
        resp.raise_for_status()
        items = resp.json().get("items", [])
        if items:
            from urllib.parse import urlparse
            return urlparse(items[0]["link"]).netloc
    except (requests.RequestException, ValueError, KeyError) as e:
        logger.warning("網域解析失敗 (%s): %s", company_name, e)

    return None


if __name__ == "__main__":
    import sys
    import json as _json
    logging.basicConfig(level=logging.INFO)
    # 範例：零售業 F101040（實際上線請依 config/industries.yaml 設定）
    resource_id = sys.argv[1] if len(sys.argv) > 1 else "C8782705-DA48-4897-8537-9F7B0FC463EF"
    code = sys.argv[2] if len(sys.argv) > 2 else "F101040"
    result = discover_by_business_item_code(resource_id, code, top=5)
    print(_json.dumps(result, ensure_ascii=False, indent=2))
