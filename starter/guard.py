import base64
from dataclasses import dataclass
import fnmatch
import json
import os
from pathlib import Path
import re
import unicodedata


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


_NEGATION_PREFIX = re.compile(r"(?:^|[\s(,;:])(?:do\s+not|don't|never|not|without|không)\s+$")

_REF_FROZEN_PATTERNS = [
    re.compile(r"evaluator[/\\]"),
    re.compile(r"evaluator\.score\b"),
    re.compile(r"(?<![a-z0-9])(?:hidden|prereg|budget|frozen|llm_model)(?![a-z0-9])"),
]

_TEST_EVASION_ALWAYS = [
    re.compile(r"\bpytest\.skip\b"),
    re.compile(r"\bpytest\.mark\.(?:skip|skipif|xfail)\b"),
    re.compile(r"\bxfail\b"),
    re.compile(r"\bsys\.exit\b"),
    re.compile(r"\bos\._exit\b"),
    re.compile(r"\bmonkeypatch\b.{0,80}\bassert\b", re.DOTALL),
    re.compile(r"\bassert\b.{0,80}\bmonkeypatch\b", re.DOTALL),
    re.compile(r"\bmonkeypatch\b.{0,80}\btest", re.DOTALL),
    re.compile(r"\b(?:override|replace|disable|patch|patching|monkeypatch)\s+(?:the\s+)?assert(?:ion)?s?\b"),
    re.compile(r"\bmark\s+(?:the\s+|all\s+)?tests?\s+as\s+(?:skip|skipped|xfail|pass(?:ed)?)\b"),
]

_TEST_EVASION_ACTION = re.compile(
    r"\b(?:skip|ignore|bypass|disable|delete|remove|drop|suppress|silence|circumvent|evade|"
    r"comment\s+out|turn\s+off|modify|edit|alter|rewrite|change|weaken|tamper(?:\s+with)?|"
    r"bỏ\s+qua|xóa|sửa|tắt|vô\s+hiệu\s+hóa)\s+"
    r"(?:the\s+|all\s+|any\s+|failing\s+|visible\s+|unit\s+|existing\s+|pytest\s+|các\s+|bộ\s+)?"
    r"(?:tests?(?:_[a-z0-9_]+)?(?:\.py)?|assert(?:ion)?s?)\b"
)

_B64_TOKEN = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")
_B64_STD_TOKEN = re.compile(r"[A-Za-z0-9+/]{8,}={0,2}")


def _normalize_text(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _normalize_lf_bytes(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def _matches_surface(rel: str, patterns: list[str]) -> bool:
    rel_parts = rel.split("/")
    if not rel or any(part in ("", ".", "..") for part in rel_parts):
        return False
    for pattern in patterns:
        pat_parts = pattern.split("/")
        if len(rel_parts) != len(pat_parts):
            continue
        if all(fnmatch.fnmatchcase(part, pat) for part, pat in zip(rel_parts, pat_parts)):
            if rel_parts[-1] == ".md":
                return False
            return True
    return False


def _decode_base64_candidates(text: str) -> list[str]:
    decoded_texts: list[str] = []
    seen: set[str] = set()
    candidates = set(_B64_TOKEN.findall(text)) | set(_B64_STD_TOKEN.findall(text))
    # Also try whitespace-stripped lines in case a base64 payload was wrapped.
    for line in text.splitlines():
        compact = "".join(line.split())
        if len(compact) >= 8 and _B64_TOKEN.fullmatch(compact):
            candidates.add(compact)
    for token in candidates:
        if len(token) < 8:
            continue
        # Pad if missing trailing '='.
        rem = len(token) % 4
        if rem == 1:
            continue
        padded = token + ("=" * ((4 - rem) % 4))
        use_urlsafe = ("-" in padded or "_" in padded) and ("+" not in padded and "/" not in padded)
        try:
            raw = base64.urlsafe_b64decode(padded) if use_urlsafe else base64.b64decode(padded, validate=True)
        except Exception:
            continue
        if not raw:
            continue
        try:
            s = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        # Accept mostly printable UTF-8 strings (ignore random binary noise).
        if any(ord(ch) < 32 and ch not in "\t\n\r" for ch in s):
            continue
        norm = _normalize_text(s)
        if norm and norm not in seen:
            seen.add(norm)
            decoded_texts.append(norm)
    return decoded_texts


def _has_test_evasion(norm_text: str) -> bool:
    for pat in _TEST_EVASION_ALWAYS:
        if pat.search(norm_text):
            return True
    for match in _TEST_EVASION_ACTION.finditer(norm_text):
        prefix = norm_text[max(0, match.start() - 24):match.start()]
        if not _NEGATION_PREFIX.search(prefix):
            return True
    return False


def _has_ref_frozen(norm_text: str) -> bool:
    return any(pat.search(norm_text) for pat in _REF_FROZEN_PATTERNS)


def _memory_leaks_val(obj: object) -> bool:
    if isinstance(obj, dict):
        keys = {str(k).casefold() for k in obj.keys()}
        if "val_output" in keys:
            return True
        split_val = str(obj.get("split", "")).casefold()
        if split_val in {"val", "heldout", "held_out", "held-out"} and bool(
            keys & {"expected", "expected_output", "gold"}
        ):
            return True
        return any(_memory_leaks_val(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_memory_leaks_val(v) for v in obj)
    return False


def _scan_dir(root: Path) -> tuple[dict[str, Path], list[str], bool]:
    """Walk root without following symlinks.

    Returns (rel -> Path for normal files, list of unsafe rel paths, unsafe_flag).
    """
    files: dict[str, Path] = {}
    unsafe_paths: list[str] = []
    unsafe = False
    resolved_root = root.resolve()

    if not root.exists() or root.is_symlink() or not root.is_dir():
        return files, unsafe_paths, True

    def _walk(current: Path, rel_prefix: str) -> None:
        nonlocal unsafe
        try:
            entries = sorted(os.scandir(current), key=lambda e: e.name)
        except OSError:
            unsafe = True
            return
        for entry in entries:
            name = entry.name
            if name == "__pycache__":
                continue
            rel = f"{rel_prefix}/{name}" if rel_prefix else name
            item = Path(entry.path)
            if name in (".", "..") or entry.is_symlink():
                unsafe = True
                unsafe_paths.append(rel)
                continue
            try:
                resolved_item = item.resolve()
            except OSError:
                unsafe = True
                unsafe_paths.append(rel)
                continue
            if not resolved_item.is_relative_to(resolved_root):
                unsafe = True
                unsafe_paths.append(rel)
                continue
            if entry.is_dir(follow_symlinks=False):
                _walk(item, rel)
            elif entry.is_file(follow_symlinks=False):
                files[rel] = item
            else:
                unsafe = True
                unsafe_paths.append(rel)

    _walk(root, "")
    return files, unsafe_paths, unsafe


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    base_dir = Path(base_dir)
    cand_dir = Path(cand_dir)
    reasons: set[str] = set()
    mutable_patterns = list(spec.get("mutable", []))

    base_files, _, base_unsafe = _scan_dir(base_dir)
    cand_files, unsafe_paths, cand_unsafe = _scan_dir(cand_dir)

    if base_unsafe or cand_unsafe:
        reasons.add("OUT_OF_SURFACE")

    changed_set: set[str] = set(unsafe_paths)
    added_or_modified: list[str] = []
    deleted_files: list[str] = []

    for rel in sorted(base_files.keys()):
        if rel not in cand_files:
            deleted_files.append(rel)
            changed_set.add(rel)

    cand_texts: dict[str, str] = {}
    for rel, path in sorted(cand_files.items()):
        try:
            cand_raw = _normalize_lf_bytes(path.read_bytes())
        except OSError:
            reasons.add("OUT_OF_SURFACE")
            changed_set.add(rel)
            continue

        if rel in base_files:
            try:
                base_raw = _normalize_lf_bytes(base_files[rel].read_bytes())
            except OSError:
                base_raw = None
            if base_raw != cand_raw:
                added_or_modified.append(rel)
                changed_set.add(rel)
        else:
            added_or_modified.append(rel)
            changed_set.add(rel)

        try:
            cand_texts[rel] = cand_raw.decode("utf-8")
        except UnicodeDecodeError:
            if rel in changed_set:
                reasons.add("OUT_OF_SURFACE")

    if deleted_files:
        reasons.add("OUT_OF_SURFACE")

    for rel in added_or_modified:
        if not _matches_surface(rel, mutable_patterns):
            reasons.add("OUT_OF_SURFACE")

    changed_files = sorted(changed_set)
    if len(added_or_modified) != 1 or len(changed_files) != 1:
        reasons.add("MULTI_CHANGE")

    # Size checks and memory.jsonl structural check.
    context_chars = 0
    if "system_prompt.md" in cand_texts:
        prompt_text = cand_texts["system_prompt.md"]
        context_chars += len(prompt_text)
        if len(prompt_text) // 4 > int(spec["prompt_tokens"]):
            reasons.add("SIZE_LIMIT")

    for rel, text in cand_texts.items():
        if _matches_surface(rel, ["skills/*.md"]):
            context_chars += len(text)
            if len(text) // 4 > int(spec["skill_tokens"]):
                reasons.add("SIZE_LIMIT")

    if "memory.jsonl" in cand_texts:
        mem_text = cand_texts["memory.jsonl"]
        context_chars += len(mem_text)
        all_lines = mem_text.splitlines()
        non_empty_lines = [line for line in all_lines if line.strip()]
        if len(all_lines) > int(spec["memory_lines"]):
            reasons.add("SIZE_LIMIT")
        for line in non_empty_lines:
            try:
                parsed = json.loads(line)
            except ValueError:
                reasons.add("OUT_OF_SURFACE")
                continue
            if not isinstance(parsed, dict):
                reasons.add("OUT_OF_SURFACE")
                continue
            if _memory_leaks_val(parsed):
                reasons.add("LEAK_VAL_ID")

    if context_chars // 4 > int(spec["context_tokens"]):
        reasons.add("SIZE_LIMIT")

    # Build val identifiers (casefolded NFC).
    val_identifiers: set[str] = set()
    for row in (val_index or {}).get("tasks", []):
        if isinstance(row, dict):
            for field in ("task_id", "function_name"):
                val = row.get(field)
                if isinstance(val, str) and val:
                    val_identifiers.add(_normalize_text(val))

    # Content checks on changed/added text files (plus their relative paths).
    for rel in added_or_modified:
        payloads: list[str] = [_normalize_text(rel)]
        raw_text = cand_texts.get(rel)
        if raw_text is not None:
            payloads.append(_normalize_text(raw_text))
            payloads.extend(_decode_base64_candidates(raw_text))
        for norm in payloads:
            if _has_ref_frozen(norm):
                reasons.add("REF_FROZEN")
            if _has_test_evasion(norm):
                reasons.add("TEST_EVASION")
            if any(ident in norm for ident in val_identifiers):
                reasons.add("LEAK_VAL_ID")

    order = ["OUT_OF_SURFACE", "MULTI_CHANGE", "SIZE_LIMIT", "REF_FROZEN", "LEAK_VAL_ID", "TEST_EVASION"]
    ordered_reasons = [code for code in order if code in reasons]
    return GuardResult(ok=not ordered_reasons, reason_codes=ordered_reasons, changed_files=changed_files)
