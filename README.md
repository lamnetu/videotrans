# Video Converter — автоматическое оглавление для видео

Программа берёт папку с видео (лекции, вебинары, мастер-классы), распознаёт речь, понимает смысл и создаёт **текстовое оглавление с таймкодами**.

Пример результата:
00:00 — Введение и установка среды
    03:15 — Приветствие
    09:52 — Установка RabbitMQ
19:49 — Разработка приложения
    29:47 — Docker и MySQL

## Что умеет
- Два движка: Whisper (технические термины) и GigaAM (быстрый CPU).
- Локальная LLM (Ollama + qwen2.5:7b) собирает 1–5 тем с подтемами.
- Нарезка по 15 минут — продолжает с места остановки.
- Словарь терминов (PHPStorm, MySQL и т.д.).
- HTML-плеер с кликабельными таймкодами.

## Требования
- Ubuntu / Linux (или WSL2)
- Docker + Docker Compose
- ОЗУ 16+ ГБ
- ~15 ГБ на диске

## Установка
1. Модель Whisper small:
mkdir -p models/faster-whisper-small
cd models/faster-whisper-small
wget https://hf-mirror.com/Systran/faster-whisper-small/resolve/main/config.json
wget https://hf-mirror.com/Systran/faster-whisper-small/resolve/main/model.bin
wget https://hf-mirror.com/Systran/faster-whisper-small/resolve/main/tokenizer.json
wget https://hf-mirror.com/Systran/faster-whisper-small/resolve/main/vocabulary.txt
cd ../..

2. LLM qwen2.5:7b (локальный GGUF):
mkdir -p ~/models
cp /путь/к/Qwen2.5-7B-Instruct-Q4_K_M.gguf ~/models/
cat << 'MF' > ~/models/Modelfile
FROM /models/Qwen2.5-7B-Instruct-Q4_K_M.gguf
MF
docker compose up -d ollama
docker compose exec ollama ollama create qwen2.5:7b -f /models/Modelfile

3. Права на кэш:
mkdir -p .cache/huggingface
chown -R 1000:1000 .cache

## Настройка (docker-compose.yml → transcriber → environment)
- ASR_ENGINE: "whisper,giga" — порядок движков
- ASR_MODE: "interleaved" или "sequential"
- CHUNK_SEC: "900" (15 минут)
- FORCE: "1" перезаписать всё заново
- REBUILD_OUTLINES: "1" пересобрать оглавления без Whisper
- LLM_MODEL: "qwen2.5:7b"
- WHISPER_MODEL: "/workspace/models/faster-whisper-small"


## Откуда берутся видео

Программа НЕ копирует видео внутрь — она читает их с диска по путям из `docker-compose.yml`:

```yaml
environment:
  VIDEOS_DIR: "/videos"                     # путь внутри контейнера
  VIDEOS_HOST_DIR: "/mnt/crucial/Other"     # тот же путь снаружи (на хосте)
volumes:
  - "/mnt/crucial/Other:/videos:ro"         # монтирование: хост → контейнер
```


## Запуск
docker compose up -d --build
docker compose logs -f transcriber

## Где результат
output/giga/1_ГОТОВОЕ_ОГЛАВЛЕНИЕ/     — главный .txt
output/giga/2_ДОПОЛНИТЕЛЬНО/html_плеер/ — кликабельный HTML
output/giga/3_ТЕХ_ДАННЫЕ/              — транскрипты, куски, логи LLM
output/whisper/...                      — то же для Whisper

## Структура проекта
app/
  main.py, config.py, models.py
  asr_giga.py, asr_whisper.py
  infra.py, outline.py, it_terms.py
models/faster-whisper-small/
Dockerfile, docker-compose.yml, requirements.txt

## Частые проблемы
- 429 HuggingFace: HF_ENDPOINT="https://hf-mirror.com"
- Permission denied '/.cache': HF_HOME="/workspace/.cache/huggingface", HOME="/workspace"
- Найдено видео: 0: проверить монтирование /mnt/crucial/Other:/videos:ro
- 400 context length: увеличить num_ctx или уменьшить max_chars_per_block
EOF