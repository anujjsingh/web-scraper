FROM python:3.11-slim

WORKDIR /app

# Copy and install Python deps first (better layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Install Chromium + all its system dependencies in one step
RUN python -m playwright install --with-deps chromium

# Copy app source
COPY . .

# Render injects $PORT at runtime (default 10000)
EXPOSE 10000

CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000}"]
