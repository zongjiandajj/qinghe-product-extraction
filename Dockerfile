FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DB_PATH=/srv/state/catalog.sqlite
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir --retries 2 -r requirements.txt && useradd -u 10001 -m qinghe && mkdir state && chown qinghe state
COPY app app
COPY examples examples
COPY data/spec_pairs.jsonl data/quote_order.jsonl data/price_terms.jsonl data/unit_prices.jsonl data/packing.jsonl data/
COPY docs/results docs/results
USER qinghe
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=4s --start-period=8s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3)"
CMD ["python","-m","uvicorn","app.main:app","--host","0.0.0.0","--port","8000","--workers","1"]
