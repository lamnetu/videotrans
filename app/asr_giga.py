from pathlib import Path
from stt_ru import Transcriber
from it_terms import fix_it_terms
from models import Segment


class GigaStrategy:
    name = "giga"

    def __init__(self):
        self.transcriber = Transcriber()

    def transcribe_chunk(self, wav_path: Path, start_offset: float) -> list[Segment]:
        result = self.transcriber.transcribe(str(wav_path))
        out: list[Segment] = []
        for seg in result.segments:
            txt = fix_it_terms(seg.text.strip())
            if txt:
                out.append(Segment(
                    start=round(start_offset + seg.start, 2),
                    end=round(start_offset + seg.end, 2),
                    text=txt,
                ))
        return out