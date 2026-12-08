FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY frontend ./frontend
COPY templates ./templates
COPY main.py ./

RUN mkdir -p /app/config
ENV COUNCIL_HOST=0.0.0.0 COUNCIL_PORT=8787 PYTHONUNBUFFERED=1
VOLUME ["/app/config"]
EXPOSE 8787

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/health', timeout=3)"

CMD ["gunicorn", "--bind", "0.0.0.0:8787", "--workers", "1", "--threads", "8", "--timeout", "120", "main:app"]
