"""
CLI 入口。

使用範例：
  # 新增單一公司並跑完整 pipeline
  python main.py run-one --name "測試電商公司" --domain example.com --employees 300

  # 批次匯入 CSV（欄位：name,domain,employees）並跑完整 pipeline
  python main.py run-batch --input companies.csv

  # 查看目前分數最高的前 N 名
  python main.py top --limit 10

  # 自動名單發掘：依 config/industries.yaml 設定的產業代碼，
  # 向政府開放資料 API 撈出候選公司，並直接跑完整條 pipeline
  python main.py discover

  # 常駐排程模式（每天固定時間自動重跑：發掘 + 爬蟲 + 計分，全自動不需手動維護名單）
  python main.py serve --mode discover --time 03:00

  # 常駐排程模式（沿用手動維護的 CSV 名單）
  python main.py serve --mode csv --input companies.csv --time 03:00
"""
import argparse
import csv
import json
import logging
import os
import sys
import time

import yaml
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("main")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from src.pipeline import LeadAgent  # noqa: E402


def cmd_run_one(args):
    agent = LeadAgent()
    result = agent.run_for_company(args.name, args.domain, args.employees)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_run_batch(args):
    agent = LeadAgent()
    companies = []
    with open(args.input, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            companies.append({
                "name": row["name"],
                "domain": row["domain"],
                "employees": int(row["employees"]) if row.get("employees") else None,
            })
    results = agent.run_batch(companies)
    print(json.dumps(results, ensure_ascii=False, indent=2))


def _load_industries_config(path="config/industries.yaml"):
    with open(path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    return cfg["industries"], cfg.get("per_code_limit", 50)


def cmd_discover(args):
    agent = LeadAgent()
    industries, per_code_limit = _load_industries_config(args.config)
    results = agent.run_discovery_pipeline(
        industries, per_code_limit=per_code_limit, resolve_domain=not args.no_resolve_domain
    )
    print(json.dumps(results, ensure_ascii=False, indent=2))


def cmd_top(args):
    agent = LeadAgent()
    leads = agent.top_leads(limit=args.limit, min_score=args.min_score)
    for lead in leads:
        print(f"[{lead['priority']:>6}] {lead['final_score']:>6} | {lead['name']} ({lead['domain']})")


def cmd_serve(args):
    """
    常駐模式：每天固定時間自動重跑一次（適合放進 Docker 常駐執行）。

    --mode discover：完全自動，每次都重新向政府開放資料 API 發掘新公司名單
                      （config/industries.yaml 設定目標產業），不需要手動維護名單檔案。
    --mode csv：沿用手動維護的 CSV 名單（companies.csv），適合你已經有既定名單來源
                （例如業務自己蒐集、或從其他系統匯出）的情境。
    """
    import schedule

    agent = LeadAgent()

    def job():
        logger.info("開始排程任務（mode=%s）...", args.mode)
        if args.mode == "discover":
            industries, per_code_limit = _load_industries_config(args.config)
            agent.run_discovery_pipeline(
                industries, per_code_limit=per_code_limit, resolve_domain=not args.no_resolve_domain
            )
        else:
            if os.path.exists(args.input):
                companies = []
                with open(args.input, "r", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        companies.append({
                            "name": row["name"],
                            "domain": row["domain"],
                            "employees": int(row["employees"]) if row.get("employees") else None,
                        })
                agent.run_batch(companies)
            else:
                logger.warning("找不到輸入名單檔案：%s", args.input)

    schedule.every().day.at(args.time).do(job)
    logger.info("排程已啟動，每天 %s 執行（mode=%s）。按 Ctrl+C 停止。", args.time, args.mode)

    job()  # 啟動時先跑一次
    while True:
        schedule.run_pending()
        time.sleep(30)


def main():
    parser = argparse.ArgumentParser(description="Lead Sourcing & Scoring Agent")
    sub = parser.add_subparsers(dest="command", required=True)

    p1 = sub.add_parser("run-one", help="對單一公司跑完整 pipeline")
    p1.add_argument("--name", required=True)
    p1.add_argument("--domain", required=True)
    p1.add_argument("--employees", type=int, default=None)
    p1.set_defaults(func=cmd_run_one)

    p2 = sub.add_parser("run-batch", help="批次匯入 CSV 名單並跑完整 pipeline")
    p2.add_argument("--input", required=True, help="CSV 檔案路徑，欄位：name,domain,employees")
    p2.set_defaults(func=cmd_run_batch)

    p3 = sub.add_parser("top", help="列出目前分數最高的名單")
    p3.add_argument("--limit", type=int, default=20)
    p3.add_argument("--min-score", type=float, default=0)
    p3.set_defaults(func=cmd_top)

    p4 = sub.add_parser("serve", help="常駐排程模式，每天定時重跑")
    p4.add_argument("--mode", choices=["discover", "csv"], default="discover",
                    help="discover=自動向政府開放資料發掘新名單；csv=沿用手動維護的名單檔")
    p4.add_argument("--input", default="companies.csv", help="mode=csv 時使用的 CSV 檔案路徑")
    p4.add_argument("--config", default="config/industries.yaml",
                     help="mode=discover 時使用的產業設定檔路徑")
    p4.add_argument("--no-resolve-domain", action="store_true",
                     help="關閉 Google Custom Search 網域自動解析（省 API 呼叫）")
    p4.add_argument("--time", default="03:00", help="每天執行時間 HH:MM (24小時制)")
    p4.set_defaults(func=cmd_serve)

    p5 = sub.add_parser("discover", help="自動向政府開放資料 API 發掘新公司名單並跑完整 pipeline")
    p5.add_argument("--config", default="config/industries.yaml")
    p5.add_argument("--no-resolve-domain", action="store_true",
                     help="關閉 Google Custom Search 網域自動解析（省 API 呼叫）")
    p5.set_defaults(func=cmd_discover)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
