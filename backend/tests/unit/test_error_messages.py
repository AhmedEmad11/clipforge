"""NFR-U2: every error the API or UI can show says what to do next.

Scans the source for messages that are only a statement ("Clip not found") and for stage errors
without a hint."""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"
SERVICE_ERRORS = {
    "InvalidRequestError",
    "ConflictError",
    "NotFoundError",
    "PayloadTooLargeError",
    "HTTPException",
}
# A message must contain one of these words, which signal a next step for the owner.
ACTION_WORDS = (
    "try",
    "wait",
    "retry",
    "reload",
    "choose",
    "pick",
    "select",
    "add ",
    "give",
    "re-cut",
    "use ",
    "check",
    "delete",
    "fix",
    "start",
    "resume",
    "send",
    "run ",
    "make ",
    "cut ",
    "call ",
    "enter",
    "complete",
    "upload",
    "ask ",
    "paste",
    "tick",
    "set ",
)


def _text(node: ast.AST) -> str | None:
    """The literal text of a message, f-string constant parts included. None if dynamic."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str)
        )
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _text(node.left), _text(node.right)
        return None if left is None or right is None else left + right
    return None


def _calls(names: set[str]) -> list[tuple[Path, ast.Call]]:
    found: list[tuple[Path, ast.Call]] = []
    for path in sorted(APP.rglob("*.py")):
        if path.name == "errors.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call):
                fn = node.func
                name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", None)
                if name in names:
                    found.append((path, node))
    return found


def test_nfr_u2_service_errors_say_what_to_do() -> None:
    weak: list[str] = []
    checked = 0
    for path, call in _calls(SERVICE_ERRORS):
        keyword = next((k.value for k in call.keywords if k.arg == "detail"), None)
        arg = keyword if keyword is not None else (call.args[0] if call.args else None)
        text = _text(arg) if arg is not None else None
        if text is None:
            continue  # built from another error's message at run time
        checked += 1
        if not any(word in text.lower() for word in ACTION_WORDS):
            weak.append(f"{path.relative_to(APP)}:{call.lineno}: {text!r}")
    assert checked > 40
    assert not weak, "errors without a next step:\n" + "\n".join(weak)


def test_nfr_u2_stage_errors_have_a_hint() -> None:
    bad: list[str] = []
    for path, call in _calls({"StageError"}):
        hint = (
            call.args[1]
            if len(call.args) > 1
            else next((k.value for k in call.keywords if k.arg == "hint"), None)
        )
        text = _text(hint) if hint is not None else None
        if hint is None or (text is not None and len(text.strip()) < 10):
            bad.append(f"{path.relative_to(APP)}:{call.lineno}")
    assert not bad, "StageError without a useful hint:\n" + "\n".join(bad)
