"""
規則計分引擎：唯一負責「算分」的地方。
AI 與爬蟲只負責提供事實標籤（true/false, 0-10, yes/likely/no），
所有加權邏輯都在這裡，方便日後回測調整權重而不用碰 Prompt。
"""
import yaml
from pathlib import Path

_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "weights.yaml"


def load_weights() -> dict:
    with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _score_firmographic(lead: dict, w: dict) -> float:
    score = 0
    employees = lead.get("employees") or 0
    if employees > 500:
        score += w["employees_gt_500"]
    elif employees >= 100:
        score += w["employees_100_500"]
    elif employees > 0:
        score += w["employees_lt_50"]

    website = lead.get("website_scan", {}) or {}
    if lead.get("has_app"):
        score += w["has_app"]
    if website.get("has_line_oa"):
        score += w["has_line_oa"]
    if website.get("has_membership"):
        score += w["has_membership"]
    if website.get("has_crm_or_martech"):
        score += w["has_crm"]
    if website.get("has_ecommerce"):
        score += w["has_ecommerce"]

    return score


def _score_buying_signal(lead: dict, w: dict) -> float:
    score = 0
    jobs = lead.get("jobs", {}) or {}
    news = lead.get("news", {}) or {}

    if jobs.get("hiring_crm"):
        score += w["hiring_crm"]
    if jobs.get("hiring_customer_service"):
        score += w["hiring_customer_service"]
    if news.get("fundraising"):
        score += w["fundraising"]
    if news.get("expansion"):
        score += w["overseas_expansion"]
    if news.get("digital_transformation"):
        score += w["ai_news"]

    return score


def _score_pain(lead: dict, w: dict) -> float:
    ai = lead.get("ai_analysis", {}) or {}
    cs_volume = ai.get("customer_service_volume", 0) or 0
    faq_volume = ai.get("faq_volume", 0) or 0
    return (cs_volume * w["customer_service_volume_multiplier"]
            + faq_volume * w["faq_volume_multiplier"])


def _score_digital(lead: dict, w: dict) -> float:
    ai = lead.get("ai_analysis", {}) or {}
    maturity = ai.get("digital_maturity", "unknown")
    return w.get(maturity, w.get("unknown", 0))


def _score_contact(lead: dict, w: dict) -> float:
    score = 0
    contacts = lead.get("contacts", {}) or {}
    if contacts.get("found_ceo"):
        score += w["found_ceo"]
    if contacts.get("found_cmo"):
        score += w["found_cmo"]
    if contacts.get("found_crm_manager"):
        score += w["found_crm_manager"]
    if contacts.get("email_verified"):
        score += w["email_verified"]
    if contacts.get("has_linkedin"):
        score += w["has_linkedin"]
    return score


def compute_score(lead: dict, weights: dict = None) -> dict:
    """
    lead 預期結構範例：
    {
        "name": "測試電商公司",
        "employees": 300,
        "has_app": True,
        "website_scan": {...},   # 來自 website_scanner.py
        "jobs": {...},           # 來自 job_scraper.py
        "news": {...},           # 來自 news_scraper.py
        "ai_analysis": {...},    # 來自 analyzer.py
        "contacts": {...},       # 來自你自己的聯絡人搜尋流程
    }

    回傳:
    {
        "breakdown": {"firmographic": .., "buying_signal": .., ...},
        "normalized": {"firmographic": 0-100, ...},
        "final_score": float,
        "priority": "high" / "medium" / "low" / "none"
    }
    """
    weights = weights or load_weights()

    raw = {
        "firmographic": _score_firmographic(lead, weights["firmographic"]),
        "buying_signal": _score_buying_signal(lead, weights["buying_signal"]),
        "pain": _score_pain(lead, weights["pain"]),
        "digital": _score_digital(lead, weights["digital_maturity"]),
        "contact": _score_contact(lead, weights["contact"]),
    }

    max_scores = weights["category_max_scores"]
    normalized = {
        k: min(100, round(100 * raw[k] / max_scores[k], 1)) if max_scores.get(k) else 0
        for k in raw
    }

    cat_weights = weights["category_weights"]
    final_score = round(sum(normalized[k] * cat_weights[k] for k in normalized), 1)

    thresholds = weights["thresholds"]
    if final_score >= thresholds["high_priority"]:
        priority = "high"
    elif final_score >= thresholds["medium_priority"]:
        priority = "medium"
    elif final_score >= thresholds["low_priority"]:
        priority = "low"
    else:
        priority = "none"

    return {
        "breakdown": raw,
        "normalized": normalized,
        "final_score": final_score,
        "priority": priority,
    }


if __name__ == "__main__":
    sample_lead = {
        "name": "測試電商公司",
        "employees": 300,
        "has_app": True,
        "website_scan": {"has_line_oa": True, "has_ecommerce": True, "has_membership": True},
        "jobs": {"hiring_crm": True},
        "news": {"expansion": True},
        "ai_analysis": {"customer_service_volume": 9, "faq_volume": 8, "digital_maturity": "high"},
        "contacts": {"found_crm_manager": True, "email_verified": True},
    }
    import json
    print(json.dumps(compute_score(sample_lead), ensure_ascii=False, indent=2))
