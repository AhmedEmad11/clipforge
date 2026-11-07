"""Pure transcript post-processing (FR-TRN-02, FR-TRN-06): no I/O, no Whisper import.

The engine yields raw segments; this module turns them into clean, monotonic segments and words
with contiguous global word indices (Phase 3 prompts reference words by that index).
"""

from collections.abc import Iterable
from dataclasses import dataclass, field

LANGUAGE_ENGLISH = "en"


@dataclass(frozen=True)
class RawWord:
    start_s: float
    end_s: float
    text: str
    prob: float | None = None


@dataclass(frozen=True)
class RawSegment:
    start_s: float
    end_s: float
    text: str
    words: tuple[RawWord, ...] = ()
    avg_logprob: float | None = None
    no_speech_prob: float | None = None


@dataclass(frozen=True)
class Word:
    idx: int  # global within the source, 0-based, contiguous
    start_s: float
    end_s: float
    text: str
    prob: float | None


@dataclass
class Segment:
    idx: int
    start_s: float
    end_s: float
    text: str
    words: list[Word] = field(default_factory=list)
    avg_logprob: float | None = None
    no_speech_prob: float | None = None


@dataclass(frozen=True)
class EngineChoice:
    device: str  # "cuda" | "cpu"
    model: str
    compute_type: str


class LanguageError(Exception):
    def __init__(self, language: str, probability: float) -> None:
        super().__init__(f"detected {language} (p={probability:.2f})")
        self.language = language
        self.probability = probability


def choose_engine(
    *,
    device_setting: str,
    cuda_device_count: int,
    model: str,
    cpu_model: str,
    compute_type: str,
) -> EngineChoice:
    """Pick device, model and compute type. `auto` uses CUDA when a device is visible, else CPU
    with the smaller CPU model. An explicit `cuda`/`cpu` is honored as given."""
    if device_setting not in ("auto", "cuda", "cpu"):
        raise ValueError(f"whisper_device must be auto, cuda or cpu (got {device_setting!r})")
    use_cuda = device_setting == "cuda" or (device_setting == "auto" and cuda_device_count > 0)
    device = "cuda" if use_cuda else "cpu"
    chosen_model = model if use_cuda else cpu_model
    if compute_type == "auto":
        compute_type = "float16" if use_cuda else "int8"
    return EngineChoice(device=device, model=chosen_model, compute_type=compute_type)


def check_language(
    language: str | None, probability: float, *, require_english: bool, threshold: float
) -> None:
    """Raise LanguageError when the audio is confidently not English (FR-TRN-06)."""
    if not require_english or not language:
        return
    if language.lower() != LANGUAGE_ENGLISH and probability >= threshold:
        raise LanguageError(language, probability)


def _clamp(value: float, low: float, high: float | None) -> float:
    value = max(value, low)
    return min(value, high) if high is not None else value


def normalize_segments(
    raw_segments: Iterable[RawSegment], duration_s: float | None = None
) -> list[Segment]:
    """Clean words, repair timestamps and assign indices.

    - word text is stripped; empty words are dropped
    - times are clamped to [0, duration], word starts never precede the previous word's end,
      and end >= start
    - a segment spans its first word start to its last word end (raw bounds when it has no words)
    - segments without text and words are dropped; indices are contiguous
    """
    high = duration_s if duration_s is not None and duration_s > 0 else None
    segments: list[Segment] = []
    word_idx = 0
    cursor = 0.0  # end of the previous word/segment: times never go backwards
    for raw in raw_segments:
        words: list[Word] = []
        for raw_word in raw.words:
            text = raw_word.text.strip()
            if not text:
                continue
            start = _clamp(raw_word.start_s, cursor, high)
            end = _clamp(raw_word.end_s, start, high)
            words.append(Word(word_idx, start, end, text, raw_word.prob))
            word_idx += 1
            cursor = end
        text = raw.text.strip()
        if words:
            start_s, end_s = words[0].start_s, words[-1].end_s
        elif text:
            start_s = _clamp(raw.start_s, cursor, high)
            end_s = _clamp(raw.end_s, start_s, high)
            cursor = end_s
        else:
            continue
        if not text:
            text = " ".join(w.text for w in words)
        segments.append(
            Segment(
                idx=len(segments),
                start_s=start_s,
                end_s=end_s,
                text=text,
                words=words,
                avg_logprob=raw.avg_logprob,
                no_speech_prob=raw.no_speech_prob,
            )
        )
    return segments
