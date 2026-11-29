FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY .local/er-mcp-build/requirements.txt /tmp/er-mcp-requirements.txt
RUN python -m pip install --no-cache-dir --require-hashes -r /tmp/er-mcp-requirements.txt \
    && rm /tmp/er-mcp-requirements.txt

COPY er_mcp/ er_mcp/
COPY agentarts_client/ agentarts_client/
COPY contracts/ contracts/

USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "er_mcp.protocol.server:app", "--host", "0.0.0.0", "--port", "8000"]
