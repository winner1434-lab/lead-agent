FROM python:3.11-slim

WORKDIR /app

# lxml 需要的系統相依套件
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libxml2-dev libxslt1-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p /app/data

# 預設進入常駐排程模式，自動用 config/industries.yaml 設定的產業別發掘新名單。
# 若想沿用手動維護的 CSV 名單，改成：
#   CMD ["python", "main.py", "serve", "--mode", "csv", "--input", "companies.csv", "--time", "03:00"]
# 也可在 docker run 時覆蓋成其他指令，例如：
#   docker run --rm --env-file .env lead-agent python main.py run-one --name X --domain Y
CMD ["python", "main.py", "serve", "--mode", "discover", "--time", "03:00"]
