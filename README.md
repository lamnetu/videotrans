# Video Converter

Превращает видео (лекции, вебинары) в текстовое оглавление с таймкодами.

**Пример результата:**

```text
00:00 — Введение
    03:15 — Приветствие
    09:52 — Установка RabbitMQ
19:49 — Разработка приложения
    29:47 — Docker и MySQL
```

---

## 1. Что нужно

- Ubuntu / Linux (или WSL2 на Windows)
- Docker и Docker Compose
- ~15 ГБ свободного места
- Папка с видеофайлами (`.mp4`, `.mkv`, `.mov`)

Проверить Docker:

```bash
docker compose version
```

---

## 2. Скачать проект

```bash
cd ~/www
git clone https://github.com/ВАШ_НИК/videoConverter.git
cd videoConverter
```

*(Замените ссылку на адрес вашего репозитория.)*

---

## 3. Скачать модели

### Whisper (распознавание речи, ~500 МБ)

```bash
mkdir -p models/faster-whisper-small
cd models/faster-whisper-small

wget https://hf-mirror.com/Systran/faster-whisper-small/resolve/main/config.json
wget https://hf-mirror.com/Systran/faster-whisper-small/resolve/main/model.bin
wget https://hf-mirror.com/Systran/faster-whisper-small/resolve/main/tokenizer.json
wget https://hf-mirror.com/Systran/faster-whisper-small/resolve/main/vocabulary.txt
cd ../..
```

### LLM для оглавления (Qwen 2.5 7B, ~4.7 ГБ)

Скачайте `Qwen2.5-7B-Instruct-Q4_K_M.gguf` и положите в `~/models/`:

```bash
mkdir -p ~/models
cp /путь/к/Qwen2.5-7B-Instruct-Q4_K_M.gguf ~/models/
```

Создайте `Modelfile` и импортируйте модель в Ollama:

```bash
cat << 'EOF' > ~/models/Modelfile
FROM /models/Qwen2.5-7B-Instruct-Q4_K_M.gguf
EOF

docker compose up -d ollama
docker compose exec ollama ollama create qwen2.5:7b -f /models/Modelfile
```

Проверка:

```bash
docker compose exec ollama ollama list
```

### Права на кэш

```bash
mkdir -p .cache/huggingface
chown -R 1000:1000 .cache
```

---

## 4. Настроить пути в `docker-compose.yml`

Откройте `docker-compose.yml`. В сервисе `transcriber` нужно поправить **путь к папке с видео** в двух местах:

```yaml
  transcriber:
    volumes:
      - ./:/workspace
      - "/mnt/crucial/Other:/videos:ro"      # ← 1) путь на вашем компьютере

    environment:
      VIDEOS_DIR: "/videos"                     # путь внутри контейнера
      VIDEOS_HOST_DIR: "/mnt/crucial/Other"     # тот же путь снаружи (на хосте)
    volumes:
      - "/mnt/crucial/Other:/videos:ro"         # монтирование: хост → контейнер
```

**Важно:** путь в обеих строках должен быть одинаковым. Правая часть в `volumes` (`:/videos:ro`) — это имя внутри контейнера, её менять не нужно.

Примеры:

| Где лежат видео | Строка в `volumes` | `VIDEOS_HOST_DIR` |
|---|---|---|
| `/home/user/videos` | `/home/user/videos:/videos:ro` | `/home/user/videos` |
| `/mnt/crucial/Other` | `/mnt/crucial/Other:/videos:ro` | `/mnt/crucial/Other` |
| `~/Video` | `/home/user/Video:/videos:ro` | `/home/user/Video` |

---

## 5. Запуск

```bash
docker compose up -d --build
```

Первый раз займёт 2–5 минут. Смотреть прогресс:

```bash
docker compose logs -f transcriber
```

Остановить:

```bash
docker compose stop
```

Запустить снова (готовые видео пропустятся, продолжит с места остановки):

```bash
docker compose up -d
```

---

## 6. Где результат

```text
output/
├── giga/                                  # результаты GigaAM
│   ├── 1_ГОТОВОЕ_ОГЛАВЛЕНИЕ/              # ⭐ готовые .txt с оглавлением
│   │   └── Symfony-Master-Class/
│   │       └── День 1. Философия RAD.txt
│   ├── 2_ДОПОЛНИТЕЛЬНО/
│   │   ├── html_плеер/                    # кликабельное содержание
│   │   └── json/
│   └── 3_ТЕХ_ДАННЫЕ/                      # транскрипты, куски, логи LLM
└── whisper/                               # то же самое для Whisper
    └── ...
```

Открывайте **`output/<движок>/1_ГОТОВОЕ_ОГЛАВЛЕНИЕ/`** — там лежат итоговые `.txt` с содержанием, повторяющие структуру папок с видео.

---

## 7. Переключение движков

В `docker-compose.yml`:

```yaml
    environment:
      ASR_ENGINE: "whisper,giga"   # порядок: сначала whisper, потом giga
                                   # можно один: "whisper" или "giga"
      ASR_MODE: "interleaved"      # interleaved — на каждое видео оба движка по очереди
                                   # sequential  — сначала все видео одним, потом другим
```

После правки перезапустить контейнер:

```bash
docker compose up -d --force-recreate transcriber
```

Пересобрать только оглавления, не пересчитывая транскрипты:

```bash
REBUILD_OUTLINES=1 docker compose up -d --force-recreate transcriber
```

---

## 8. Если что-то не работает

**`Найдено видео: 0`**

Путь к видео указан неверно или диск не примонтирован:

```bash
ls /mnt/crucial/Other
findmnt /mnt/crucial
docker compose run --rm transcriber ls -la /videos
```

**`Permission denied: '/.cache'`**

В `docker-compose.yml` должны быть:

```yaml
      HF_HOME: "/workspace/.cache/huggingface"
      HOME: "/workspace"
```

И на хосте:

```bash
chown -R 1000:1000 .cache
```

**`Ошибка 429` при скачивании с Hugging Face**

Добавить в `environment`:

```yaml
      HF_ENDPOINT: "https://hf-mirror.com"
```

**Модель `qwen2.5:7b` не найдена**

Если модель уже лежит как `.gguf`:

```bash
docker compose up -d ollama
docker compose exec ollama ollama create qwen2.5:7b -f /models/Modelfile
docker compose exec ollama ollama list
```

**Контейнер сразу падает**

Смотрите логи:

```bash
docker compose logs --tail=100 transcriber
```

---

## 9. Структура проекта

```text
videoConverter/
├── app/                          # весь Python-код
│   ├── main.py                   # точка входа
│   ├── config.py                 # настройки из env
│   ├── models.py                 # Segment, Chapter, Subtopic
│   ├── asr_giga.py               # стратегия GigaAM
│   ├── asr_whisper.py            # стратегия Whisper
│   ├── infra.py                  # ffmpeg, Ollama, кэши, экспорт
│   ├── outline.py                # генерация оглавления
│   └── it_terms.py               # словарь исправления терминов
├── models/faster-whisper-small/  # веса Whisper
├── output/                       # результаты
├── .cache/huggingface/           # кэш моделей
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```