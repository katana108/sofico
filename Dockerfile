FROM python:3.11-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source code
COPY src/ .

# Learner data directory — will be overridden by a persistent volume mount if configured
ENV SOFI_LEARNERS_PATH=/app/learners
RUN mkdir -p /app/learners

CMD ["python", "main.py"]
