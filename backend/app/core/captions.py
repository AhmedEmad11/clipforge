"""Pure caption and hook generation (FR-RND-04/05/06): words in, an ASS subtitle file out.

Canvas is 1080x1920 (PlayRes). Times are clip-relative float seconds.

Caption text edits (FR-RND-04) arrive as `CaptionOverrides`:
- `words`: {global word index -> replacement text}. An empty string removes the word. This is
  what a per-word edit in the review UI sends.
- `full_text`: the whole caption text replaced. Tokens are spread over the original speech
  timing (1:1 when the token count matches). This is what editing the transcript box sends.
When both are given, `full_text` wins. Neither changes timings of untouched words.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

PLAY_RES_X = 1080
PLAY_RES_Y = 1920

_SENTENCE_END = re.compile(r"[.!?…]['\")\]]*$")
_CLAUSE_END = re.compile(r"[,;:–—]['\")\]]*$")


@dataclass(frozen=True)
class CaptionWord:
    idx: int  # global word index in the source transcript
    start_s: float
    end_s: float
    text: str


@dataclass(frozen=True)
class CaptionPreset:
    id: str
    label: str
    font: str  # font family as libass sees it (name table of the bundled file)
    font_file: str  # file under assets/fonts
    bold: bool
    size: int
    primary: str  # &HAABBGGRR
    highlight: str
    outline_colour: str
    outline: float
    shadow: float
    margin_v: int  # distance of the caption block from the bottom edge
    uppercase: bool
    max_words: int
    max_chars: int
    hook_size: int
    hook_colour: str
    hook_outline_colour: str
    hook_outline: float
    hook_margin_v: int  # distance of the hook from the top edge


PRESETS: dict[str, CaptionPreset] = {
    p.id: p
    for p in (
        CaptionPreset(
            id="bold_yellow",
            label="Bold yellow",
            font="Anton",
            font_file="Anton-Regular.ttf",
            bold=False,
            size=104,
            primary="&H00FFFFFF",
            highlight="&H0000D7FF",  # yellow (BGR order)
            outline_colour="&H00000000",
            outline=7,
            shadow=2,
            margin_v=560,
            uppercase=True,
            max_words=3,
            max_chars=20,
            hook_size=100,
            hook_colour="&H0000D7FF",
            hook_outline_colour="&H00000000",
            hook_outline=7,
            hook_margin_v=230,
        ),
        CaptionPreset(
            id="clean_white",
            label="Clean white",
            font="Poppins",
            font_file="Poppins-Bold.ttf",
            bold=True,
            size=90,  # 76 read too small on a phone in real renders (2026-11-08)
            primary="&H00FFFFFF",
            highlight="&H0094E000",  # mint green
            outline_colour="&H00202020",
            outline=5,
            shadow=3,
            margin_v=480,
            uppercase=False,
            max_words=4,
            max_chars=26,
            hook_size=84,
            hook_colour="&H00FFFFFF",
            hook_outline_colour="&H00202020",
            hook_outline=6,
            hook_margin_v=240,
        ),
        CaptionPreset(
            id="impact_pink",
            label="Impact pink",
            font="Archivo Black",
            font_file="ArchivoBlack-Regular.ttf",
            bold=False,
            size=90,
            primary="&H00FFFFFF",
            highlight="&H00A06BFF",  # pink
            outline_colour="&H00000000",
            outline=8,
            shadow=0,
            margin_v=660,
            uppercase=True,
            max_words=3,
            max_chars=18,
            hook_size=80,
            hook_colour="&H00A06BFF",
            hook_outline_colour="&H00000000",
            hook_outline=8,
            hook_margin_v=250,
        ),
    )
}
PRESET_ORDER: tuple[str, ...] = tuple(PRESETS)
DEFAULT_PRESET = PRESET_ORDER[0]


@dataclass(frozen=True)
class CaptionOverrides:
    full_text: str | None = None
    words: Mapping[int, str] = field(default_factory=dict)

    @classmethod
    def from_json(cls, data: Mapping[str, object] | None) -> "CaptionOverrides | None":
        if not data:
            return None
        full = data.get("full_text")
        raw_words = data.get("words")
        words: dict[int, str] = {}
        if isinstance(raw_words, Mapping):
            for key, value in raw_words.items():
                if isinstance(value, str):
                    words[int(key)] = value
        text = full if isinstance(full, str) and full.strip() else None
        if text is None and not words:
            return None
        return cls(full_text=text, words=words)


def apply_overrides(
    words: Sequence[CaptionWord], overrides: CaptionOverrides | None
) -> list[CaptionWord]:
    """Return the words with the owner's text edits applied."""
    if overrides is None or not words:
        return list(words)
    if overrides.full_text:
        return _spread_tokens(words, overrides.full_text.split())
    result: list[CaptionWord] = []
    for w in words:
        if w.idx in overrides.words:
            text = overrides.words[w.idx].strip()
            if text:
                result.append(CaptionWord(w.idx, w.start_s, w.end_s, text))
        else:
            result.append(w)
    return result


def _spread_tokens(words: Sequence[CaptionWord], tokens: list[str]) -> list[CaptionWord]:
    if not tokens:
        return []
    if len(tokens) == len(words):
        return [
            CaptionWord(w.idx, w.start_s, w.end_s, tok)
            for w, tok in zip(words, tokens, strict=True)
        ]
    # Different token count: share the whole speech span in proportion to token length.
    start, end = words[0].start_s, words[-1].end_s
    weights = [len(t) + 1 for t in tokens]
    total = float(sum(weights))
    result: list[CaptionWord] = []
    cursor = start
    for i, (tok, weight) in enumerate(zip(tokens, weights, strict=True)):
        nxt = end if i == len(tokens) - 1 else cursor + (end - start) * weight / total
        result.append(CaptionWord(words[min(i, len(words) - 1)].idx, cursor, nxt, tok))
        cursor = nxt
    return result


def words_for_clip(words: Sequence[CaptionWord], start_s: float, end_s: float) -> list[CaptionWord]:
    """Source words inside [start_s, end_s], shifted so the clip starts at 0 and clamped to the
    clip length. A word is in the clip when its midpoint is."""
    duration = end_s - start_s
    out: list[CaptionWord] = []
    for w in words:
        mid = (w.start_s + w.end_s) / 2
        if mid < start_s or mid > end_s:
            continue
        s = min(max(0.0, w.start_s - start_s), duration)
        e = min(max(s, w.end_s - start_s), duration)
        out.append(CaptionWord(w.idx, s, e, w.text.strip()))
    return [w for w in out if w.text]


def group_phrases(
    words: Sequence[CaptionWord], preset: CaptionPreset, *, max_gap_s: float = 0.7
) -> list[list[CaptionWord]]:
    """Split into short phrases that fit on screen: at most `max_words` / `max_chars`, a break
    after sentence ends, after clause ends once two words are shown, and at long pauses."""
    phrases: list[list[CaptionWord]] = []
    current: list[CaptionWord] = []
    chars = 0
    for i, w in enumerate(words):
        text = _display(w.text, preset)
        if current and (
            len(current) >= preset.max_words
            or chars + 1 + len(text) > preset.max_chars
            or w.start_s - current[-1].end_s > max_gap_s
        ):
            phrases.append(current)
            current, chars = [], 0
        current.append(w)
        chars += len(text) + (1 if len(current) > 1 else 0)
        last = i == len(words) - 1
        if not last and (
            _SENTENCE_END.search(w.text) or (len(current) >= 2 and _CLAUSE_END.search(w.text))
        ):
            phrases.append(current)
            current, chars = [], 0
    if current:
        phrases.append(current)
    return phrases


def _display(text: str, preset: CaptionPreset) -> str:
    cleaned = text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")
    return cleaned.upper() if preset.uppercase else cleaned


def _ts(seconds: float) -> str:
    cs = round(max(0.0, seconds) * 100)
    h, rest = divmod(cs, 360000)
    m, rest = divmod(rest, 6000)
    s, c = divmod(rest, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def _header(preset: CaptionPreset) -> list[str]:
    bold = -1 if preset.bold else 0
    return [
        "[Script Info]",
        "; Generated by ClipForge",
        "ScriptType: v4.00+",
        f"PlayResX: {PLAY_RES_X}",
        f"PlayResY: {PLAY_RES_Y}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: None",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Caption,{preset.font},{preset.size},{preset.primary},{preset.primary},"
        f"{preset.outline_colour},&H64000000,{bold},0,0,0,100,100,0,0,1,{preset.outline:g},"
        f"{preset.shadow:g},2,70,70,{preset.margin_v},1",
        f"Style: Hook,{preset.font},{preset.hook_size},{preset.hook_colour},{preset.hook_colour},"
        f"{preset.hook_outline_colour},&H64000000,{bold},0,0,0,100,100,0,0,1,"
        f"{preset.hook_outline:g},2,8,80,80,{preset.hook_margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]


def _hook_size_tag(text: str, preset: CaptionPreset) -> str:
    """Shrink long hooks so they stay within about three lines."""
    n = len(text)
    if n <= 45:
        return ""
    scale = 0.9 if n <= 80 else 0.75
    return f"{{\\fs{round(preset.hook_size * scale)}}}"


def build_ass(
    words: Sequence[CaptionWord],
    preset: CaptionPreset,
    *,
    duration_s: float,
    hook_text: str | None = None,
    hook_seconds: float = 3.0,
) -> str:
    """The complete ASS document: a hook line (if any) and word-by-word highlighted captions.

    Each phrase is shown as one line of text; for every word a separate event repeats the phrase
    with that word coloured, lasting until the next word starts. The line never moves because
    only the colour changes.
    """
    lines = _header(preset)
    hook = (hook_text or "").strip()
    if hook and hook_seconds > 0 and duration_s > 0:
        end = min(hook_seconds, duration_s)
        text = _display(hook, preset)
        lines.append(
            f"Dialogue: 1,{_ts(0)},{_ts(end)},Hook,,0,0,0,,"
            f"{{\\fad(150,200)}}{_hook_size_tag(text, preset)}{text}"
        )
    speakable = [w for w in words if _display(w.text, preset).strip()]
    phrases = group_phrases(speakable, preset)
    for pi, phrase in enumerate(phrases):
        next_start = phrases[pi + 1][0].start_s if pi + 1 < len(phrases) else duration_s
        shown = [_display(w.text, preset) for w in phrase]
        for k, word in enumerate(phrase):
            start = word.start_s
            if k + 1 < len(phrase):
                end = phrase[k + 1].start_s
            else:
                end = min(word.end_s + 0.3, next_start, duration_s)
                end = max(end, word.end_s)
            end = min(end, duration_s)
            if end - start < 0.04:
                continue
            parts = [
                f"{{\\1c{preset.highlight}}}{t}{{\\r}}" if j == k else t
                for j, t in enumerate(shown)
            ]
            lines.append(f"Dialogue: 0,{_ts(start)},{_ts(end)},Caption,,0,0,0,,{' '.join(parts)}")
    return "\n".join(lines) + "\n"
