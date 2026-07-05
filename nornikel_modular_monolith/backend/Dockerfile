FROM python:3.11-slim

# System deps:
#  - tesseract-ocr + Russian+English training data for the OCR tesseract backend
#  - libgl1 / libglib2.0-0 required by opencv-python-headless and PyMuPDF
#  - apt retries reduce flaky package download failures on CI / home networks
RUN apt-get -o Acquire::Retries=5 update && apt-get install -y --no-install-recommends --fix-missing \
        tesseract-ocr \
        tesseract-ocr-rus \
        tesseract-ocr-eng \
        libgl1 \
        libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# Optional heavy deps (PaddleOCR) — uncomment in CI/prod if you want paddle backend.
# COPY requirements-optional.txt /app/requirements-optional.txt
# RUN pip install --no-cache-dir -r /app/requirements-optional.txt

COPY . /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    USE_REAL_DOCUMENTS=1 \
    USE_REAL_STORAGE=1 \
    USE_REAL_PARSER=1 \
    USE_REAL_OCR=1 \
    USE_REAL_SLICER=1 \
    OCR_BACKEND=auto

EXPOSE 8000

# Health check — hit /health every 30s. Fail after 3 consecutive failures.
HEALTHCHECK --interval=30s --timeout=5s --retries=3 --start-period=10s \
    CMD python -c "import urllib.request, sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/health', timeout=3).status == 200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
