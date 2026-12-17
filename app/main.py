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
    raise ValueError(f"Неизвестный движок '{settings.engine}'. Доступны: giga, whisper")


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
    print(
        f"Найдено видео: {len(videos)} | Движки: {', '.join(base_settings.engines)}",
        flush=True,
    )

    # LLM и настройки Ollama не зависят от движка — создаём один раз
    llm = OllamaClient(base_settings)

    for engine in base_settings.engines:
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

        print(f"\n================ ДВИЖОК: {engine.upper()} ================", flush=True)

        strategy = create_strategy(settings)
        cache = CacheStore(settings)
        exporter = Exporter(settings)

        done = skipped = failed = 0

        for idx, video_path in enumerate(videos, 1):
            rel = video_path.relative_to(settings.videos_dir)
            out_txt = exporter.result_txt_path(rel)
            tr_json = settings.transcripts_dir / rel.with_suffix(".json")

            if out_txt.exists() and out_txt.stat().st_size > 10 and not settings.force:
                if not (settings.rebuild_outlines and tr_json.exists()):
                    print(f"[{idx}/{len(videos)}] Пропускаю (уже есть): {rel}", flush=True)
                    skipped += 1
                    continue

            print(f"\n=== [{idx}/{len(videos)}] {rel} ===", flush=True)
            try:
                ok = process_video(video_path, rel, strategy, settings, cache, llm, exporter)
                if ok:
                    done += 1
                else:
                    failed += 1
            except Exception as e:
                print(f"  Ошибка на {rel}: {e}", flush=True)
                failed += 1

        if hasattr(strategy, "close"):
            try:
                strategy.close()
            except Exception:
                pass

        print(
            f"\nИтог ({engine}): обработано {done}, пропущено {skipped}, ошибок {failed}",
            flush=True,
        )


if __name__ == "__main__":
    main()