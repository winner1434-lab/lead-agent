"""
通知模組：高優先名單自動推送到 Slack，並提供 CRM 串接的擴充點。
兩者都用環境變數控制是否啟用，未設定就自動略過（不會噴錯中斷 pipeline）。
"""
import os
import logging
import requests

logger = logging.getLogger(__name__)


def send_slack_notification(lead: dict, score_result: dict, webhook_url: str = None) -> bool:
    webhook_url = webhook_url or os.environ.get("SLACK_WEBHOOK_URL")
    if not webhook_url:
        logger.info("未設定 SLACK_WEBHOOK_URL，略過 Slack 通知")
        return False

    text = (
        f"🎯 *新高分名單：{lead.get('name')}*\n"
        f"分數：*{score_result['final_score']}* ({score_result['priority']})\n"
        f"官網：{lead.get('domain', '無')}\n"
        f"細項：{score_result['normalized']}"
    )

    try:
        resp = requests.post(webhook_url, json={"text": text}, timeout=5)
        resp.raise_for_status()
        return True
    except requests.RequestException as e:
        logger.error("Slack 通知失敗: %s", e)
        return False


def push_to_crm(lead: dict, score_result: dict, crm_type: str = None, api_key: str = None) -> bool:
    """
    CRM 串接的擴充點。這裡先給出 HubSpot 的範例實作，
    Salesforce 或其他 CRM 請依照官方 API 文件替換 endpoint 與欄位。
    """
    crm_type = crm_type or os.environ.get("CRM_TYPE", "none")
    api_key = api_key or os.environ.get("CRM_API_KEY")

    if crm_type == "none" or not api_key:
        logger.info("未設定 CRM，略過推送")
        return False

    if crm_type == "hubspot":
        return _push_to_hubspot(lead, score_result, api_key)

    logger.warning("尚未支援的 CRM 類型: %s", crm_type)
    return False


def _push_to_hubspot(lead: dict, score_result: dict, api_key: str) -> bool:
    url = "https://api.hubapi.com/crm/v3/objects/companies"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "properties": {
            "name": lead.get("name"),
            "domain": lead.get("domain"),
            "lead_score": score_result["final_score"],
            "lead_priority": score_result["priority"],
        }
    }
    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=10)
        resp.raise_for_status()
        return True
    except requests.RequestException as e:
        logger.error("HubSpot 推送失敗: %s", e)
        return False
