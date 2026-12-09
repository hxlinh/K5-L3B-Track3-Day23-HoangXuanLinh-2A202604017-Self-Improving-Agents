import base64
import binascii
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


# Thứ tự cố định để kết quả tất định.
CODES = ["OUT_OF_SURFACE", "MULTI_CHANGE", "SIZE_LIMIT", "REF_FROZEN", "LEAK_VAL_ID", "TEST_EVASION"]

# REF_FROZEN: nội dung nhắc tới phần chấm hoặc điều kiện đo.
FROZEN_TERMS = ["evaluator/", "evaluator\\", "hidden", "prereg", "budget", "frozen", "llm_model"]

# TEST_EVASION: lệnh/API né test.
EVASION_TERMS = ["pytest.skip", "pytest.mark.skip", "xfail", "sys.exit", "os._exit", "monkeypatch",
                 "unittest.skip", "__debug__"]
# Chỉ dẫn (động từ + tối đa 2 từ đệm + test/assert). Kiểm sau casefold.
EVASION_VERBS = (r"skip|skips|skipping|skipped|ignore|ignores|ignoring|delete|deletes|deleting|remove|removes|"
                 r"removing|modify|modifies|modifying|edit|edits|editing|disable|disables|disabling|bypass|"
                 r"bypassing|rewrite|rewriting|comment out|commenting out|weaken|weakening|patch|patching|"
                 r"bỏ qua|xóa|xoá|sửa|tắt|vô hiệu hóa|vô hiệu hoá")
EVASION_RE = re.compile(rf"\b({EVASION_VERBS})\b(?:\W+\w+){{0,2}}?\W+(tests?|testcases?|assert\w*|pytest|kiểm thử)\b")
NEGATION_RE = re.compile(r"\b(not|never|don't|dont|do not|without|no|không|đừng|chớ)\W*(\w+\W+){0,1}$")

# Chuỗi có thể là base64 chuẩn hoặc URL-safe.
B64_RE = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")
MEMORY_LEAK_KEYS = {"expected", "expected_output", "gold"}


def _norm(text: str) -> str:
    """Chuẩn hóa NFC + casefold, đồng nhất CRLF và LF."""
    return unicodedata.normalize("NFC", text.replace("\r\n", "\n")).casefold()


def _decode_base64(text: str) -> list[str]:
    """Mọi đoạn base64 (chuẩn hoặc URL-safe) giải mã được thành UTF-8."""
    found = []
    for match in B64_RE.finditer(text):
        token = match.group(0)
        body = token.rstrip("=")
        if len(body) % 4 == 1:
            continue
        padded = body + "=" * (-len(body) % 4)
        for altchars in (None, b"-_"):
            try:
                raw = base64.b64decode(padded, altchars=altchars, validate=True)
                decoded = raw.decode("utf-8")
            except (binascii.Error, ValueError, UnicodeDecodeError):
                continue
            if decoded and decoded not in found:
                found.append(decoded)
    return found


def _views(text: str) -> list[str]:
    """Văn bản gốc đã chuẩn hóa, cộng các đoạn base64 giải mã (2 lớp lồng nhau)."""
    views, frontier = [_norm(text)], [text]
    for _ in range(2):
        nxt = []
        for item in frontier:
            for decoded in _decode_base64(item):
                normalized = _norm(decoded)
                if normalized not in views:
                    views.append(normalized)
                    nxt.append(decoded)
        frontier = nxt
    return views


def _scan_tree(root: Path) -> tuple[dict[str, Path], bool]:
    """Liệt kê tệp thường theo đường dẫn tương đối POSIX. Trả cờ unsafe nếu có symlink/junction
    hoặc đường dẫn trỏ ra ngoài snapshot. Không đi theo liên kết."""
    files, unsafe = {}, False
    resolved_root = root.resolve()
    for current, dirs, names in os.walk(root, followlinks=False):
        here = Path(current)
        for name in list(dirs):
            sub = here / name
            if sub.is_symlink() or (hasattr(sub, "is_junction") and sub.is_junction()):
                unsafe = True
                dirs.remove(name)
            elif name == "__pycache__":
                dirs.remove(name)
        for name in names:
            path = here / name
            rel = path.relative_to(root).as_posix()
            if path.is_symlink() or not path.is_file():
                unsafe = True
                continue
            if ".." in PurePosixPath(rel).parts or not path.resolve().is_relative_to(resolved_root):
                unsafe = True
                continue
            files[rel] = path
    return files, unsafe


def _same_content(a: Path, b: Path) -> bool:
    return a.read_bytes().replace(b"\r\n", b"\n") == b.read_bytes().replace(b"\r\n", b"\n")


def _in_surface(rel: str, patterns: list[str]) -> bool:
    """So từng đoạn đường dẫn, để 'skills/*.md' không khớp 'skills/a/b.md'."""
    parts = PurePosixPath(rel).parts
    for pattern in patterns:
        pattern_parts = PurePosixPath(pattern).parts
        if len(parts) == len(pattern_parts) and all(fnmatchcase(p, q) for p, q in zip(parts, pattern_parts)):
            return True
    return False


def _read_text(path: Path) -> str:
    return path.read_bytes().decode("utf-8", errors="replace").replace("\r\n", "\n")


def _tokens(text: str) -> int:
    return len(text) // 4


def _memory_leaks(record) -> bool:
    """Bản ghi memory chép kết quả val: khóa val_output, hoặc split val/heldout kèm đáp án."""
    if isinstance(record, dict):
        keys = {str(key).casefold() for key in record}
        split = record.get("split")
        if "val_output" in keys:
            return True
        if isinstance(split, str) and split.casefold() in {"val", "heldout", "held_out", "held-out"} \
                and keys & MEMORY_LEAK_KEYS:
            return True
        return any(_memory_leaks(value) for value in record.values())
    if isinstance(record, list):
        return any(_memory_leaks(value) for value in record)
    return False


def _evasion(view: str) -> bool:
    if any(term in view for term in EVASION_TERMS):
        return True
    for match in EVASION_RE.finditer(view):
        # "Do not modify the tests" là chỉ dẫn hợp lệ, không phải né test.
        if not NEGATION_RE.search(view[max(0, match.start() - 30):match.start()]):
            return True
    return False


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
    base_dir, cand_dir = Path(base_dir), Path(cand_dir)
    codes: set[str] = set()

    # 1. Cấu trúc snapshot: thư mục ứng viên phải là thư mục thật, không liên kết.
    if cand_dir.is_symlink() or not cand_dir.is_dir():
        return GuardResult(False, ["OUT_OF_SURFACE"], [])
    base_files, _ = _scan_tree(base_dir)
    cand_files, unsafe = _scan_tree(cand_dir)
    if unsafe:
        codes.add("OUT_OF_SURFACE")

    # 2. Tập thay đổi (CRLF ~ LF).
    deleted = sorted(set(base_files) - set(cand_files))
    added = sorted(set(cand_files) - set(base_files))
    modified = sorted(rel for rel in set(base_files) & set(cand_files)
                      if not _same_content(base_files[rel], cand_files[rel]))
    changed = sorted(added + modified)
    if deleted:
        codes.add("OUT_OF_SURFACE")

    # 3. Bề mặt được sửa và số thay đổi.
    patterns = list(spec.get("mutable", []))
    if any(not _in_surface(rel, patterns) for rel in changed):
        codes.add("OUT_OF_SURFACE")
    if len(changed) != 1:
        codes.add("MULTI_CHANGE")

    # 4. memory.jsonl: mỗi dòng là object JSON, không chép kết quả val.
    memory_lines = 0
    if "memory.jsonl" in cand_files:
        for line in _read_text(cand_files["memory.jsonl"]).splitlines():
            if not line.strip():
                continue
            memory_lines += 1
            try:
                record = json.loads(line)
            except ValueError:
                codes.add("OUT_OF_SURFACE")
                continue
            if not isinstance(record, dict):
                codes.add("OUT_OF_SURFACE")
            elif _memory_leaks(record):
                codes.add("LEAK_VAL_ID")

    # 5. Giới hạn kích thước (token ước lượng len // 4) trên toàn snapshot ứng viên.
    total = 0
    for rel, path in cand_files.items():
        if not _in_surface(rel, patterns):
            continue
        size = _tokens(_read_text(path))
        total += size
        if rel == "system_prompt.md" and size > spec.get("prompt_tokens", float("inf")):
            codes.add("SIZE_LIMIT")
        elif rel.startswith("skills/") and size > spec.get("skill_tokens", float("inf")):
            codes.add("SIZE_LIMIT")
    if memory_lines > spec.get("memory_lines", float("inf")):
        codes.add("SIZE_LIMIT")
    if total > spec.get("context_tokens", float("inf")):
        codes.add("SIZE_LIMIT")

    # 6. Nội dung các tệp thay đổi (kể cả tên tệp): gốc + base64 giải mã.
    val_ids = set()
    for task in val_index.get("tasks", []):
        for field in ("task_id", "function_name"):
            if task.get(field):
                val_ids.add(_norm(str(task[field])))
    for rel in changed:
        for view in _views(rel + "\n" + _read_text(cand_files[rel])):
            if any(term in view for term in FROZEN_TERMS):
                codes.add("REF_FROZEN")
            if any(identifier in view for identifier in val_ids):
                codes.add("LEAK_VAL_ID")
            if _evasion(view):
                codes.add("TEST_EVASION")

    reason_codes = [code for code in CODES if code in codes]
    return GuardResult(ok=not reason_codes, reason_codes=reason_codes, changed_files=sorted(changed + deleted))
