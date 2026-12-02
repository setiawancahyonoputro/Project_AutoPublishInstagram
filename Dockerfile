FROM python:3.13-slim

WORKDIR /app

# Install headless Chromium + DejaVu fonts for exact 1080x1350 HTML-to-PNG rendering in cloud
RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium \
    fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV PORT=8787
EXPOSE 8787

CMD ["python", "cli.py", "studio", "--host", "0.0.0.0"]
