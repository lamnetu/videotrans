from pathlib import Path
import json
import shutil

OUTPUT_DIR = Path("../output")
TRANSCRIPTS_DIR = OUTPUT_DIR / "transcripts"

SYMFONY = "Symfony-Master-Class"
KAFKA = "Apache-Kafka-Rabbit-MQ-Master-Class"


def detect_course(path: Path, stem: str) -> str:
    parts = path.parts
    if KAFKA in parts or "RabbitMQ" in stem or "Сайт_с_RabbitMQ" in stem:
        return KAFKA
    if SYMFONY in parts or stem.startswith("День"):
        return SYMFONY
    return "Other"


def is_raw_transcript(data) -> bool:
    return (
        isinstance(data, list)
        and len(data) > 0
        and isinstance(data[0], dict)
        and "start" in data[0]
        and "end" in data[0]
        and "text" in data[0]
    )


def fmt(sec: float) -> str:
    sec = int(round(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def main():
    found = {}  # (course, stem) -> (segments, source_path)

    # 1. Ищем все сырые транскрипты где угодно внутри output
    for json_path in OUTPUT_DIR.rglob("*.json"):
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not is_raw_transcript(data):
            continue

        stem = json_path.stem
        course = detect_course(json_path, stem)
        key = (course, stem)

        if key not in found or len(data) > len(found[key][0]):
            found[key] = (data, json_path)

    print(f"Найдено сырых транскриптов: {len(found)}")

    # 2. Переносим/сохраняем в канонический output/transcripts/<course>/<stem>.json и .txt
    tmp_dir = OUTPUT_DIR / "_clean_transcripts_tmp"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)

    for (course, stem), (segments, src) in found.items():
        dst_dir = tmp_dir / course
        dst_dir.mkdir(parents=True, exist_ok=True)

        dst_json = dst_dir / f"{stem}.json"
        dst_txt = dst_dir / f"{stem}.txt"

        dst_json.write_text(json.dumps(segments, ensure_ascii=False, indent=2), encoding="utf-8")
        dst_txt.write_text(
            "\n".join(f"[{fmt(s['start'])}] {s['text']}" for s in segments) + "\n",
            encoding="utf-8",
        )
        print(f"Сохранён: {course}/{stem}  ({len(segments)} сегментов, из {src})")

    # 3. Удаляем всё лишнее в output, кроме канонических transcripts
    for item in list(OUTPUT_DIR.iterdir()):
        if item.name in ("transcripts", "_clean_transcripts_tmp"):
            continue
        if item.is_dir():
            shutil.rmtree(item)
        else:
            item.unlink()
        print(f"Удалено: {item}")

    if TRANSCRIPTS_DIR.exists():
        shutil.rmtree(TRANSCRIPTS_DIR)
    tmp_dir.rename(TRANSCRIPTS_DIR)

    print("\nГотово. Очищенная структура:")
    for p in sorted(TRANSCRIPTS_DIR.rglob("*")):
        if p.is_file():
            print(" ", p)


if __name__ == "__main__":
    main()