FROM python:3.11-slim
WORKDIR /app
COPY mas/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY mas/ /app/
ENV PYTHONDONTWRITEBYTECODE=1 MCP_HOST=0.0.0.0 MCP_PORT=8000
EXPOSE 8000
CMD ["python", "mcp_server.py"]
