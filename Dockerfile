FROM python:3.12-slim

# apt-слой ставим максимально рано — он редко меняется и долго качается
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace

# ENV ниже apt-слоя, чтобы их изменение не сбрасывало кэш ffmpeg
ENV PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY appGiga.py .

CMD ["python", "appGiga.py"]