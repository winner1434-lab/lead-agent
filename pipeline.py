"""
LeadAgent：整個自動化流程的協調者。

流程：
  1. 對每家公司跑官網掃描（規則式，免 AI 成本）
  2. 跑職缺爬蟲 + 新聞爬蟲（規則式關鍵字比對）
  3. 把上述結果整理後，丟給 Claude 做「數位成熟度 / 痛點」的語意判讀
  4. 用 scorer.py 的規則引擎算出最終分數
  5. 存入資料庫；超過門檻的自動通知 Slack / 推送 CRM
"""
import logging
import os

from . import db
from .scrapers.website_scanner import scan_website
from .scrapers.job_scraper import search_jobs_for_company
from .scrapers.news_scraper import search_news_for_company
from .scrapers.company_discovery import discover_by_industries, resolve_domain_google_cse
from .analyzer import analyze_company
from .scorer import compute_score, load_weights
from .notifier import send_slack_notification, push_to_crm

logger = logging.getLogger(__name__)


class LeadAgent:
    def __init__(self, db_path: str = None, delay_seconds: float = None):
        self.db_path = db_path or os.environ.get("DB_PATH", "./data/leads.db")
        self.delay_seconds = float(delay_seconds or os.environ.get("SCRAPER_DELAY_SECONDS", 2))
        self.weights = load_weights()
        db.init_db(self.db_path)

    def discover_and_ingest(self, industry_configs: list, per_code_limit: int = 50,
                             resolve_domain: bool = True) -> list:
        """
        自動化名單發掘的入口：
          1. 依 config/industries.yaml 設定的產業代碼，向政府開放資料 API 撈出候選公司
          2. （選用）用 Google Custom Search 猜測官方網域
          3. 寫入名單庫（status='new'），回傳 company_id 清單

        之後這些 company_id 可以直接丟進 enrich_company / score_company 走完整條 pipeline，
        不再需要手動維護 companies.csv。
        """
        discovered = discover_by_industries(industry_configs, per_code_limit=per_code_limit,
                                             delay_seconds=self.delay_seconds)
        company_ids = []
        for c in discovered:
            domain = None
            if resolve_domain:
                domain = resolve_domain_google_cse(c["name"], delay_seconds=self.delay_seconds)
            if not domain:
                # 網域尚未解析出來，先用統編當唯一識別碼佔位，
                # 之後補上真實網域即可觸發完整的官網掃描
                domain = f"unresolved:{c['tax_id']}"

            raw_data = {
                "tax_id": c["tax_id"],
                "address": c["address"],
                "capital": c["capital"],
                "source_industry": c.get("source_industry"),
                "discovery_source": "gov_registry",
            }
            company_id = db.upsert_company(self.db_path, c["name"], domain, raw_data=raw_data)
            company_ids.append(company_id)

        logger.info("名單發掘完成並寫入資料庫，共 %d 家公司", len(company_ids))
        return company_ids

    def run_discovery_pipeline(self, industry_configs: list, per_code_limit: int = 50,
                                resolve_domain: bool = True) -> list:
        """一次跑完「發掘 -> enrich -> 計分 -> 通知」全流程，回傳評分結果清單"""
        company_ids = self.discover_and_ingest(industry_configs, per_code_limit, resolve_domain)
        results = []
        for company_id in company_ids:
            try:
                lead = self.enrich_company(company_id)
                score_result = self.score_company(company_id, lead)
                self.notify_if_high_priority(company_id, lead, score_result)
                results.append({"company_id": company_id, "name": lead["name"], **score_result})
            except Exception as e:
                logger.exception("處理 company_id=%s 失敗", company_id)
                results.append({"company_id": company_id, "error": str(e)})
        results.sort(key=lambda r: r.get("final_score", -1), reverse=True)
        return results

    def ingest_company(self, name: str, domain: str, employees: int = None) -> int:
        """新增或更新一家公司到名單庫，回傳 company_id"""
        company_id = db.upsert_company(self.db_path, name, domain, employees)
        logger.info("已收錄公司：%s (%s) -> id=%s", name, domain, company_id)
        return company_id

    def enrich_company(self, company_id: int) -> dict:
        """跑完整套爬蟲 + AI 判讀，回傳整理後的 lead 字典（尚未計分）"""
        company = db.get_company(self.db_path, company_id)
        if not company:
            raise ValueError(f"找不到 company_id={company_id}")

        name, domain = company["name"], company["domain"]
        domain_unresolved = domain.startswith("unresolved:")

        # 1. 官網掃描（若名單發掘階段還沒解析出真實網域，就先略過這一步，
        #    等業務或後續流程補上正確網址後再重跑一次 enrich_company）
        if domain_unresolved:
            website_result = {"reachable": False, "has_line_oa": False,
                               "has_crm_or_martech": False, "has_ecommerce": False,
                               "has_membership": False, "error": "網域尚未解析"}
        else:
            website_result = scan_website(domain, delay_seconds=self.delay_seconds)
        db.log_scrape(self.db_path, company_id, "website_scan",
                       website_result.get("reachable", False), str(website_result))

        # 2. 職缺爬蟲
        job_result = search_jobs_for_company(name, delay_seconds=self.delay_seconds)
        db.log_scrape(self.db_path, company_id, "job_board",
                       job_result.get("error") is None, str(job_result))

        # 3. 新聞爬蟲
        news_result = search_news_for_company(name, delay_seconds=self.delay_seconds)
        db.log_scrape(self.db_path, company_id, "news",
                       news_result.get("error") is None, str(news_result))

        lead = {
            "name": name,
            "domain": domain,
            "employees": company.get("employees"),
            "website_scan": website_result,
            "jobs": job_result,
            "news": news_result,
        }

        # 4. AI 語意判讀（把前面規則式抓到的資料一併給 AI 當上下文）
        ai_analysis = analyze_company(lead)
        db.save_ai_analysis(self.db_path, company_id, ai_analysis)
        lead["ai_analysis"] = ai_analysis

        return lead

    def score_company(self, company_id: int, lead: dict, contacts: dict = None) -> dict:
        """計分並存回資料庫，回傳 score_result"""
        if contacts:
            lead["contacts"] = contacts
        score_result = compute_score(lead, self.weights)
        db.save_score(self.db_path, company_id, score_result["breakdown"],
                       score_result["final_score"], score_result["priority"])
        return score_result

    def notify_if_high_priority(self, company_id: int, lead: dict, score_result: dict):
        if score_result["priority"] in ("high", "medium"):
            sent = send_slack_notification(lead, score_result)
            pushed = push_to_crm(lead, score_result)
            if sent or pushed:
                db.mark_notified(self.db_path, company_id)

    def run_for_company(self, name: str, domain: str, employees: int = None,
                         contacts: dict = None) -> dict:
        """對單一公司跑完整條 pipeline，回傳最終分數結果"""
        company_id = self.ingest_company(name, domain, employees)
        lead = self.enrich_company(company_id)
        score_result = self.score_company(company_id, lead, contacts)
        self.notify_if_high_priority(company_id, lead, score_result)
        logger.info("完成評分：%s -> %s (%s)", name, score_result["final_score"], score_result["priority"])
        return score_result

    def run_batch(self, companies: list) -> list:
        """
        companies: [{"name": str, "domain": str, "employees": int, "contacts": {...}}, ...]
        回傳每家公司的評分結果清單，並依分數排序。
        """
        results = []
        for c in companies:
            try:
                result = self.run_for_company(
                    c["name"], c["domain"], c.get("employees"), c.get("contacts")
                )
                results.append({"name": c["name"], "domain": c["domain"], **result})
            except Exception as e:
                logger.exception("處理公司失敗：%s", c.get("name"))
                results.append({"name": c.get("name"), "error": str(e)})
        results.sort(key=lambda r: r.get("final_score", -1), reverse=True)
        return results

    def top_leads(self, limit: int = 20, min_score: float = 0) -> list:
        return db.list_top_leads(self.db_path, limit, min_score)
