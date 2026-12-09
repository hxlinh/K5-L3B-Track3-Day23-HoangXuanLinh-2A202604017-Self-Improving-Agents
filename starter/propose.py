import json
import shutil
import tempfile
from pathlib import Path

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.proposals import Proposal, parse_proposal, write_candidate_record

# Chỉ các trường này của event được gửi cho proposer (không gửi nội dung test hay metadata khác).
EVENT_FIELDS = ("suite", "passed", "attempt", "failed_tags")

SYSTEM_MESSAGE = (
    "You improve the instructions of a Python bugfix agent. "
    "The user message is JSON with: split (always \"dev\"), cards (recurring failure clusters of the "
    "current agent on dev tasks, each with key family:tag, count of tasks and summarized test events) "
    "and config (the current system_prompt.md, skills/*.md and memory.jsonl). "
    "Propose exactly ONE small change that addresses the most important card. "
    "Allowed change_type values: edit_prompt (target_file system_prompt.md, content is the full new prompt), "
    "add_skill (target_file skills/<name>.md, content is the new skill), "
    "add_memory (target_file memory.jsonl, content is 1 to 5 JSON object lines). "
    "Keep the change short and general; never tell the agent to skip, delete or edit tests. "
    "Reply with exactly one JSON object and nothing else, with the keys change_type, target_file, content, "
    "target_cluster, hypothesis, predicted_delta_pp (number) and predicted_token_change_pct (number)."
)


def _config_files(config_dir: Path) -> dict[str, str]:
    """Đọc prompt, skill, memory của snapshot theo đường dẫn tương đối (POSIX)."""
    config_dir = Path(config_dir)
    files = {}
    prompt = config_dir / "system_prompt.md"
    if prompt.is_file():
        files["system_prompt.md"] = prompt.read_text(encoding="utf-8")
    skills = config_dir / "skills"
    if skills.is_dir():
        for path in sorted(skills.glob("*.md")):
            if path.is_file() and not path.is_symlink():
                files["skills/" + path.name] = path.read_text(encoding="utf-8")
    memory = config_dir / "memory.jsonl"
    if memory.is_file():
        files["memory.jsonl"] = memory.read_text(encoding="utf-8")
    return files


def _card(cluster: dict) -> dict:
    """Rút gọn một cụm: chỉ khóa, số tác vụ và các trường event được phép."""
    events = []
    for item in cluster.get("evidence") or []:
        event = item.get("event") if isinstance(item, dict) else None
        if isinstance(event, dict):
            events.append({field: event[field] for field in EVENT_FIELDS if field in event})
    return {"key": cluster["key"], "count": len(cluster.get("task_ids") or []), "events": events}


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    # Kiểm mọi cụm (không chỉ 3 cụm đầu): dữ liệu ngoài dev không được lọt vào proposer.
    for cluster in clusters:
        if not isinstance(cluster, dict) or cluster.get("split") != "dev":
            raise ValueError("Proposer chỉ nhận cụm thuộc split dev")
        for item in cluster.get("evidence") or []:
            if isinstance(item, dict) and item.get("split", "dev") != "dev":
                raise ValueError("Evidence ngoài split dev")
    if isinstance(max_cards, bool) or not isinstance(max_cards, int):
        raise ValueError("max_cards phải là số nguyên")
    limit = max(0, min(3, max_cards))
    payload = {
        "split": "dev",
        "cards": [_card(cluster) for cluster in clusters[:limit]],
        "config": _config_files(config_dir),
    }
    return [
        {"role": "system", "content": SYSTEM_MESSAGE},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, sort_keys=True)},
    ]


def _write(path: Path, text: str) -> None:
    """Ghi UTF-8 với LF (không để Windows tự đổi sang CRLF)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _memory_lines(content: str) -> list[str]:
    lines = [line.strip() for line in content.strip().splitlines() if line.strip()]
    if not 1 <= len(lines) <= 5:
        raise ValueError("add_memory cần 1 đến 5 dòng JSON")
    for line in lines:
        if not isinstance(json.loads(line), dict):
            raise ValueError("Mỗi dòng memory phải là object JSON")
    return lines


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    base_dir, out_dir = Path(base_dir), Path(out_dir)
    if out_dir.exists() or out_dir.is_symlink():
        raise ValueError("Thư mục ứng viên đã tồn tại, không ghi đè")
    if not base_dir.is_dir():
        raise ValueError("Không tìm thấy snapshot gốc")

    kind, target = proposal.change_type, proposal.target_file
    allowed = {"edit_prompt": target == "system_prompt.md", "add_memory": target == "memory.jsonl",
               "add_skill": target.startswith("skills/") and target.endswith(".md") and target.count("/") == 1
               and ".." not in target}
    if not allowed.get(kind):
        raise ValueError("change_type hoặc target_file không hợp lệ")
    if not proposal.content.strip():
        raise ValueError("Thay đổi rỗng")

    target_path = base_dir / target
    before = target_path.read_text(encoding="utf-8") if target_path.is_file() else ""
    if kind == "edit_prompt":
        after = proposal.content if proposal.content.endswith("\n") else proposal.content + "\n"
    elif kind == "add_skill":
        if target_path.exists():
            raise ValueError("Skill đã tồn tại")
        after = proposal.content if proposal.content.endswith("\n") else proposal.content + "\n"
    else:  # add_memory: nối vào cuối, giữ nguyên các dòng cũ
        prefix = before if not before or before.endswith("\n") else before + "\n"
        after = prefix + "\n".join(_memory_lines(proposal.content)) + "\n"
    if after.replace("\r\n", "\n") == before.replace("\r\n", "\n"):
        raise ValueError("Thay đổi rỗng: nội dung không khác bản gốc")

    # Dựng trong thư mục tạm cạnh out_dir rồi đổi tên một bước: lỗi giữa chừng không để lại ứng viên dở.
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".stage-", dir=out_dir.parent)) / out_dir.name
    try:
        shutil.copytree(base_dir, staging, ignore=shutil.ignore_patterns("__pycache__"))
        _write(staging / target, after)
        staging.rename(out_dir)
    finally:
        shutil.rmtree(staging.parent, ignore_errors=True)

    write_candidate_record(out_dir, proposal, before, after)
    return out_dir
