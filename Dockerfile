FROM python:3.12-slim

# apt-слой максимально рано — редко меняется, долго качается
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace

ENV PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Копируем сразу всю папку app — новые скрипты не требуют правок Dockerfile
COPY app ./app

CMD ["python", "app/appWhisper.py"]