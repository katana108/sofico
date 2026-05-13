FROM python:3.11-slim

WORKDIR /app

# System deps + Node.js 22 (for Claude Code CLI used by subscription
# auth path). Without `claude` on PATH, claude_agent_sdk.query() can't
# spawn its subprocess and SOFI_AGENT_SDK_AUTH=subscription will fail
# at runtime.
RUN apt-get update && apt-get install -y \
    curl \
    && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y nodejs \
    && rm -rf /var/lib/apt/lists/*

# Install Claude Code CLI — required by SOFI_AGENT_SDK_AUTH=subscription
RUN npm install -g @anthropic-ai/claude-code

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source code
COPY src/ .

# Learner data directory — will be overridden by a persistent volume mount if configured
ENV SOFI_LEARNERS_PATH=/app/learners
RUN mkdir -p /app/learners

# Bake the git commit SHA into the image so we can always tell what code is running.
# Pass with: docker build --build-arg GIT_COMMIT=$(git rev-parse --short HEAD)
ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=$GIT_COMMIT

CMD ["python", "main.py"]
