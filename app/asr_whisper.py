import os
from pathlib import Path
from faster_whisper import WhisperModel
from it_terms import fix_it_terms
from models import Segment
from config import Settings


class WhisperStrategy:
    name = "whisper"

    def __init__(self, settings: Settings):
        self.initial_prompt = settings.initial_prompt
        self.model = WhisperModel(
            settings.whisper_model,
            device="cpu",
            compute_type=settings.compute_type,
            cpu_threads=os.cpu_count() or 4,
            local_files_only=os.path.isdir(settings.whisper_model),
        )

    def transcribe_chunk(self, wav_path: Path, start_offset: float) -> list[Segment]:
        segments_iter, _ = self.model.transcribe(
            str(wav_path),
            language="ru",
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=500, speech_pad_ms=200),
            beam_size=5,
            condition_on_previous_text=True,
            initial_prompt=self.initial_prompt,
            log_progress=True,
        )
        out: list[Segment] = []
        for s in segments_iter:
            txt = fix_it_terms(s.text.strip())
            if txt:
                out.append(Segment(
                    start=round(start_offset + s.start, 2),
                    end=round(start_offset + s.end, 2),
                    text=txt,
                ))
        return out