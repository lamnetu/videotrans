# Video Converter

Превращает папку с видео (лекции, вебинары) в текстовое оглавление с таймкодами.

**Пример результата (`output/.../1_ГОТОВОЕ_ОГЛАВЛЕНИЕ/Курс/Видео.txt`):**

```text
00:00 — Введение
    03:15 — Приветствие
    09:52 — Установка RabbitMQ
19:49 — Разработка приложения
    29:47 — Docker и MySQL
```

---

## 1. Установить программу

Открой терминал и выполни по очереди:

```bash
cd ~
mkdir -p www
cd www

git clone https://github.com/ВАШ_НИК/videoConverter.git
cd videoConverter
```

*(Ссылку на репозиторий подставь свою. Если репозитория нет — просто перейди в папку, куда скопировал проект.)*

---

## 2. Скачать модели (просто скопируй команды)

### 2.1. Whisper (распознавание речи)

Скопируй и вставь весь блок:

```bash
mkdir -p models/faster-whisper-small
cd models/faster-whisper-small

wget https://hf-mirror.com/Systran/faster-whisper-small/resolve/main/config.json
wget https://hf-mirror.com/Systran/faster-whisper-small/resolve/main/model.bin
wget https://hf-mirror.com/Systran/faster-whisper-small/resolve/main/tokenizer.json
wget https://hf-mirror.com/Systran/faster-whisper-small/resolve/main/vocabulary.txt

cd ../..
```

### 2.2. Модель для оглавления (Qwen 2.5 7B)

Скопируй и вставь весь блок — Ollama сама скачает модель:

```bash
docker compose up -d ollama
docker compose exec ollama ollama pull qwen2.5:7b
```

Проверить, что модель появилась:

```bash
docker compose exec ollama ollama list
```

В списке должно быть `qwen2.5:7b`.

### 2.3. Права на кэш

```bash
mkdir -p .cache/huggingface
chown -R 1000:1000 .cache
```

---

## 3. Прописать путь к видео в `docker-compose.yml`

Открой файл `docker-compose.yml` в любом редакторе (в PyCharm или `nano docker-compose.yml`).

Найди сервис `transcriber`. В нём **в двух местах** замени путь `/mnt/crucial/Other` на свою папку, где лежат `.mp4`:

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
      - "/mnt/crucial/Other:/videos:ro"       # <-- ЗАМЕНИТЬ ЗДЕСЬ

    environment:
      VIDEOS_DIR: "/videos"
      VIDEOS_HOST_DIR: "/mnt/crucial/Other"   # <-- И ЗДЕСЬ ТО ЖЕ САМОЕ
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

**Как узнать свой путь к видео:**
1. Открой папку с видео в файловом менеджере.
2. Нажми `Ctrl + L`.
3. Скопируй путь (например, `/home/lamnetu/videos`).
4. Вставь его в обе строки выше вместо `/mnt/crucial/Other`.

**Важно:** слева в `volumes` должно быть `ТВОЙ_ПУТЬ:/videos:ro`, а в `VIDEOS_HOST_DIR` — просто `ТВОЙ_ПУТЬ` (без `:/videos:ro`).

Если в сервисе `ollama` осталась строка `/home/lamnetu/models:/models:ro` и такой папки нет — удали эту строку или замени на `./models:/models:ro`.

---

## 4. Запуск

```bash
docker compose up -d --build
```

Первый запуск занимает 2–5 минут. Смотреть, что происходит:

```bash
docker compose logs -f transcriber
```

Остановить:

```bash
docker compose stop
```

Запустить снова (уже обработанные видео пропустятся, работа продолжится с места остановки):

```bash
docker compose up -d
```

---

## 5. Где искать результат

Главный результат:

```text
output/<движок>/1_ГОТОВОЕ_ОГЛАВЛЕНИЕ/<Курс>/<Видео>.txt
```

Например:

```text
output/whisper/1_ГОТОВОЕ_ОГЛАВЛЕНИЕ/Symfony-Master-Class/День 1. Философия RAD.txt
output/giga/1_ГОТОВОЕ_ОГЛАВЛЕНИЕ/Symfony-Master-Class/День 1. Философия RAD.txt
```

Дополнительно:
- `output/<движок>/2_ДОПОЛНИТЕЛЬНО/html_плеер/` — HTML с кликабельными таймкодами;
- `output/<движок>/2_ДОПОЛНИТЕЛЬНО/json/` — то же в JSON;
- `output/<движок>/3_ТЕХ_ДАННЫЕ/` — сырые транскрипты, куски по 15 мин, промпты LLM.

---

## 6. Как выбрать движок

В `docker-compose.yml` в `environment`:

```yaml
ASR_ENGINE: "whisper,giga"
```

- `"whisper"` — только Whisper
- `"giga"` — только GigaAM
- `"whisper,giga"` — сначала Whisper, потом Giga
- `"giga,whisper"` — сначала Giga, потом Whisper

Режим:

```yaml
ASR_MODE: "interleaved"
```

- `interleaved` — на каждое видео оба движка по очереди;
- `sequential` — сначала все видео одним движком, потом все видео другим.

После правки:

```bash
docker compose up -d --force-recreate transcriber
```

Пересобрать только оглавления по уже готовым транскриптам:

```bash
REBUILD_OUTLINES=1 docker compose up -d --force-recreate transcriber
```

---

## 7. Если что-то не работает

### Пишет «Найдено видео: 0»

Проверь, что видео реально видны внутри контейнера:

```bash
docker compose run --rm transcriber ls -la /videos
```

Если пусто — неверный путь в `docker-compose.yml` (раздел 3).

### Пишет `Permission denied: '/.cache'`

Проверь, что в `environment` есть:

```yaml
HF_HOME: "/workspace/.cache/huggingface"
HOME: "/workspace"
```

И выполни на хосте:

```bash
mkdir -p .cache/huggingface
chown -R 1000:1000 .cache
```

### Ошибка 429 при скачивании

В `environment` уже должно быть:

```yaml
HF_ENDPOINT: "https://hf-mirror.com"
```

### Контейнер падает или зависает

Посмотри последние строки логов:

```bash
docker compose logs --tail=100 transcriber
```

### Снести всё и начать заново

```bash
docker compose down -v
docker compose up -d --build
```