FROM python:3.12-slim

# Install crisp CJK bold fonts for 120 DPI BWR e-ink rendering
RUN apt-get update && \
    apt-get install -y --no-install-recommends fonts-noto-cjk fonts-dejavu-core && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . ./gateway

EXPOSE 8780
CMD ["python3", "-m", "gateway.server", "--host", "0.0.0.0", "--port", "8780"]
