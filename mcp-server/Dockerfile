# Traveller tools as an MCP server. Build and run from this folder:
#   docker build -t traveller-mcp .
#   docker run --rm -p 8103:8000 traveller-mcp
FROM python:3.14.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt

RUN useradd --uid 1000 --create-home app
COPY --chown=app:app src/ ./src/
USER app

WORKDIR /app/src
EXPOSE 8000
CMD ["python", "server.py"]
