# The watcher service: polls job boards, ranks postings, queues tailoring and submits through Tsenta.
# It needs no browser: résumés are rendered wherever tailoring runs.
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY watcher ./watcher
COPY profile ./profile
COPY data ./data
ENV WATCHER_DB=/data/watcher.db WATCHER_FILES=/data/applications TSENTA_TOKEN_PATH=/data/tsenta.json PORT=8080
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/health', timeout=4)"
CMD ["python", "-m", "watcher"]
