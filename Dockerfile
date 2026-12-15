# 生产容器只读连接微信云托管 MySQL；仓库和镜像不包含运营数据快照。
FROM python:3.15-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN useradd --create-home --uid 10001 appuser

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# 仅拷贝运行时需要的代码；.env、数据库和凭据由 .dockerignore 排除。
# fetch_weibo 提供视频直链按需刷新所需的限速与接口请求逻辑。
COPY --chown=appuser:appuser config.py filters.py memes.py store.py fetch_weibo.py weibo_links.py ./
COPY --chown=appuser:appuser app ./app
# data 目录只保留目录占位，供本地 SQLite 默认路径使用。
COPY --chown=appuser:appuser data ./data

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
