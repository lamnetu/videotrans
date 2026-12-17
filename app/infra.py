import html
import json
import subprocess
import tempfile
from pathlib import Path
import requests

from config import Settings
from models import Segment, Chapter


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


class FFmpegMedia:
    @staticmethod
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

    @staticmethod
    def extract_wav_chunk(video_path: Path, start: float, dur: float, out_wav: Path):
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


class OllamaClient:
    def __init__(self, settings: Settings):
        self.api = settings.ollama_api
        self.model = settings.llm_model
        self.num_ctx = settings.num_ctx
        self.num_predict = settings.num_predict

    def chat_json(self, prompt: str, timeout: int = 1800) -> dict:
        r = requests.post(
            f"{self.api}/api/chat",
            json={
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
                "format": "json",
                "keep_alive": "15s",
                "options": {
                    "temperature": 0.1,
                    "num_ctx": self.num_ctx,
                    "num_predict": self.num_predict,
                },
            },
            timeout=timeout,
        )
        if r.status_code != 200:
            raise RuntimeError(f"Ollama HTTP {r.status_code}: {r.text[:500]}")
        return json.loads(r.json()["message"]["content"])


class CacheStore:
    """Чтение/запись чанков и итоговых транскриптов."""

    def __init__(self, settings: Settings):
        self.settings = settings

    def chunk_path(self, rel: Path, idx: int) -> Path:
        return self.settings.chunks_dir / rel.parent / rel.stem / f"part{idx:03d}.json"

    def load_chunk(self, path: Path) -> list[Segment] | None:
        if path.exists() and path.stat().st_size > 10 and not self.settings.force:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                return [Segment(**x) for x in raw]
            except Exception:
                return None
        return None

    def save_chunk(self, path: Path, segments: list[Segment]):
        path.parent.mkdir(parents=True, exist_ok=True)
        data = [{"start": s.start, "end": s.end, "text": s.text} for s in segments]
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def load_transcript(self, rel: Path) -> list[Segment] | None:
        tr_json = self.settings.transcripts_dir / rel.with_suffix(".json")
        if tr_json.exists() and tr_json.stat().st_size > 10 and not self.settings.force:
            try:
                raw = json.loads(tr_json.read_text(encoding="utf-8"))
                if isinstance(raw, list) and raw:
                    return [Segment(**x) for x in raw]
            except Exception:
                pass
        return None

    def save_transcript(self, rel: Path, segments: list[Segment]):
        tr_txt = self.settings.transcripts_dir / rel.with_suffix(".txt")
        tr_json = self.settings.transcripts_dir / rel.with_suffix(".json")
        tr_txt.parent.mkdir(parents=True, exist_ok=True)
        tr_txt.write_text(
            "\n".join(f"[{fmt(s.start)}] {s.text}" for s in segments) + "\n",
            encoding="utf-8",
        )
        data = [{"start": s.start, "end": s.end, "text": s.text} for s in segments]
        tr_json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


class Exporter:
    def __init__(self, settings: Settings):
        self.settings = settings

    def result_txt_path(self, rel: Path) -> Path:
        return self.settings.result_dir / rel.with_suffix(".txt")

    def json_path(self, rel: Path) -> Path:
        return self.settings.json_dir / rel.with_suffix(".json")

    def html_path(self, rel: Path) -> Path:
        return self.settings.html_dir / rel.with_suffix(".html")

    def save_all(self, rel: Path, chapters: list[Chapter]):
        txt_path = self.result_txt_path(rel)
        txt_path.parent.mkdir(parents=True, exist_ok=True)

        lines = []
        for ch in chapters:
            lines.append(f"{ch.time} — {ch.title}")
            for sub in ch.subtopics:
                lines.append(f"    {sub.time} — {sub.title}")
        txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        json_path = self.json_path(rel)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_data = [
            {
                "time": ch.time,
                "title": ch.title,
                "subtopics": [{"time": s.time, "title": s.title} for s in ch.subtopics],
            }
            for ch in chapters
        ]
        json_path.write_text(json.dumps(json_data, ensure_ascii=False, indent=2), encoding="utf-8")

        self._write_html(rel, chapters, self.html_path(rel))

    def _write_html(self, rel: Path, chapters: list[Chapter], out_html: Path):
        host_root = Path(self.settings.videos_host_dir) if self.settings.videos_host_dir else self.settings.videos_dir
        video_uri = (host_root / rel).as_uri()

        items = []
        for ch in chapters:
            sec = parse_ts(ch.time)
            items.append(
                f'<li class="chapter"><a href="#" data-t="{sec}">'
                f'<span class="ts">{html.escape(ch.time)}</span> '
                f'{html.escape(ch.title)}</a></li>'
            )
            for sub in ch.subtopics:
                sub_sec = parse_ts(sub.time)
                items.append(
                    f'<li class="sub"><a href="#" data-t="{sub_sec}">'
                    f'<span class="ts">{html.escape(sub.time)}</span> '
                    f'{html.escape(sub.title)}</a></li>'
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