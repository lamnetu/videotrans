from pathlib import Path

from asr_giga import GigaStrategy
from asr_whisper import WhisperStrategy
from config import Settings, VIDEO_EXTENSIONS, EXCLUDE_PARTS
from infra import FFmpegMedia, OllamaClient, CacheStore, Exporter, fmt
from models import Segment
from outline import (
    build_compressed_outline,
    fallback_toc,
    ask_llm_for_outline,
    normalize_chapters,
)


def create_strategy(settings: Settings):
    if settings.engine == "giga":
        return GigaStrategy()
    if settings.engine == "whisper":
        return WhisperStrategy(settings)
    raise ValueError(f"Неизвестный движок '{settings.engine}'")


def transcribe_video(
    strategy,
    video_path: Path,
    rel: Path,
    settings: Settings,
    cache: CacheStore,
) -> list[Segment]:
    total = FFmpegMedia.get_duration(video_path)
    n_chunks = max(1, (int(total) + settings.chunk_sec - 1) // settings.chunk_sec)
    print(
        f"[{strategy.name}] {video_path.name}: {total/60:.1f} мин, "
        f"кусков {n_chunks} по {settings.chunk_sec}с",
        flush=True,
    )

    all_segments: list[Segment] = []
    tmp_wav = Path("/tmp") / f"{video_path.stem}_chunk.wav"

    for idx in range(n_chunks):
        part_path = cache.chunk_path(rel, idx)
        start = idx * settings.chunk_sec
        dur = min(settings.chunk_sec, total - start)

        cached = cache.load_chunk(part_path)
        if cached is not None:
            print(f"  [chunk {idx+1}/{n_chunks}] готов, пропускаю", flush=True)
            all_segments.extend(cached)
            continue

        print(f"  [chunk {idx+1}/{n_chunks}] {fmt(start)}–{fmt(start+dur)}", flush=True)
        try:
            FFmpegMedia.extract_wav_chunk(video_path, start, dur, tmp_wav)
            part_segments = strategy.transcribe_chunk(tmp_wav, start_offset=start)
        except Exception as e:
            print(f"  [chunk {idx+1}/{n_chunks}] ОШИБКА: {e}", flush=True)
            part_segments = []
        finally:
            tmp_wav.unlink(missing_ok=True)

        cache.save_chunk(part_path, part_segments)
        all_segments.extend(part_segments)

    return all_segments


def process_video(
    video_path: Path,
    rel: Path,
    strategy,
    settings: Settings,
    cache: CacheStore,
    llm: OllamaClient,
    exporter: Exporter,
) -> bool:
    segments = cache.load_transcript(rel)
    if segments is not None:
        print(f"  Беру готовый транскрипт: {rel.with_suffix('.json')}", flush=True)
    else:
        segments = transcribe_video(strategy, video_path, rel, settings, cache)
        if segments:
            cache.save_transcript(rel, segments)
            print("  Сырой транскрипт сохранён", flush=True)

    if not segments:
        print("  Пустой транскрипт, пропускаю.", flush=True)
        return False

    blocks = build_compressed_outline(segments, settings)
    try:
        chapters = ask_llm_for_outline(blocks, rel, llm, settings)
    except Exception as e:
        print(f"  [LLM] Ошибка: {e}. Использую аварийное оглавление.", flush=True)
        chapters = fallback_toc(blocks)

    chapters = normalize_chapters(chapters, segments)
    exporter.save_all(rel, chapters)
    print(f"  ГОТОВО: {exporter.result_txt_path(rel)}", flush=True)
    return True


class EngineContext:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.strategy = create_strategy(settings)
        self.cache = CacheStore(settings)
        self.exporter = Exporter(settings)


def handle_video(
    video_path: Path,
    rel: Path,
    engine: str,
    llm: OllamaClient,
    contexts: dict[str, EngineContext],
    totals: dict[str, dict[str, int]],
):
    ctx = contexts[engine]
    out_txt = ctx.exporter.result_txt_path(rel)
    tr_json = ctx.settings.transcripts_dir / rel.with_suffix(".json")

    if out_txt.exists() and out_txt.stat().st_size > 10 and not ctx.settings.force:
        if not (ctx.settings.rebuild_outlines and tr_json.exists()):
            print(f"[{engine}] Пропускаю (уже есть): {rel}", flush=True)
            totals[engine]["skipped"] += 1
            return

    print(f"\n--- {engine.upper()} ---", flush=True)
    try:
        ok = process_video(
            video_path, rel, ctx.strategy, ctx.settings, ctx.cache, llm, ctx.exporter
        )
        if ok:
            totals[engine]["done"] += 1
        else:
            totals[engine]["failed"] += 1
    except Exception as e:
        print(f"  Ошибка на {rel} ({engine}): {e}", flush=True)
        totals[engine]["failed"] += 1


def main():
    base_settings = Settings.from_env()

    if not base_settings.videos_dir.exists():
        raise FileNotFoundError(f"Папка с видео не найдена: {base_settings.videos_dir}")

    videos = sorted(
        p for p in base_settings.videos_dir.rglob("*")
        if p.is_file()
        and p.suffix.lower() in VIDEO_EXTENSIONS
        and not (set(p.parts) & EXCLUDE_PARTS)
    )

    engines = list(base_settings.engines)
    print(
        f"Найдено видео: {len(videos)} | "
        f"Порядок движков: {' → '.join(engines)} | "
        f"Режим: {base_settings.asr_mode}",
        flush=True,
    )

    contexts: dict[str, EngineContext] = {}
    for engine in engines:
        settings = base_settings.for_engine(engine)
        for d in (
            settings.result_dir,
            settings.html_dir,
            settings.json_dir,
            settings.transcripts_dir,
            settings.chunks_dir,
            settings.outline_debug_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)
        contexts[engine] = EngineContext(settings)

    llm = OllamaClient(base_settings)
    totals = {eng: {"done": 0, "skipped": 0, "failed": 0} for eng in engines}

    if base_settings.asr_mode == "sequential":
        for engine in engines:
            print(f"\n================ ДВИЖОК: {engine.upper()} ================", flush=True)
            for idx, video_path in enumerate(videos, 1):
                rel = video_path.relative_to(base_settings.videos_dir)
                print(f"\n=== [{idx}/{len(videos)}] {rel} ===", flush=True)
                handle_video(video_path, rel, engine, llm, contexts, totals)
    else:
        for idx, video_path in enumerate(videos, 1):
            rel = video_path.relative_to(base_settings.videos_dir)
            print(f"\n================ [{idx}/{len(videos)}] {rel} ================", flush=True)
            for engine in engines:
                handle_video(video_path, rel, engine, llm, contexts, totals)

    for engine in engines:
        t = totals[engine]
        print(
            f"\nИтог ({engine}): обработано {t['done']}, "
            f"пропущено {t['skipped']}, ошибок {t['failed']}",
            flush=True,
        )


if __name__ == "__main__":
    main()