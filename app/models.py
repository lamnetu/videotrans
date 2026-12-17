from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass
class Segment:
    start: float
    end: float
    text: str


@dataclass
class Subtopic:
    time: str
    title: str


@dataclass
class Chapter:
    time: str
    title: str
    subtopics: list[Subtopic] = field(default_factory=list)


class ASRStrategy(Protocol):
    name: str

    def transcribe_chunk(self, wav_path: Path, start_offset: float) -> list[Segment]:
        ...