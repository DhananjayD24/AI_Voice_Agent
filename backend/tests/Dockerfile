FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt pytest==8.4.2 pytest-asyncio==1.2.0
COPY . .
USER 10001
