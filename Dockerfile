FROM python:3.12-slim
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir -r backend/requirements.txt -r mcp-server/requirements.txt
ENV DB_PATH=/data/app.db
EXPOSE 8000
# UI + /api + /agent/v1 on $PORT. Run the MCP server as a 2nd service: MCP_TRANSPORT=http python mcp-server/server.py
CMD ["sh","-c","cd backend && uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
