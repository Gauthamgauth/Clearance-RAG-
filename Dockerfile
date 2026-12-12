FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    ANONYMIZED_TELEMETRY=False

WORKDIR /app

# dependencies first: this layer is cached until requirements.txt changes
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY core/ core/
COPY api/ api/
COPY mcp_server/ mcp_server/

# never run as root; data/ is mounted at runtime (local Chroma) or unused (Azure AI Search)
RUN useradd --create-home --uid 10001 app && mkdir -p /app/data && chown app:app /app/data
USER app

EXPOSE 8000 8001
# default: the API. The MCP server uses the same image with a different command.
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]