import json
import os
import re
import sys
import time
from pathlib import Path
import requests
from faster_whisper import WhisperModel

VIDEOS_DIR = Path(os.environ.get("VIDEOS_DIR", "/videos"))
OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", "/workspace/output"))
TRANSCRIPTS_DIR = OUTPUT_DIR / "transcripts"

OLLAMA_API = os.environ.get("OLLAMA_API_URL", "http://ollama:11434")
LLM_MODEL = os.environ.get("LLM_MODEL", "qwen2.5:7b")
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "/workspace/models/faster-whisper-base")
COMPUTE_TYPE = os.environ.get("COMPUTE_TYPE", "int8")
INITIAL_PROMPT = os.environ.get("INITIAL_PROMPT") or None
FORCE = os.environ.get("FORCE", "0") == "1"

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v"}
NUM_CTX = 16384


def fmt(sec: float) -> str:
    m, s = divmod(int(sec), 60)
    return f"{m:02d}:{s:02d}"


def parse_ts(t: str) -> int:
    parts = str(t).strip().split(":")
    if len(parts) == 2:
        m, s = map(int, parts)
        return m * 60 + s
    return 0


def ollama_chat_json(prompt: str) -> dict:
    r = requests.post(
        f"{OLLAMA_API}/api/chat",
        json={
            "model": LLM_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.2, "num_ctx": NUM_CTX},
        },
        timeout=600,
    )
    r.raise_for_status()
    content = r.json()["message"]["content"]
    match = re.search(r"\{.*\}", content, re.DOTALL)
    if not match:
        raise ValueError(f"LLM вернул не JSON: {content[:300]}")
    return json.loads(match.group(0))


def transcribe_video(model: WhisperModel, video_path: Path):
    print(f"\n[Whisper] Транскрибирую: {video_path.name}", flush=True)
    segments_iter, _ = model.transcribe(
        str(video_path),
        language="ru",
        vad_filter=True,
        beam_size=5,
        initial_prompt=INITIAL_PROMPT,
        log_progress=True,
    )
    segments = []
    for s in segments_iter:
        segments.append({
            "start": round(s.start, 2),
            "end": round(s.end, 2),
            "text": s.text.strip(),
        })
    return segments


def build_blocks(segments, block_dur=60.0):
    blocks = []
    cur_start, cur_texts, last_end = None, [], None
    for seg in segments:
        if cur_start is None:
            cur_start = seg["start"]
        if seg["end"] - cur_start > block_dur and cur_texts:
            blocks.append({"start": cur_start, "end": last_end, "text": " ".join(cur_texts).strip()})
            cur_start, cur_texts = seg["start"], []
        cur_texts.append(seg["text"])
        last_end = seg["end"]
    if cur_texts:
        blocks.append({"start": cur_start, "end": last_end, "text": " ".join(cur_texts).strip()})
    return blocks


def split_blocks_for_context(blocks, max_chars=16000):
    chunks, cur, size = [], [], 0
    for b in blocks:
        line = f"[{fmt(b['start'])}] {b['text']}"
        if cur and size + len(line) > max_chars:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(line)
        size += len(line)
    if cur:
        chunks.append(cur)
    return chunks


def ask_llm_for_toc(blocks):
    chunks = split_blocks_for_context(blocks)
    print(f"[LLM] Текст разбит на {len(chunks)} частей для контекста {NUM_CTX}", flush=True)

    partial_outlines = []
    for i, chunk_lines in enumerate(chunks, 1):
        print(f"[LLM] Анализ части {i}/{len(chunks)}...", flush=True)
        prompt = f"""Ты — редактор образовательных видео.
Проанализируй ФРАГМЕНТ транскрипта урока с таймкодами.
Выдели темы и подтемы именно этого фрагмента (без выдумок).
Таймкоды бери только из текста (формат MM:SS). Исправляй явные ошибки распознавания (Symфоне -> Symfony).
Верни строго JSON:
{{
  "topics": [
    {{
      "time": "00:00",
      "title": "Крупная тема фрагмента",
      "subtopics": [{{"time": "00:00", "title": "Подтема"}}]
    }}
  ]
}}

Фрагмент:
""" + "\n".join(chunk_lines)

        try:
            data = ollama_chat_json(prompt)
            for t in data.get("topics", []):
                partial_outlines.append(t)
        except Exception as e:
            print(f"[LLM] Предупреждение на части {i}: {e}", flush=True)

    # Финальный этап: объединяем в 1–5 крупных тем
    if not partial_outlines:
        return []

    condensed = json.dumps({"topics": partial_outlines}, ensure_ascii=False)
    final_prompt = f"""Ниже — черновой список тем и подтем со всего видео, собранный по частям.
Объедини близкие темы и сформируй ИТОГОВОЕ оглавление всего видео:
- 1–5 крупных глав (например: Введение, Docker, API, Composer, Итоги)
- в каждой главе 2–5 подтем
- таймкоды сохраняй из черновика (формат MM:SS)
- заголовки короткие, на русском, ошибки ASR исправлены
Верни строго JSON:
{{
  "chapters": [
    {{
      "time": "00:00",
      "title": "Название главы",
      "subtopics": [{{"time": "00:00", "title": "Подтема"}}]
    }}
  ]
}}

Черновик:
{condensed}
"""
    print("[LLM] Финальная сборка оглавления...", flush=True)
    data = ollama_chat_json(final_prompt)
    return data.get("chapters", [])


def fallback_toc(blocks):
    # Если LLM не смог — просто режем на блоки по 10 минут
    chapters = []
    step = 600.0
    cur = None
    for b in blocks:
        bucket = int(b["start"] // step)
        if cur is None or cur["bucket"] != bucket:
            if cur:
                chapters.append({"time": fmt(cur["start"]), "title": cur["title"], "subtopics": []})
            cur = {"bucket": bucket, "start": b["start"], "title": b["text"][:60]}
    if cur:
        chapters.append({"time": fmt(cur["start"]), "title": cur["title"], "subtopics": []})
    return chapters


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)

    if not VIDEOS_DIR.exists():
        raise FileNotFoundError(f"Папка с видео не найдена: {VIDEOS_DIR}")

    videos = sorted(
        p for p in VIDEOS_DIR.rglob("*")
        if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
    )
    if not videos:
        print(f"В {VIDEOS_DIR} не найдено видеофайлов.")
        return

    print(f"Найдено видео: {len(videos)}", flush=True)

    model = WhisperModel(
        WHISPER_MODEL,
        device="cpu",
        compute_type=COMPUTE_TYPE,
        cpu_threads=os.cpu_count() or 4,
        local_files_only=os.path.isdir(WHISPER_MODEL),
    )

    done, skipped, failed = 0, 0, 0

    for idx, video_path in enumerate(videos, 1):
        rel = video_path.relative_to(VIDEOS_DIR)
        out_txt = OUTPUT_DIR / rel.with_suffix(".txt")
        out_json = OUTPUT_DIR / rel.with_suffix(".json")

        if out_txt.exists() and out_txt.stat().st_size > 10 and not FORCE:
            print(f"[{idx}/{len(videos)}] Пропускаю (уже есть): {rel}", flush=True)
            skipped += 1
            continue

        try:
            print(f"\n=== [{idx}/{len(videos)}] {rel} ===", flush=True)
            segments = transcribe_video(model, video_path)

            if not segments:
                print("  Пустой транскрипт, пропускаю.", flush=True)
                failed += 1
                continue

            # 1) СРАЗУ сохраняем сырой транскрипт, чтобы не потерять работу Whisper
            tr_txt = TRANSCRIPTS_DIR / rel.with_suffix(".txt")
            tr_json = TRANSCRIPTS_DIR / rel.with_suffix(".json")
            tr_txt.parent.mkdir(parents=True, exist_ok=True)
            tr_txt.write_text(
                "\n".join(f"[{fmt(s['start'])}] {s['text']}" for s in segments) + "\n",
                encoding="utf-8",
            )
            tr_json.write_text(json.dumps(segments, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"  Транскрипт сохранён: {tr_txt}", flush=True)

            # 2) Готовим оглавление через LLM
            blocks = build_blocks(segments, block_dur=60.0)
            valid_seconds = sorted({int(round(b["start"])) for b in blocks})

            try:
                chapters = ask_llm_for_toc(blocks)
            except Exception as e:
                print(f"  [LLM] Ошибка: {e}. Делаю простое оглавление.", flush=True)
                chapters = fallback_toc(blocks)

            if not chapters:
                chapters = fallback_toc(blocks)

            def snap(ts: str) -> str:
                target = parse_ts(ts)
                nearest = min(valid_seconds, key=lambda x: abs(x - target))
                return fmt(nearest)

            toc = []
            lines = []
            for ch in chapters:
                ch_t = snap(ch.get("time", "00:00"))
                ch_title = ch.get("title", "Тема").strip()
                lines.append(f"{ch_t} — {ch_title}")
                subs = []
                for sub in ch.get("subtopics", []):
                    sub_t = snap(sub.get("time", ch_t))
                    sub_title = sub.get("title", "").strip()
                    lines.append(f"    {sub_t} — {sub_title}")
                    subs.append({"time": sub_t, "title": sub_title})
                toc.append({"time": ch_t, "title": ch_title, "subtopics": subs})

            out_txt.parent.mkdir(parents=True, exist_ok=True)
            out_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
            out_json.write_text(json.dumps(toc, ensure_ascii=False, indent=2), encoding="utf-8")

            print(f"  Готово: {out_txt}", flush=True)
            done += 1

        except Exception as e:
            print(f"  Ошибка на {rel}: {e}", flush=True)
            failed += 1

    print(f"\nИтог: обработано {done}, пропущено {skipped}, ошибок {failed}", flush=True)


if __name__ == "__main__":
    main()