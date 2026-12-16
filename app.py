import html
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
import requests
from faster_whisper import WhisperModel

VIDEOS_DIR = Path(os.environ.get("VIDEOS_DIR", "/videos"))
VIDEOS_HOST_DIR = os.environ.get("VIDEOS_HOST_DIR") or None
OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", "/workspace/output"))

# Чёткая структура: 1 — готовый результат, 2 — доп. форматы, 3 — тех. данные
RESULT_DIR = OUTPUT_DIR / "1_ГОТОВОЕ_ОГЛАВЛЕНИЕ"
EXTRAS_DIR = OUTPUT_DIR / "2_ДОПОЛНИТЕЛЬНО"
EXTRAS_HTML_DIR = EXTRAS_DIR / "html_плеер"
EXTRAS_JSON_DIR = EXTRAS_DIR / "json"
TECH_DIR = OUTPUT_DIR / "3_ТЕХ_ДАННЫЕ_РАЗРАБОТЧИКА"
TRANSCRIPTS_DIR = TECH_DIR / "transcripts"
LLM_LOGS_DIR = TECH_DIR / "llm_логи"

OLLAMA_API = os.environ.get("OLLAMA_API_URL", "http://ollama:11434")
LLM_MODEL = os.environ.get("LLM_MODEL", "qwen2.5:7b")
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "/workspace/models/faster-whisper-base")
COMPUTE_TYPE = os.environ.get("COMPUTE_TYPE", "int8")
INITIAL_PROMPT = os.environ.get("INITIAL_PROMPT") or None
FORCE = os.environ.get("FORCE", "0") == "1"
REBUILD_OUTLINES = os.environ.get("REBUILD_OUTLINES", "0") == "1"

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v"}
EXCLUDE_PARTS = {"tests", "node_modules", "vendor", ".git", "var"}

NUM_CTX = 16384
NUM_PREDICT = 2048
MAX_OUTLINE_CHARS = 9000


def fmt(sec: float) -> str:
    sec = int(round(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def parse_ts(t: str) -> int:
    parts = str(t).strip().split(":")
    try:
        if len(parts) == 3:
            h, m, s = map(int, parts)
            return h * 3600 + m * 60 + s
        if len(parts) == 2:
            m, s = map(int, parts)
            return m * 60 + s
    except Exception:
        pass
    return 0


def ollama_chat(prompt: str, timeout: int = 1800) -> str:
    r = requests.post(
        f"{OLLAMA_API}/api/chat",
        json={
            "model": LLM_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "keep_alive": "15s",
            "options": {
                "temperature": 0.1,
                "num_ctx": NUM_CTX,
                "num_predict": NUM_PREDICT,
            },
        },
        timeout=timeout,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Ollama HTTP {r.status_code}: {r.text[:500]}")
    return r.json()["message"]["content"]


def extract_wav(video_path: Path) -> Path:
    tmp_wav = Path(tempfile.gettempdir()) / f"{video_path.stem}.wav"
    cmd = [
        "ffmpeg", "-y", "-i", str(video_path),
        "-vn", "-ac", "1", "-ar", "16000", "-acodec", "pcm_s16le",
        str(tmp_wav),
    ]
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0 or not tmp_wav.exists():
        raise RuntimeError(f"ffmpeg не смог извлечь аудио: {res.stderr[-500:]}")
    return tmp_wav


def transcribe_video(model: WhisperModel, video_path: Path):
    print(f"\n[Whisper] Транскрибирую: {video_path.name}", flush=True)
    tmp_wav = None
    try:
        tmp_wav = extract_wav(video_path)
        segments_iter, _ = model.transcribe(
            str(tmp_wav),
            language="ru",
            vad_filter=True,
            beam_size=5,
            initial_prompt=INITIAL_PROMPT,
            log_progress=True,
        )
        return [
            {"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()}
            for s in segments_iter
        ]
    finally:
        if tmp_wav and tmp_wav.exists():
            tmp_wav.unlink(missing_ok=True)


def get_segments(model, video_path: Path, tr_json: Path, tr_txt: Path):
    if tr_json.exists() and tr_json.stat().st_size > 10 and not FORCE:
        try:
            data = json.loads(tr_json.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                print(f"  Беру готовый транскрипт: {tr_json}", flush=True)
                return data
        except Exception as e:
            print(f"  Не смог прочитать {tr_json}: {e}", flush=True)

    segments = transcribe_video(model, video_path)
    if not segments:
        return []

    tr_txt.parent.mkdir(parents=True, exist_ok=True)
    tr_txt.write_text(
        "\n".join(f"[{fmt(s['start'])}] {s['text']}" for s in segments) + "\n",
        encoding="utf-8",
    )
    tr_json.write_text(json.dumps(segments, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  Сырой транскрипт сохранён: {tr_txt} и {tr_json.name}", flush=True)
    return segments


def build_compressed_outline(segments, block_dur=180.0, max_chars_per_block=140):
    blocks = []
    cur_start, cur_texts, last_end = None, [], None

    def flush():
        if cur_texts:
            full = " ".join(cur_texts).strip()
            short = full[:max_chars_per_block].rsplit(" ", 1)[0]
            if len(full) > max_chars_per_block:
                short += "…"
            blocks.append({"start": cur_start, "end": last_end, "text": short})

    for seg in segments:
        if cur_start is None:
            cur_start = seg["start"]
        if seg["end"] - cur_start > block_dur and cur_texts:
            flush()
            cur_start, cur_texts = seg["start"], []
        cur_texts.append(seg["text"])
        last_end = seg["end"]
    flush()
    return blocks


def parse_outline_text(raw: str):
    chapters, current = [], None
    for line in raw.splitlines():
        if not line.strip() or line.strip().startswith("```"):
            continue
        is_indented = line.startswith(("  ", "\t")) or line.lstrip().startswith(("-", "*", "•"))
        m = re.match(r"^\s*[-*•]?\s*(\d{1,2}:\d{2}(?::\d{2})?)\s*[-—–:|]*\s*(.+)$", line)
        if not m:
            continue
        ts, title = m.group(1), m.group(2).strip().strip('"')
        if not title:
            continue
        if is_indented and current is not None:
            current["subtopics"].append({"time": ts, "title": title})
        else:
            current = {"time": ts, "title": title, "subtopics": []}
            chapters.append(current)
    return chapters


def ask_llm_for_outline(blocks, rel: Path):
    transcript_text = "\n".join(f"[{fmt(b['start'])}] {b['text']}" for b in blocks)

    # Защита от переполнения контекста Ollama (400 Bad Request)
    if len(transcript_text) > MAX_OUTLINE_CHARS:
        stride = max(1, len(blocks) // 55)
        sampled = blocks[::stride]
        if blocks and blocks[-1] not in sampled:
            sampled.append(blocks[-1])
        blocks = sampled
        transcript_text = "\n".join(f"[{fmt(b['start'])}] {b['text']}" for b in blocks)

    prompt = f"""Ты — редактор образовательных видео.
Ниже сжатый обзор всего урока: каждые несколько минут показано начало фразы с таймкодом.

Задача:
1. Выдели 1–5 крупных смысловых тем всего видео.
2. В каждой теме выдели 2–5 подтем.
3. Таймкоды бери только из обзора (формат MM:SS или HH:MM:SS).
4. Исправь очевидные ошибки распознавания речи (Symфоне -> Symfony, подзадач -> под задачу).
5. Ответь ТОЛЬКО списком глав без пояснений и без JSON:
   Главная тема пишется без отступа, подтемы — с двумя пробелами в начале.
   Формат строго такой:

00:00 — Название крупной темы
  03:15 — Название подтемы
  12:40 — Название подтемы
25:00 — Вторая крупная тема
  28:10 — Название подтемы

Обзор урока:
{transcript_text}
"""
    prompt_file = LLM_LOGS_DIR / rel.with_suffix(".prompt.txt")
    response_file = LLM_LOGS_DIR / rel.with_suffix(".response.txt")
    error_file = LLM_LOGS_DIR / rel.with_suffix(".error.txt")

    prompt_file.parent.mkdir(parents=True, exist_ok=True)
    # Очищаем старые ответы/ошибки перед новым запуском, чтобы не копился мусор
    for f in (response_file, error_file):
        f.unlink(missing_ok=True)

    prompt_file.write_text(prompt, encoding="utf-8")
    print(f"[LLM] Сжатый обзор: {len(transcript_text)} символов, {len(blocks)} блоков", flush=True)
    try:
        raw = ollama_chat(prompt)
        response_file.write_text(raw, encoding="utf-8")
        chapters = parse_outline_text(raw)
        if not chapters:
            raise ValueError("Не удалось распарсить ни одной главы из ответа LLM")
        return chapters
    except Exception as e:
        error_file.write_text(str(e), encoding="utf-8")
        print(f"  [LLM] Ошибка: {e}", flush=True)
        raise


def fallback_toc(blocks):
    chapters, step, cur = [], 600.0, None
    for b in blocks:
        bucket = int(b["start"] // step)
        if cur is None or cur["bucket"] != bucket:
            if cur:
                chapters.append({"time": fmt(cur["start"]), "title": cur["title"], "subtopics": []})
            cur = {"bucket": bucket, "start": b["start"], "title": b["text"][:60] + "…"}
    if cur:
        chapters.append({"time": fmt(cur["start"]), "title": cur["title"], "subtopics": []})
    return chapters


def write_html(toc, rel: Path, out_html: Path):
    host_root = Path(VIDEOS_HOST_DIR) if VIDEOS_HOST_DIR else VIDEOS_DIR
    host_video = host_root / rel
    video_uri = host_video.as_uri()

    items = []
    for ch in toc:
        sec = parse_ts(ch["time"])
        items.append(
            f'<li class="chapter"><a href="#" data-t="{sec}">'
            f'<span class="ts">{html.escape(ch["time"])}</span> '
            f'{html.escape(ch["title"])}</a></li>'
        )
        for sub in ch.get("subtopics", []):
            sub_sec = parse_ts(sub["time"])
            items.append(
                f'<li class="sub"><a href="#" data-t="{sub_sec}">'
                f'<span class="ts">{html.escape(sub["time"])}</span> '
                f'{html.escape(sub["title"])}</a></li>'
            )

    page = f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<title>{html.escape(rel.name)} — содержание</title>
<style>
body{{margin:0;font-family:system-ui,sans-serif;background:#111;color:#eee;}}
.wrap{{display:flex;height:100vh;}}
.player{{flex:1;background:#000;display:flex;align-items:center;justify-content:center;}}
video{{max-width:100%;max-height:100vh;width:100%;}}
.side{{width:420px;overflow-y:auto;padding:16px;box-sizing:border-box;background:#181818;}}
h1{{font-size:15px;margin:0 0 12px;}}
ul{{list-style:none;padding:0;margin:0;}}
li.chapter{{margin-top:12px;font-weight:600;}}
li.sub{{margin-left:18px;font-size:13px;font-weight:400;}}
a{{color:#8ab4f8;text-decoration:none;display:block;padding:4px 6px;border-radius:6px;}}
a:hover{{background:#263238;}}
.ts{{display:inline-block;min-width:58px;color:#aaa;font-variant-numeric:tabular-nums;}}
</style></head><body>
<div class="wrap">
  <div class="player"><video id="v" controls src="{html.escape(video_uri)}"></video></div>
  <div class="side"><h1>{html.escape(rel.name)}</h1><ul>{''.join(items)}</ul></div>
</div>
<script>
const v = document.getElementById('v');
document.querySelectorAll('a[data-t]').forEach(a => {{
  a.addEventListener('click', e => {{
    e.preventDefault();
    v.currentTime = parseInt(a.dataset.t, 10);
    v.play();
  }});
}});
</script></body></html>"""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(page, encoding="utf-8")


def main():
    for d in (RESULT_DIR, EXTRAS_HTML_DIR, EXTRAS_JSON_DIR, TRANSCRIPTS_DIR, LLM_LOGS_DIR):
        d.mkdir(parents=True, exist_ok=True)

    if not VIDEOS_DIR.exists():
        raise FileNotFoundError(f"Папка с видео не найдена: {VIDEOS_DIR}")

    videos = sorted(
        p for p in VIDEOS_DIR.rglob("*")
        if p.is_file()
        and p.suffix.lower() in VIDEO_EXTENSIONS
        and not (set(p.parts) & EXCLUDE_PARTS)
    )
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

        out_txt = RESULT_DIR / rel.with_suffix(".txt")
        out_json = EXTRAS_JSON_DIR / rel.with_suffix(".json")
        out_html = EXTRAS_HTML_DIR / rel.with_suffix(".html")
        tr_txt = TRANSCRIPTS_DIR / rel.with_suffix(".txt")
        tr_json = TRANSCRIPTS_DIR / rel.with_suffix(".json")

        if out_txt.exists() and out_txt.stat().st_size > 10 and not FORCE:
            if not (REBUILD_OUTLINES and tr_json.exists()):
                if out_json.exists() and not out_html.exists():
                    try:
                        toc = json.loads(out_json.read_text(encoding="utf-8"))
                        write_html(toc, rel, out_html)
                    except Exception:
                        pass
                print(f"[{idx}/{len(videos)}] Пропускаю (уже есть): {rel}", flush=True)
                skipped += 1
                continue

        try:
            print(f"\n=== [{idx}/{len(videos)}] {rel} ===", flush=True)
            segments = get_segments(model, video_path, tr_json, tr_txt)
            if not segments:
                print("  Пустой транскрипт, пропускаю.", flush=True)
                failed += 1
                continue

            blocks = build_compressed_outline(segments, block_dur=180.0, max_chars_per_block=140)
            valid_seconds = sorted({int(round(s["start"])) for s in segments})

            try:
                chapters = ask_llm_for_outline(blocks, rel)
            except Exception:
                print("  Использую аварийное оглавление по 10-минутным блокам.", flush=True)
                chapters = fallback_toc(blocks)

            def snap(ts: str) -> str:
                target = parse_ts(ts)
                nearest = min(valid_seconds, key=lambda x: abs(x - target))
                return fmt(nearest)

            toc, lines = [], []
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

            # 1. Главный результат: только чистый .txt с оглавлением
            out_txt.parent.mkdir(parents=True, exist_ok=True)
            out_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")

            # 2. Дополнительно: JSON и HTML-плеер в отдельную папку
            out_json.parent.mkdir(parents=True, exist_ok=True)
            out_json.write_text(json.dumps(toc, ensure_ascii=False, indent=2), encoding="utf-8")
            write_html(toc, rel, out_html)

            print(f"  ГОТОВО (оглавление): {out_txt}", flush=True)
            done += 1

        except Exception as e:
            print(f"  Ошибка на {rel}: {e}", flush=True)
            failed += 1

    print(f"\nИтог: обработано {done}, пропущено {skipped}, ошибок {failed}", flush=True)


if __name__ == "__main__":
    main()