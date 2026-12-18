import json
import math
from pathlib import Path

from config import Settings
from infra import OllamaClient, fmt, parse_ts
from it_terms import fix_it_terms
from models import Segment, Chapter, Subtopic


def build_compressed_outline(segments: list[Segment], settings: Settings) -> list[Segment]:
    blocks: list[Segment] = []
    cur_start, cur_texts, last_end = None, [], None

    def flush():
        if cur_texts:
            full = " ".join(cur_texts).strip()
            short = full[:settings.max_chars_per_block].rsplit(" ", 1)[0]
            if len(full) > settings.max_chars_per_block:
                short += "…"
            blocks.append(Segment(start=cur_start, end=last_end, text=short))

    for seg in segments:
        if cur_start is None:
            cur_start = seg.start
        if seg.end - cur_start > settings.block_dur and cur_texts:
            flush()
            cur_start, cur_texts = seg.start, []
        cur_texts.append(seg.text)
        last_end = seg.end
    flush()

    if len(blocks) > settings.max_blocks:
        stride = math.ceil(len(blocks) / settings.max_blocks)
        blocks = blocks[::stride]

    return blocks


def fallback_toc(blocks: list[Segment]) -> list[Chapter]:
    chapters, step, cur = [], 600.0, None
    for b in blocks:
        bucket = int(b.start // step)
        if cur is None or cur["bucket"] != bucket:
            if cur:
                chapters.append(Chapter(time=fmt(cur["start"]), title=cur["title"]))
            cur = {"bucket": bucket, "start": b.start, "title": b.text[:60] + "…"}
    if cur:
        chapters.append(Chapter(time=fmt(cur["start"]), title=cur["title"]))
    return chapters


def ask_llm_for_outline(
    blocks: list[Segment],
    rel: Path,
    llm: OllamaClient,
    settings: Settings,
) -> list[Chapter]:
    transcript_text = "\n".join(f"[{fmt(b.start)}] {b.text}" for b in blocks)
    last_ts = fmt(blocks[-1].start)

    prompt = f"""Ты — редактор образовательных видео.
    Ниже сжатый обзор всего урока с таймкодами.

    КРИТИЧЕСКИ ВАЖНО:
    1. Верхний уровень "chapters" — СТРОГО от 1 до 5 крупных тем на всё видео.
    2. Если событий много, объединяй их в 3–5 крупных этапов.
    3. Внутри каждой крупной темы в "subtopics" должно быть от 2 до 7 конкретных подтем с таймкодами.
    4. Таймкоды бери только из обзора (формат MM:SS или HH:MM:SS).
    5. Исправляй очевидные ошибки распознавания речи (Symфоне -> Symfony, подзадач -> под задачу).
    6. ОБЯЗАТЕЛЬНО покрыть весь урок от начала до конца: последняя тема/подтема должна иметь таймкод близкий к последнему блоку обзора ({last_ts}). Нельзя обрывать оглавление на середине.
    7. Никаких пояснений, верни только JSON строго в таком формате:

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
    debug_dir = settings.outline_debug_dir
    prompt_file = debug_dir / rel.with_suffix(".prompt.txt")
    response_file = debug_dir / rel.with_suffix(".response.txt")
    error_file = debug_dir / rel.with_suffix(".error.txt")

    prompt_file.parent.mkdir(parents=True, exist_ok=True)
    response_file.unlink(missing_ok=True)
    error_file.unlink(missing_ok=True)

    prompt_file.write_text(prompt, encoding="utf-8")
    print(f"[LLM] Сжатый обзор: {len(transcript_text)} символов, {len(blocks)} блоков", flush=True)

    try:
        data = llm.chat_json(prompt)
        response_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        raw_chapters = data.get("chapters", [])
    except Exception as e:
        error_file.write_text(str(e), encoding="utf-8")
        print(f"  [LLM] Ошибка: {e}", flush=True)
        raise

    chapters: list[Chapter] = []
    for c in raw_chapters:
        if not isinstance(c, dict) or not c.get("title"):
            continue
        subs = [
            Subtopic(time=x.get("time", "00:00"), title=x.get("title", ""))
            for x in c.get("subtopics", [])
            if x.get("title")
        ]
        chapters.append(Chapter(time=c.get("time", "00:00"), title=c["title"], subtopics=subs))

    if len(chapters) > 5:
        n_groups = min(5, len(chapters))
        per = math.ceil(len(chapters) / n_groups)
        grouped: list[Chapter] = []
        for i in range(0, len(chapters), per):
            part = chapters[i:i + per]
            first = part[0]
            subs = [Subtopic(time=x.time, title=x.title) for x in part[1:]]
            grouped.append(Chapter(time=first.time, title=first.title, subtopics=subs))
        chapters = grouped[:5]

    return chapters


def normalize_chapters(chapters: list[Chapter], segments: list[Segment]) -> list[Chapter]:
    valid_seconds = sorted({int(round(s.start)) for s in segments})

    def snap(ts: str) -> str:
        target = parse_ts(ts)
        nearest = min(valid_seconds, key=lambda x: abs(x - target))
        return fmt(nearest)

    out: list[Chapter] = []
    for ch in chapters:
        ch_t = snap(ch.time)
        title = fix_it_terms(ch.title.strip())
        subs: list[Subtopic] = []
        for sub in ch.subtopics:
            sub_t = snap(sub.time)
            sub_title = fix_it_terms(sub.title.strip())
            if sub_title:
                subs.append(Subtopic(time=sub_t, title=sub_title))
        out.append(Chapter(time=ch_t, title=title, subtopics=subs))
    return out