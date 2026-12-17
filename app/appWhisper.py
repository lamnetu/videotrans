import html
import json
import math
import os
import re
import subprocess
import tempfile
from pathlib import Path
import requests
from faster_whisper import WhisperModel
from it_terms import fix_it_terms

VIDEOS_DIR = Path(os.environ.get("VIDEOS_DIR", "/videos"))
VIDEOS_HOST_DIR = os.environ.get("VIDEOS_HOST_DIR") or None
OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", "/workspace/output"))

RESULT_DIR = OUTPUT_DIR / "1_ГОТОВОЕ_ОГЛАВЛЕНИЕ"
EXTRAS_DIR = OUTPUT_DIR / "2_ДОПОЛНИТЕЛЬНО"
EXTRAS_HTML_DIR = EXTRAS_DIR / "html_плеер"
EXTRAS_JSON_DIR = EXTRAS_DIR / "json"
TECH_DIR = OUTPUT_DIR / "3_ТЕХ_ДАННЫЕ_РАЗРАБОТЧИКА"
TRANSCRIPTS_DIR = TECH_DIR / "transcripts"
CHUNKS_DIR = TECH_DIR / "chunks"

OLLAMA_API = os.environ.get("OLLAMA_API_URL", "http://ollama:11434")
LLM_MODEL = os.environ.get("LLM_MODEL", "qwen2.5:7b")
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "/workspace/models/faster-whisper-small")
COMPUTE_TYPE = os.environ.get("COMPUTE_TYPE", "int8")
INITIAL_PROMPT = os.environ.get(
    "INITIAL_PROMPT",
    "Мастер-класс на русском языке по программированию. Symfony, PHPStorm, PHP, MySQL, "
    "OpenServer, phpMyAdmin, ноутбук, Docker, RabbitMQ, Apache Kafka, Composer, API, "
    "контроллеры, сервисы, сущности, миграции, бэкенд, фронтенд, Nginx, JavaScript, Vue.js."
)
FORCE = os.environ.get("FORCE", "0") == "1"
REBUILD_OUTLINES = os.environ.get("REBUILD_OUTLINES", "0") == "1"
CHUNK_SEC = int(os.environ.get("CHUNK_SEC", "900"))  # 15 минут

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v"}
EXCLUDE_PARTS = {"tests", "node_modules", "vendor", ".git", "var"}

NUM_CTX = 16384
NUM_PREDICT = 4096
BLOCK_DUR = 300.0
MAX_CHARS_PER_BLOCK = 120
MAX_BLOCKS = 50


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


def ollama_chat_json(prompt: str, timeout: int = 1800) -> dict:
    r = requests.post(
        f"{OLLAMA_API}/api/chat",
        json={
            "model": LLM_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "format": "json",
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
    return json.loads(r.json()["message"]["content"])


def get_duration(video_path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ],
        text=True,
    )
    return float(out.strip())


def extract_wav_chunk(video_path: Path, start: float, dur: float, out_wav: Path):
    # Без AGC и без нормализации громкости (по выводам статьи AGC ухудшает WER)
    cmd = [
        "ffmpeg", "-y",
        "-ss", str(start),
        "-i", str(video_path),
        "-t", str(dur),
        "-vn", "-ac", "1", "-ar", "16000", "-acodec", "pcm_s16le",
        str(out_wav),
    ]
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0 or not out_wav.exists() or out_wav.stat().st_size < 1000:
        raise RuntimeError(f"ffmpeg chunk failed: {res.stderr[-400:]}")


def transcribe_video_chunked(model: WhisperModel, video_path: Path, rel: Path):
    total = get_duration(video_path)
    n_chunks = max(1, int(math.ceil(total / CHUNK_SEC)))
    chunks_dir = CHUNKS_DIR / rel.parent / rel.stem
    chunks_dir.mkdir(parents=True, exist_ok=True)

    print(f"[Whisper] {video_path.name}: {total/60:.1f} мин, кусков {n_chunks} по {CHUNK_SEC}с", flush=True)

    all_segments = []
    tmp_wav = Path(tempfile.gettempdir()) / f"{video_path.stem}_chunk.wav"

    for idx in range(n_chunks):
        part_json = chunks_dir / f"part{idx:03d}.json"
        start = idx * CHUNK_SEC
        dur = min(CHUNK_SEC, total - start)

        if part_json.exists() and part_json.stat().st_size > 10 and not FORCE:
            part_segments = json.loads(part_json.read_text(encoding="utf-8"))
            print(f"  [chunk {idx+1}/{n_chunks}] готов, пропускаю", flush=True)
        else:
            print(f"  [chunk {idx+1}/{n_chunks}] {fmt(start)}–{fmt(start+dur)}", flush=True)
            try:
                extract_wav_chunk(video_path, start, dur, tmp_wav)
                segments_iter, _ = model.transcribe(
                    str(tmp_wav),
                    language="ru",
                    vad_filter=False,  # по статье: без внутреннего VAD, чтобы не резать паузы и слова
                    beam_size=5,
                    condition_on_previous_text=False,
                    initial_prompt=INITIAL_PROMPT,
                    log_progress=True,
                )
                part_segments = []
                for s in segments_iter:
                    txt = fix_it_terms(s.text.strip())
                    if txt:
                        part_segments.append({
                            "start": round(start + s.start, 2),
                            "end": round(start + s.end, 2),
                            "text": txt,
                        })
            except Exception as e:
                print(f"  [chunk {idx+1}/{n_chunks}] ОШИБКА: {e}", flush=True)
                part_segments = []
            finally:
                tmp_wav.unlink(missing_ok=True)

            part_json.write_text(
                json.dumps(part_segments, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

        all_segments.extend(part_segments)

    return all_segments


def get_segments(model, video_path: Path, rel: Path, tr_json: Path, tr_txt: Path):
    if tr_json.exists() and tr_json.stat().st_size > 10 and not FORCE:
        try:
            data = json.loads(tr_json.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                print(f"  Беру готовый транскрипт: {tr_json}", flush=True)
                return data
        except Exception as e:
            print(f"  Не смог прочитать {tr_json}: {e}", flush=True)

    segments = transcribe_video_chunked(model, video_path, rel)
    if not segments:
        return []

    tr_txt.parent.mkdir(parents=True, exist_ok=True)
    tr_txt.write_text(
        "\n".join(f"[{fmt(s['start'])}] {s['text']}" for s in segments) + "\n",
        encoding="utf-8",
    )
    tr_json.write_text(json.dumps(segments, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  Сырой транскрипт сохранён: {tr_txt}", flush=True)
    return segments


def build_compressed_outline(segments):
    blocks = []
    cur_start, cur_texts, last_end = None, [], None

    def flush():
        if cur_texts:
            full = " ".join(cur_texts).strip()
            short = full[:MAX_CHARS_PER_BLOCK].rsplit(" ", 1)[0]
            if len(full) > MAX_CHARS_PER_BLOCK:
                short += "…"
            blocks.append({"start": cur_start, "end": last_end, "text": short})

    for seg in segments:
        if cur_start is None:
            cur_start = seg["start"]
        if seg["end"] - cur_start > BLOCK_DUR and cur_texts:
            flush()
            cur_start, cur_texts = seg["start"], []
        cur_texts.append(seg["text"])
        last_end = seg["end"]
    flush()

    if len(blocks) > MAX_BLOCKS:
        stride = math.ceil(len(blocks) / MAX_BLOCKS)
        blocks = blocks[::stride]

    return blocks


def ask_llm_for_outline(blocks):
    transcript_text = "\n".join(f"[{fmt(b['start'])}] {b['text']}" for b in blocks)

    prompt = f"""Ты — редактор образовательных видео.
Ниже сжатый обзор всего урока с таймкодами.

КРИТИЧЕСКИ ВАЖНО:
1. Верхний уровень "chapters" — СТРОГО от 1 до 5 крупных тем на всё видео.
2. Если событий много, объединяй их в 3–5 крупных этапов.
3. Внутри каждой крупной темы в "subtopics" должно быть от 2 до 7 конкретных подтем с таймкодами.
4. Таймкоды бери только из обзора (формат MM:SS или HH:MM:SS).
5. Исправляй очевидные ошибки распознавания речи (Symфоне -> Symfony, подзадач -> под задачу).
6. Никаких пояснений, верни только JSON строго в таком формате:

{{
  "chapters": [
    {{
      "time": "00:00",
      "title": "Название крупной темы",
      "subtopics": [
        {{"time": "03:12", "title": "Название подтемы"}},
        {{"time": "12:40", "title": "Название подтемы"}}
      ]
    }}
  ]
}}

Обзор урока:
{transcript_text}
"""
    print(f"[LLM] Сжатый обзор: {len(transcript_text)} символов, {len(blocks)} блоков", flush=True)
    data = ollama_chat_json(prompt)
    chapters = data.get("chapters", [])

    chapters = [c for c in chapters if isinstance(c, dict) and c.get("title")]
    if len(chapters) > 5:
        n_groups = min(5, len(chapters))
        per = math.ceil(len(chapters) / n_groups)
        grouped = []
        for i in range(0, len(chapters), per):
            part = chapters[i:i + per]
            grouped.append({
                "time": part[0].get("time", "00:00"),
                "title": part[0].get("title", f"Раздел {len(grouped) + 1}"),
                "subtopics": [
                    {"time": x.get("time", "00:00"), "title": x.get("title", "")}
                    for x in part[1:] if x.get("title")
                ],
            })
        chapters = grouped[:5]

    return chapters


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
    for d in (RESULT_DIR, EXTRAS_HTML_DIR, EXTRAS_JSON_DIR, TRANSCRIPTS_DIR, CHUNKS_DIR):
        d.mkdir(parents=True, exist_ok=True)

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
                print(f"[{idx}/{len(videos)}] Пропускаю (уже есть): {rel}", flush=True)
                skipped += 1
                continue

        try:
            print(f"\n=== [{idx}/{len(videos)}] {rel} ===", flush=True)
            segments = get_segments(model, video_path, rel, tr_json, tr_txt)
            if not segments:
                print("  Пустой транскрипт, пропускаю.", flush=True)
                failed += 1
                continue

            blocks = build_compressed_outline(segments)
            valid_seconds = sorted({int(round(s["start"])) for s in segments})

            try:
                chapters = ask_llm_for_outline(blocks)
            except Exception as e:
                print(f"  [LLM] Ошибка: {e}. Использую аварийное оглавление.", flush=True)
                chapters = fallback_toc(blocks)

            def snap(ts: str) -> str:
                target = parse_ts(ts)
                nearest = min(valid_seconds, key=lambda x: abs(x - target))
                return fmt(nearest)

            toc, lines = [], []
            for ch in chapters:
                ch_t = snap(ch.get("time", "00:00"))
                ch_title = fix_it_terms(ch.get("title", "Тема").strip())
                lines.append(f"{ch_t} — {ch_title}")
                subs = []
                for sub in ch.get("subtopics", []):
                    sub_t = snap(sub.get("time", ch_t))
                    sub_title = fix_it_terms(sub.get("title", "").strip())
                    if sub_title:
                        lines.append(f"    {sub_t} — {sub_title}")
                        subs.append({"time": sub_t, "title": sub_title})
                toc.append({"time": ch_t, "title": ch_title, "subtopics": subs})

            out_txt.parent.mkdir(parents=True, exist_ok=True)
            out_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
            out_json.parent.mkdir(parents=True, exist_ok=True)
            out_json.write_text(json.dumps(toc, ensure_ascii=False, indent=2), encoding="utf-8")
            write_html(toc, rel, out_html)
            print(f"  ГОТОВО: {out_txt}", flush=True)
            done += 1
        except Exception as e:
            print(f"  Ошибка на {rel}: {e}", flush=True)
            failed += 1

    print(f"\nИтог: обработано {done}, пропущено {skipped}, ошибок {failed}", flush=True)


if __name__ == "__main__":
    main()