FROM python:3.11-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 MPLCONFIGDIR=/tmp/matplotlib PLAYWRIGHT_BROWSERS_PATH=/ms-playwright RESEARCH_DATA=/data TECTONIC_CACHE_DIR=/data/tectonic
RUN apt-get update && apt-get install -y --no-install-recommends texlive-xetex texlive-lang-chinese fonts-noto-cjk openssh-client ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && python -m playwright install --with-deps chromium
RUN useradd --uid 10001 --create-home researcher && mkdir -p /data && chown researcher:researcher /data
COPY . .
USER researcher
CMD ["python","-m","uvicorn","app:app","--host","0.0.0.0","--port","8000"]
