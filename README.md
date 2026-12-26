# Video Converter

Превращает папку с видео (лекции, вебинары) в текстовое оглавление с таймкодами.

**Результат:** `output/<движок>/1_ГОТОВОЕ_ОГЛАВЛЕНИЕ/<Курс>/<Видео>.txt`

```text
00:00 — Введение
    03:15 — Приветствие
    09:52 — Установка RabbitMQ
19:49 — Разработка приложения
    29:47 — Docker и MySQL
```

---

## 1. Скачать проект

```bash
cd ~
mkdir -p www && cd www
git clone https://github.com/ВАШ_НИК/videoConverter.git
cd videoConverter
```

---

## 2. Скачать модели (копируй команды целиком)

### Whisper (распознавание речи)

```bash
mkdir -p models/faster-whisper-small
cd models/faster-whisper-small

wget https://hf-mirror.com/Systran/faster-whisper-small/resolve/main/config.json
wget https://hf-mirror.com/Systran/faster-whisper-small/resolve/main/model.bin
wget https://hf-mirror.com/Systran/faster-whisper-small/resolve/main/tokenizer.json
wget https://hf-mirror.com/Systran/faster-whisper-small/resolve/main/vocabulary.txt

cd ../..
```

### LLM для оглавления (Qwen 2.5 7B)

```bash
mkdir -p .cache/huggingface
chown -R 1000:1000 .cache

docker compose up -d ollama
docker compose exec ollama ollama pull qwen2.5:7b
docker compose exec ollama ollama list
```

В списке должна появиться строка `qwen2.5:7b`.

---

## 3. Прописать путь к видео в `docker-compose.yml`

Открой `docker-compose.yml`. Найди сервис `transcriber`.

Что означают строки:

```yaml
volumes:
  - "/путь/к/твоим/видео:/videos:ro"      # монтирование: хост → контейнер (только чтение)

environment:
  VIDEOS_DIR: "/videos"                   # путь внутри контейнера (не менять)
  VIDEOS_HOST_DIR: "/путь/к/твоим/видео"  # тот же путь снаружи (на хосте)
```

Замени `/путь/к/твоим/видео` на реальный путь к папке с `.mp4` (например, `/home/user/videos` или `/media/user/disk/Курсы`).

Полный вид сервиса `transcriber` после правки:

```yaml
  transcriber:
    build: .
    container_name: transcriber
    user: "1000:1000"
    restart: unless-stopped
    depends_on:
      ollama:
        condition: service_healthy
    volumes:
      - ./:/workspace
      - "/путь/к/твоим/видео:/videos:ro"  # монтирование: хост → контейнер (только чтение)
    environment:
      VIDEOS_DIR: "/videos"               # путь внутри контейнера (не менять)
      VIDEOS_HOST_DIR: "/путь/к/твоим/видео"  # тот же путь снаружи (на хосте)
      OUTPUT_DIR: "/workspace/output"
      OLLAMA_API_URL: "http://ollama:11434"
      LLM_MODEL: "qwen2.5:7b"
      WHISPER_MODEL: "/workspace/models/faster-whisper-small"
      COMPUTE_TYPE: "int8"
      CHUNK_SEC: "900"
      INITIAL_PROMPT: "Мастер-класс на русском языке по программированию. Symfony, PHPStorm, PHP, MySQL, OpenServer, phpMyAdmin, ноутбук, Docker, RabbitMQ, Apache Kafka, Composer, API, контроллеры, сервисы, сущности, миграции, бэкенд, фронтенд, Nginx, JavaScript, Vue.js."
      HF_HOME: "/workspace/.cache/huggingface"
      HF_HUB_CACHE: "/workspace/.cache/huggingface/hub"
      HOME: "/workspace"
      HF_ENDPOINT: "https://hf-mirror.com"
      ASR_ENGINE: "whisper,giga"
      ASR_MODE: "interleaved"
    command: ["python", "app/main.py"]
```

Если в сервисе `ollama` есть строка вроде `- /какая-то/папка/models:/models:ro`, а такой папки у тебя нет — удали эту строку (модель скачается через `ollama pull`).

---

## 4. Запуск

```bash
docker compose up -d --build
```

Смотреть логи:

```bash
docker compose logs -f transcriber
```

Остановить:

```bash
docker compose stop
```

Продолжить (готовые видео пропустятся):

```bash
docker compose up -d
```

---

## 5. Где результат

```text
output/
├── giga/
│   ├── 1_ГОТОВОЕ_ОГЛАВЛЕНИЕ/      # готовые .txt с содержанием
│   ├── 2_ДОПОЛНИТЕЛЬНО/           # html_плеер/ и json/
│   └── 3_ТЕХ_ДАННЫЕ/              # transcripts/, chunks/, outline_generation/
└── whisper/
    └── 1_ГОТОВОЕ_ОГЛАВЛЕНИЕ/
```

Для просмотра открывай:
- `output/<движок>/1_ГОТОВОЕ_ОГЛАВЛЕНИЕ/` — текстовое содержание;
- `output/<движок>/2_ДОПОЛНИТЕЛЬНО/html_плеер/` — кликабельный плеер.

---

## 6. Переключение движков

В `docker-compose.yml`:

```yaml
      ASR_ENGINE: "whisper,giga"   # порядок: сначала whisper, потом giga (можно один)
      ASR_MODE: "interleaved"      # interleaved — на каждое видео оба по очереди
                                   # sequential  — все видео сначала одним, потом другим
```

Применить:

```bash
docker compose up -d --force-recreate transcriber
```

Пересобрать только оглавления по готовым транскриптам:

```bash
REBUILD_OUTLINES=1 docker compose up -d --force-recreate transcriber
```

---

## 7. Если что-то не работает

**Найдено видео: 0**

```bash
docker compose run --rm transcriber ls -la /videos
```

Если пусто — неверный путь в `docker-compose.yml` (раздел 3).

**Permission denied '/.cache'**

```bash
mkdir -p .cache/huggingface
chown -R 1000:1000 .cache
```

И проверить в `docker-compose.yml`:
```yaml
HF_HOME: "/workspace/.cache/huggingface"
HOME: "/workspace"
```

**Ошибка 429 на Hugging Face**

В `environment` уже прописано:
```yaml
HF_ENDPOINT: "https://hf-mirror.com"
```

**Контейнер падает**

```bash
docker compose logs --tail=100 transcriber
```

**Снести всё и начать заново**

```bash
docker compose down -v
docker compose up -d --build
```