"""Owner-editable runtime settings: which keys exist and how a value is validated (FR-SET-01).

Pure: no database and no environment. The service layer stores the overrides and layers them
over the environment defaults (ADR 0010).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from app.core.captions import PRESET_ORDER
from app.core.enums import SourceLanguage

LAYOUTS = ("auto_crop", "fit_blur", "split")
WHISPER_DEVICES = ("auto", "cuda", "cpu")


class SettingsValidationError(Exception):
    """One or more values were refused. `problems` maps a key (or "_") to a readable message."""

    def __init__(self, problems: dict[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {v}" for k, v in problems.items()))
        self.problems = problems


@dataclass(frozen=True)
class SettingSpec:
    key: str
    kind: str  # str | url | int | float | bool | choice | styles
    group: str
    label: str
    help: str
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] = ()
    note: str | None = None  # a warning the UI shows next to the field


def _spec(key: str, kind: str, group: str, label: str, help: str, **kw: Any) -> SettingSpec:
    return SettingSpec(key, kind, group, label, help, **kw)


SPECS: tuple[SettingSpec, ...] = (
    _spec("ollama_url", "url", "llm", "Ollama URL", "Address of the Ollama server."),
    _spec(
        "ollama_model",
        "str",
        "llm",
        "Ollama model",
        "Model used to find highlights and hook alternatives.",
        note="The first run after a change loads the model, which takes 2 to 7 minutes.",
    ),
    _spec(
        "whisper_model",
        "str",
        "transcription",
        "Whisper model",
        "Speech model used on the GPU.",
        note="A model that is not cached is downloaded on the next transcription.",
    ),
    _spec(
        "whisper_cpu_model",
        "str",
        "transcription",
        "Whisper CPU model",
        "Smaller model used when no GPU is available.",
        note="A model that is not cached is downloaded on the next transcription.",
    ),
    _spec(
        "whisper_style_hint",
        "str",
        "transcription",
        "Whisper punctuation hint",
        "A short, punctuated, topic-neutral sentence given to Whisper so the transcript keeps "
        "full stops and capitals. Clips snap to sentence ends, so keep it. Empty disables it.",
        note="Applies to the next transcription; re-transcribe a video to use it.",
    ),
    _spec(
        "whisper_device",
        "choice",
        "transcription",
        "Whisper device",
        "auto picks the GPU when one is visible.",
        choices=WHISPER_DEVICES,
    ),
    _spec(
        "default_language",
        "choice",
        "transcription",
        "Default language",
        "Used for a new source when no language folder or choice is given.",
        choices=tuple(lang.value for lang in SourceLanguage),
    ),
    _spec(
        "clip_min_s",
        "float",
        "highlights",
        "Shortest clip (s)",
        "Candidates shorter than this are lengthened or dropped.",
        minimum=1,
        maximum=600,
    ),
    _spec(
        "clip_max_s",
        "float",
        "highlights",
        "Longest clip (s)",
        "Candidates longer than this are trimmed.",
        minimum=1,
        maximum=600,
    ),
    _spec(
        "clip_overrun_s",
        "float",
        "highlights",
        "Allowed overrun to finish a sentence (s)",
        "A clip may run this much past the longest length so the speaker can finish the "
        "sentence. Clips never end mid-sentence when a sentence end is within reach.",
        minimum=0,
        maximum=60,
    ),
    _spec(
        "highlight_top_n",
        "int",
        "highlights",
        "Candidates per video",
        "How many candidates are kept after ranking.",
        minimum=1,
        maximum=50,
    ),
    _spec(
        "highlight_weight_llm",
        "float",
        "scoring",
        "Weight: LLM score",
        "Relative weight; the three weights are normalised.",
        minimum=0,
        maximum=100,
    ),
    _spec(
        "highlight_weight_loudness",
        "float",
        "scoring",
        "Weight: loudness",
        "Relative weight; the three weights are normalised.",
        minimum=0,
        maximum=100,
    ),
    _spec(
        "highlight_weight_speech_rate",
        "float",
        "scoring",
        "Weight: speech rate",
        "Relative weight; the three weights are normalised.",
        minimum=0,
        maximum=100,
    ),
    _spec(
        "highlight_agreement_bonus",
        "float",
        "scoring",
        "Agreement bonus",
        "Points added when two sources (Gemma and Claude) pick the same moment.",
        minimum=0,
        maximum=100,
    ),
    _spec(
        "highlight_dedup_threshold",
        "float",
        "scoring",
        "Overlap threshold",
        "Overlap above this share of the shorter clip drops the lower-scored one.",
        minimum=0.05,
        maximum=1,
    ),
    _spec(
        "caption_styles_enabled",
        "styles",
        "rendering",
        "Caption styles in rotation",
        "Styles that new clips cycle through.",
        choices=PRESET_ORDER,
    ),
    _spec(
        "render_default_layout",
        "choice",
        "rendering",
        "Default layout",
        "Layout of new clips.",
        choices=LAYOUTS,
    ),
    _spec(
        "hook_seconds",
        "float",
        "rendering",
        "Hook duration (s)",
        "How long the hook text stays on screen.",
        minimum=0,
        maximum=10,
    ),
    _spec(
        "follow_active_speaker",
        "bool",
        "rendering",
        "Follow the active speaker",
        "Auto crop frames the person who is talking in each shot. Off: the largest face at "
        "the start of each shot. Camera cuts always make the crop jump.",
    ),
    _spec(
        "scene_cut_threshold",
        "float",
        "rendering",
        "Camera-cut sensitivity",
        "Scene-change score (0 to 1) above which a frame counts as a camera cut. Lower finds "
        "more cuts; 0.3 suits most edited video.",
        minimum=0.05,
        maximum=0.95,
    ),
    _spec(
        "face_sample_fps",
        "float",
        "rendering",
        "Face samples per second",
        "How often faces and mouth movement are checked for auto crop. Higher follows speakers "
        "more closely and renders more slowly.",
        minimum=2,
        maximum=12,
        note="Applies to the next render.",
    ),
    _spec(
        "auto_render",
        "bool",
        "rendering",
        "Render automatically",
        "Render every kept candidate when detection finishes.",
    ),
)
SPEC_BY_KEY: dict[str, SettingSpec] = {s.key: s for s in SPECS}
WEIGHT_KEYS = (
    "highlight_weight_llm",
    "highlight_weight_loudness",
    "highlight_weight_speech_rate",
)


OPTIONAL_TEXT_KEYS = frozenset({"whisper_style_hint"})  # empty text turns the feature off


def _coerce(spec: SettingSpec, raw: Any) -> Any:
    kind = spec.kind
    if spec.key in OPTIONAL_TEXT_KEYS:
        if not isinstance(raw, str):
            raise ValueError("must be text")
        if len(raw.strip()) > 400:
            raise ValueError("must be at most 400 characters")
        return raw.strip()
    if kind in ("str", "url"):
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError("must not be empty")
        value = raw.strip()
        if kind == "url":
            parts = urlsplit(value)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise ValueError("must be an http:// or https:// address")
            if parts.username or parts.password or " " in value:
                raise ValueError("must not contain credentials or spaces")
            value = value.rstrip("/")
        elif len(value) > 200 or any(c.isspace() for c in value):
            raise ValueError("must be a name without spaces, at most 200 characters")
        return value
    if kind == "bool":
        if not isinstance(raw, bool):
            raise ValueError("must be true or false")
        return raw
    if kind in ("int", "float"):
        if isinstance(raw, bool) or not isinstance(raw, int | float):
            raise ValueError("must be a number")
        if kind == "int":
            if isinstance(raw, float) and not raw.is_integer():
                raise ValueError("must be a whole number")
            number: float = int(raw)
        else:
            number = float(raw)
        if number != number or number in (float("inf"), float("-inf")):
            raise ValueError("must be a finite number")
        if spec.minimum is not None and number < spec.minimum:
            raise ValueError(f"must be at least {spec.minimum:g}")
        if spec.maximum is not None and number > spec.maximum:
            raise ValueError(f"must be at most {spec.maximum:g}")
        return int(number) if kind == "int" else number
    if kind == "choice":
        if raw not in spec.choices:
            raise ValueError(f"must be one of: {', '.join(spec.choices)}")
        return raw
    if kind == "styles":
        if not isinstance(raw, list) or not raw or not all(isinstance(x, str) for x in raw):
            raise ValueError("must be a non-empty list of style ids")
        unknown = [x for x in raw if x not in spec.choices]
        if unknown:
            raise ValueError(
                f"unknown style(s): {', '.join(unknown)}. Choose from: {', '.join(spec.choices)}"
            )
        ordered = [s for s in spec.choices if s in raw]  # fixed order, no duplicates
        return ordered
    raise ValueError(f"unsupported setting kind {kind}")  # pragma: no cover


def validate_values(changes: Mapping[str, Any], effective: Mapping[str, Any]) -> dict[str, Any]:
    """Validate `changes` and the cross-field rules against the values that would be effective.

    Returns the coerced changes. Raises SettingsValidationError with every problem found."""
    problems: dict[str, str] = {}
    clean: dict[str, Any] = {}
    for key, raw in changes.items():
        spec = SPEC_BY_KEY.get(key)
        if spec is None:
            problems[key] = "unknown setting"
            continue
        try:
            clean[key] = _coerce(spec, raw)
        except ValueError as exc:
            problems[key] = str(exc)
    merged = {**effective, **clean}
    length_keys = {"clip_min_s", "clip_max_s"}
    if (
        length_keys & set(clean)
        and not (length_keys & set(problems))
        and merged["clip_min_s"] >= merged["clip_max_s"]
    ):
        problems["clip_min_s"] = (
            f"must be shorter than the longest clip ({merged['clip_max_s']:g} s)"
        )
    if set(WEIGHT_KEYS) & set(clean) and not any(merged[k] > 0 for k in WEIGHT_KEYS):
        problems[next(k for k in WEIGHT_KEYS if k in clean)] = (
            "the three score weights cannot all be zero; give at least one a value above 0"
        )
    if problems:
        raise SettingsValidationError(problems)
    return clean


def coerce_value(key: str, raw: Any) -> Any:
    """Validate one stored value on its own. Raises ValueError (also for an unknown key)."""
    spec = SPEC_BY_KEY.get(key)
    if spec is None:
        raise ValueError("unknown setting")
    return _coerce(spec, raw)
