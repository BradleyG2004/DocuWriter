FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt pyproject.toml README.md ./
COPY src/ ./src/
RUN pip install -r requirements.txt
COPY tests/ ./tests/

RUN mkdir -p /app/data
VOLUME ["/app/data"]
EXPOSE 8000
CMD ["uvicorn", "docuwriter.web:app", "--host", "0.0.0.0", "--port", "8000"]
