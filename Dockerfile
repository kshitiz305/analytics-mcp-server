# Minimal image for running the analytics MCP server over stdio.
FROM python:3.12-slim

WORKDIR /app

# Install dependencies first for better layer caching.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Install the package and generate the bundled sample database.
COPY . .
RUN pip install --no-cache-dir . \
    && python scripts/seed_data.py

ENV ANALYTICS_DB_PATH=/app/sample.db

# The server speaks MCP over stdio; an MCP client attaches to the container.
ENTRYPOINT ["analytics-mcp"]
