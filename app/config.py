import os
from dataclasses import dataclass, replace
from pathlib import Path

KNOWN_ENGINES = ("giga", "whisper")


@dataclass(frozen=True)
class Settings:
    videos_dir: Path
    videos_host_dir: str | None
    output_dir: Path

    engine: str                      # движок для путей output/<engine>/...
    engines: tuple[str, ...]         # порядок запуска, например ("whisper", "giga")
    asr_mode: str                    # "interleaved" | "sequential"

    ollama_api: str
    llm_model: str
    whisper_model: str
    compute_type: str
    initial_prompt: str | None

    chunk_sec: int
    force: bool
    rebuild_outlines: bool

    num_ctx: int = 16384
    num_predict: int = 4096
    block_dur: float = 300.0
    max_chars_per_block: int = 120
    max_blocks: int = 50

    @property
    def engine_dir(self) -> Path:
        return self.output_dir / self.engine

    @property
    def result_dir(self) -> Path:
        return self.engine_dir / "1_ГОТОВОЕ_ОГЛАВЛЕНИЕ"

    @property
    def extras_dir(self) -> Path:
        return self.engine_dir / "2_ДОПОЛНИТЕЛЬНО"

    @property
    def html_dir(self) -> Path:
        return self.extras_dir / "html_плеер"

    @property
    def json_dir(self) -> Path:
        return self.extras_dir / "json"

    @property
    def tech_dir(self) -> Path:
        return self.engine_dir / "3_ТЕХ_ДАННЫЕ"

    @property
    def transcripts_dir(self) -> Path:
        return self.tech_dir / "transcripts"

    @property
    def chunks_dir(self) -> Path:
        return self.tech_dir / "chunks"

    @property
    def outline_debug_dir(self) -> Path:
        return self.tech_dir / "outline_generation"

    def for_engine(self, engine: str) -> "Settings":
        return replace(self, engine=engine)

    @classmethod
    def from_env(cls) -> "Settings":
        raw_engines = os.environ.get("ASR_ENGINE", "giga,whisper")
        engines = tuple(
            x.strip().lower() for x in raw_engines.split(",") if x.strip()
        )
        if not engines:
            engines = ("giga", "whisper")

        unknown = [e for e in engines if e not in KNOWN_ENGINES]
        if unknown:
            raise ValueError(
                f"Неизвестные движки в ASR_ENGINE: {unknown}. "
                f"Доступны: {list(KNOWN_ENGINES)}"
            )

        # Убираем дубли, сохраняя порядок
        seen = set()
        ordered = []
        for e in engines:
            if e not in seen:
                ordered.append(e)
                seen.add(e)
        engines = tuple(ordered)

        asr_mode = os.environ.get("ASR_MODE", "interleaved").strip().lower()
        if asr_mode not in ("interleaved", "sequential"):
            raise ValueError(
                f"ASR_MODE должен быть 'interleaved' или 'sequential', а не '{asr_mode}'"
            )

        return cls(
            videos_dir=Path(os.environ.get("VIDEOS_DIR", "/videos")),
            videos_host_dir=os.environ.get("VIDEOS_HOST_DIR") or None,
            output_dir=Path(os.environ.get("OUTPUT_DIR", "/workspace/output")),
            engine=engines[0],
            engines=engines,
            asr_mode=asr_mode,
            ollama_api=os.environ.get("OLLAMA_API_URL", "http://ollama:11434"),
            llm_model=os.environ.get("LLM_MODEL", "qwen2.5:7b"),
            whisper_model=os.environ.get("WHISPER_MODEL", "/workspace/models/faster-whisper-small"),
            compute_type=os.environ.get("COMPUTE_TYPE", "int8"),
            initial_prompt=os.environ.get(
                "INITIAL_PROMPT",
                "Мастер-класс на русском языке по программированию. Symfony, PHPStorm, PHP, MySQL, "
                "OpenServer, phpMyAdmin, ноутбук, Docker, RabbitMQ, Apache Kafka, Composer, API, "
                "контроллеры, сервисы, сущности, миграции, бэкенд, фронтенд, Nginx, JavaScript, Vue.js."
            ),
            chunk_sec=int(os.environ.get("CHUNK_SEC", "900")),
            force=os.environ.get("FORCE", "0") == "1",
            rebuild_outlines=os.environ.get("REBUILD_OUTLINES", "0") == "1",
        )


VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v"}
EXCLUDE_PARTS = {"tests", "node_modules", "vendor", ".git", "var"}