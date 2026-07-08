# Lead Sourcing & Scoring Agent

自動化的 B2B Lead Scoring Agent：爬蟲抓資料 → 規則式初篩 → AI 語意判讀 → 規則引擎計分 → 高分名單自動通知。

## 架構

```
名單發掘（政府開放資料 API，依產業代碼自動抓公司清單）
        │
        ▼
  官網掃描（規則式，無 AI 成本）
        │
        ▼
  職缺爬蟲 + 新聞爬蟲（關鍵字比對）
        │
        ▼
  Claude API 語意判讀（只吐 JSON 標籤，不算分）
        │
        ▼
  規則引擎計分（config/weights.yaml，可獨立調整）
        │
        ▼
  SQLite 名單庫 ── 高分自動推送 → Slack / CRM
```

## 名單發掘（自動化 companies.csv 這一步）

現在名單來源本身也自動化了，不用手動維護 CSV：

- **資料來源**：經濟部商業發展署「商工行政資料開放平臺」，公開 OData 風格 API，
  依「營業項目代碼」直接批次撈出核准設立的公司（統編、名稱、地址、資本額），
  不需要申請金鑰。實作在 `src/scrapers/company_discovery.py`。
- **設定方式**：編輯 `config/industries.yaml`，填入你想鎖定的產業對應的
  `resource_id` 與 `code`。找法：到 https://data.gov.tw/datasets/search 搜尋
  「公司登記(依營業項目別)」，找到符合你目標客群的資料集頁面，複製「JSON下載檔案」
  連結裡的 resource_id。
- **官網網域解析（選填）**：發掘到的公司只有統編/名稱/地址，沒有官網網址。
  可設定 `GOOGLE_CSE_API_KEY` / `GOOGLE_CSE_CX`（Google Custom Search 官方 API，
  https://programmablesearchengine.google.com/ 免費申請）自動猜測官網網域；
  沒設定就先用 `unresolved:{統編}` 佔位存入資料庫，官網掃描那一步會先略過，
  之後手動補上網址或用其他管道解析後可以重跑 `enrich_company` 補齊。

用法：

```bash
# 手動跑一次名單發掘 + 完整 pipeline
python main.py discover

# 排程常駐模式，改成自動發掘（Dockerfile 預設就是這個模式）
python main.py serve --mode discover --time 03:00

# 如果還是想沿用手動維護的 CSV 名單（例如業務自己蒐集的名單），也保留這個選項：
python main.py serve --mode csv --input companies.csv --time 03:00
```

⚠️ 若要查詢的量很大（例如整個大分類全台灣的公司），該平臺文件提到高流量介接
需要填寫「使用告知書」並提供外部 IP 做白名單設定（詳見 https://data.gcis.nat.gov.tw/od/rule），
避免無預警被限流。

## 目錄結構

```
lead_agent/
├── config/
│   ├── weights.yaml      # 評分權重（調這裡就能改邏輯，不用改程式）
│   ├── keywords.yaml     # 職缺/新聞關鍵字比對表
│   └── industries.yaml   # 名單發掘目標產業設定（新增）
├── src/
│   ├── db.py             # SQLite 資料層
│   ├── analyzer.py        # Claude API 呼叫（AI 判讀層）
│   ├── scorer.py           # 規則計分引擎
│   ├── notifier.py         # Slack / CRM 推送
│   ├── pipeline.py         # Agent 主體，串接以上所有模組
│   └── scrapers/
│       ├── company_discovery.py  # 名單發掘：政府開放資料 API + 網域解析（新增）
│       ├── website_scanner.py  # 官網技術訊號掃描
│       ├── job_scraper.py      # 招募網站職缺爬蟲（需依實際站台調整 selector）
│       └── news_scraper.py     # Google News RSS 新聞信號
├── main.py                 # CLI 入口
├── companies.example.csv   # 範例輸入名單
├── Dockerfile
├── docker-compose.yml
└── .env.example
```

---

## 本機快速開始

```bash
# 1. 建立虛擬環境並安裝套件
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt

# 2. 設定環境變數
cp .env.example .env
# 編輯 .env，填入 ANTHROPIC_API_KEY（必要）、SLACK_WEBHOOK_URL（選填）

# 3. 測試單一公司
python main.py run-one --name "測試電商公司" --domain example.com --employees 300

# 4. 批次跑名單
cp companies.example.csv companies.csv
# 編輯 companies.csv 填入你要開發的名單
python main.py run-batch --input companies.csv

# 5. 查看目前分數最高的名單
python main.py top --limit 10
```

---

## 部署方式（依規模挑選）

### 方式一：VPS + Docker（最推薦，適合中小規模、每天跑一次）

```bash
# 在你的 VPS（GCP/AWS/Vultr/自架皆可）上
git clone <your-repo>
cd lead_agent
cp .env.example .env   # 填入金鑰
cp companies.example.csv companies.csv  # 填入你的名單，或改成排程從資料源自動產生

docker compose up -d --build
```

- `docker-compose.yml` 預設會常駐執行 `main.py serve`，每天固定時間（預設 03:00）自動重新爬一次名單並更新分數。
- 資料庫檔案掛載在 `./data/leads.db`，容器重啟不會遺失資料。
- 想手動立即跑一次，可以：
  ```bash
  docker compose exec lead-agent python main.py run-batch --input companies.csv
  ```
- 查看 log：`docker compose logs -f`

**成本**：一台最小規格的 VPS（1 vCPU / 1GB RAM）即可運行，主要成本是 Claude API 的用量（依名單規模而定，通常每家公司 AI 判讀只需一次呼叫）。

### 方式二：GitHub Actions 排程（不需自己顧機器，適合名單量不大）

在 repo 裡加入 `.github/workflows/daily-lead-scoring.yml`：

```yaml
name: Daily Lead Scoring
on:
  schedule:
    - cron: "0 3 * * *"   # 每天 UTC 3:00（台灣時間 11:00）
  workflow_dispatch: {}

jobs:
  run:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"
      - run: pip install -r requirements.txt
      - run: python main.py run-batch --input companies.csv
        env:
          ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
          SLACK_WEBHOOK_URL: ${{ secrets.SLACK_WEBHOOK_URL }}
      - uses: actions/upload-artifact@v4
        with:
          name: leads-db
          path: data/leads.db
```

限制：GitHub Actions 每次執行是全新環境，SQLite 檔案不會自動保留在下一次執行之間，除非你額外把 `data/leads.db` 存到 S3/GCS 或改用外部資料庫（Postgres）。名單量小、允許每次重算時很適合這個方案；量大時建議還是用方式一或三。

### 方式三：Serverless（AWS Lambda + EventBridge，適合大規模、彈性擴縮）

- 把 `main.py run-batch` 的邏輯包成 Lambda handler，`weights.yaml` / `keywords.yaml` 隨程式碼一起部署。
- 用 EventBridge 排程觸發（例如每天一次，或每小時處理一批新名單）。
- 資料庫改用 Postgres（RDS 或 Supabase），因為 Lambda 是無狀態、無法掛載本機 SQLite 檔案持久化。
- 爬蟲若需要無頭瀏覽器（Playwright），建議另外拆成一個跑在 Fargate/ECS 的服務，Lambda 負責排程觸發與計分，避免 Lambda 的執行時間與套件大小限制。

---

## 上線前務必確認的事項

1. **爬蟲合規性**：`job_scraper.py` 目前只是架構範例（`SITE_CONFIGS` 裡的 selector 需要你依實際招募網站現況確認）。上線前請check目標網站的 robots.txt 與服務條款，優先使用官方 API（例如部分招募平台提供企業版資料存取 API），並保留 `SCRAPER_DELAY_SECONDS` 節流設定。
2. **AI 判讀成本**：`analyzer.py` 每處理一家公司呼叫一次 Claude API。若名單量很大，建議在 `pipeline.py` 加入「已判讀過且資料未變動就跳過」的快取邏輯（目前 `status` 欄位已經預留了擴充空間）。
3. **權重調整與回測**：`config/weights.yaml` 的 `category_max_scores` 是估算值，建議累積一批實際成交/未成交的名單後，用邏輯迴歸或簡單相關性分析回頭調整權重，讓分數越跑越準。
4. **通知去重**：目前用 `status='notified'` 避免同一家公司重複通知；若之後有新的 buying signal（例如又多了一個 CRM 職缺）想要重新提醒業務，可以在 `pipeline.py` 加入「score 大幅提升才重新通知」的邏輯。

---

## 常用指令備忘

```bash
python main.py run-one --name "公司名" --domain example.com --employees 300
python main.py run-batch --input companies.csv
python main.py top --limit 20 --min-score 60
python main.py serve --input companies.csv --time 03:00
```
