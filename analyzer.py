"""
AI 判讀層：這一層只負責「觀察並回答結構化標籤」，完全不算分。
真正的計分邏輯都在 scorer.py，這樣同一家公司不會因為 AI
每次措辭不同而拿到不同分數（穩定性 + 可調整性 + 可驗證性）。
"""
import json
import logging
import os
from anthropic import Anthropic
from tenacity import retry, stop_after_attempt, wait_exponential

logger = logging.getLogger(__name__)

MODEL = "claude-sonnet-4-6"

ANALYSIS_PROMPT_TEMPLATE = """你是一位 B2B 業務開發研究員。根據以下公司的原始資料，
判斷這家公司的數位成熟度與潛在痛點。只回傳一個 JSON 物件，不要有任何其他文字、
不要用 markdown code fence 包起來。

公司原始資料：
{company_data}

請輸出以下格式的 JSON（欄位務必完整）：
{{
  "has_line": true/false,
  "has_crm": "yes/likely/no/unknown",
  "has_cdp": "yes/likely/no/unknown",
  "membership_program": true/false,
  "ecommerce": true/false,
  "customer_service_volume": 0-10 的整數,
  "faq_volume": 0-10 的整數,
  "digital_maturity": "high/medium/low",
  "reasoning": "一到兩句話說明你判斷的依據"
}}
"""


def _strip_code_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        lines = [l for l in lines if not l.strip().startswith("```")]
        text = "\n".join(lines)
    return text.strip()


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def analyze_company(company_data: dict, api_key: str = None) -> dict:
    """
    呼叫 Claude API，回傳結構化 JSON。
    company_data 建議包含：公司名稱、官網掃描結果、職缺結果、新聞結果等，
    讓 AI 有足夠上下文做綜合判斷（例如：官網沒抓到會員系統關鍵字，
    但新聞提到「即將推出會員制度」，AI 可以判斷為 likely）。
    """
    client = Anthropic(api_key=api_key or os.environ.get("ANTHROPIC_API_KEY"))

    prompt = ANALYSIS_PROMPT_TEMPLATE.format(
        company_data=json.dumps(company_data, ensure_ascii=False, indent=2)
    )

    response = client.messages.create(
        model=MODEL,
        max_tokens=600,
        messages=[{"role": "user", "content": prompt}],
    )

    raw_text = "".join(
        block.text for block in response.content if getattr(block, "type", None) == "text"
    )
    cleaned = _strip_code_fence(raw_text)

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        logger.error("AI 回傳無法解析為 JSON，原始內容：%s", raw_text)
        # 容錯：回傳保守的預設值，讓 pipeline 不會整個中斷
        parsed = {
            "has_line": False,
            "has_crm": "unknown",
            "has_cdp": "unknown",
            "membership_program": False,
            "ecommerce": False,
            "customer_service_volume": 0,
            "faq_volume": 0,
            "digital_maturity": "unknown",
            "reasoning": "AI 回傳格式無法解析，使用保守預設值",
        }

    return parsed


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    sample = {
        "name": "測試電商公司",
        "website_scan": {"has_line_oa": True, "has_ecommerce": True, "has_membership": True},
        "news": {"expansion": True, "matched_titles": ["測試電商公司宣布海外拓點計畫"]},
    }
    print(analyze_company(sample))
