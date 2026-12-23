FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt pytest==8.4.2 pytest-asyncio==1.2.0
ARG BENCHMARK=0
ENV TIKTOKEN_CACHE_DIR=/tmp/enc
RUN if [ "$BENCHMARK" = 1 ]; then pip install --no-cache-dir tiktoken && python -c "import tiktoken; tiktoken.get_encoding('o200k_base')"; fi
COPY . .
USER 10001
