import copy
import json
from dataclasses import dataclass


class SplitError(ValueError):
    pass


@dataclass
class Cluster:
    key: str
    task_ids: list[str]
    evidence: list[dict]
    hypothesis: str = ""
    split: str = "dev"


def _require_dev(row: dict, where: str) -> None:
    """Chặn mọi dòng không thuộc dev: proposer chỉ được học từ dev."""
    if not isinstance(row, dict):
        raise ValueError(f"{where}: dòng trace phải là object JSON")
    if row.get("split") != "dev":
        raise SplitError(f"{where}: split phải là 'dev', nhận {row.get('split')!r}")


def load_dev_trace(path: str) -> list[dict]:
    """Đọc tệp UTF-8 JSONL tại path, trả danh sách object theo thứ tự tệp.

    Bỏ dòng trắng, tệp rỗng cho danh sách rỗng. Một dòng thiếu split hoặc
    có split khác dev làm hỏng cả lượt đọc và gây SplitError. Tệp thiếu gây
    OSError, JSON lỗi gây ValueError. Ví dụ 2 dòng dev và 1 dòng trắng cho 2 row.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Tác vụ và trace.
    """
    rows = []
    # open() tự ném OSError khi tệp thiếu.
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:  # JSONDecodeError là con của ValueError
                raise ValueError(f"{path}:{number}: JSON lỗi ({exc.msg})") from exc
            # Một dòng sai split làm hỏng cả lượt đọc: không trả kết quả dở dang.
            _require_dev(row, f"{path}:{number}")
            rows.append(row)
    return rows


def _first_tag(row: dict) -> str | None:
    """Tag lỗi đầu tiên của tác vụ: ưu tiên failed_tags của dòng, rồi tới event trượt."""
    for tag in row.get("failed_tags") or []:
        return tag
    for event in row.get("events") or []:
        if event.get("type") == "test_result" and not event.get("passed"):
            for tag in event.get("failed_tags") or []:
                return tag
    return None


def _failed_events(row: dict) -> list[dict]:
    """Các event test_result trượt có thật trong dòng trace (bản sao, không sửa đầu vào)."""
    return [copy.deepcopy(event) for event in row.get("events") or []
            if isinstance(event, dict) and event.get("type") == "test_result" and event.get("passed") is False]


def cluster_failures(rows: list[dict], min_size: int = 3) -> list[Cluster]:
    """Nhận trace dev và kích thước cụm tối thiểu, trả các Cluster tất định.

    Cụm dùng khóa family:tag đầu tiên, chỉ gồm tác vụ trượt, tính task_id
    duy nhất. Evidence lưu tối thiểu 2 event test_result thật dưới dạng
    {task_id, split, event}. hypothesis ban đầu rỗng. Loại cụm nhỏ hoặc
    thiếu evidence. Từ chối split khác dev bằng SplitError và min_size < 1
    bằng ValueError. Ví dụ 3 tác vụ cùng họ và tag đủ evidence tạo 1 cụm
    với min_size=3, còn 2 tác vụ tạo 0 cụm.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Hàm học viên.
    """
    if isinstance(min_size, bool) or not isinstance(min_size, int) or min_size < 1:
        raise ValueError("min_size phải là số nguyên >= 1")

    # Bước 1: kiểm split trước khi gom, để không lỡ trộn dữ liệu val vào.
    for index, row in enumerate(rows):
        _require_dev(row, f"row {index}")

    # Bước 2: gom các tác vụ trượt theo khóa family:tag.
    groups: dict[str, dict] = {}
    for row in rows:
        if row.get("passed") is not False:
            continue
        tag = _first_tag(row)
        if tag is None or not row.get("family") or not row.get("task_id"):
            continue
        group = groups.setdefault(f"{row['family']}:{tag}", {"task_ids": [], "evidence": []})
        if row["task_id"] in group["task_ids"]:
            continue  # đếm task_id duy nhất, dòng trùng không thêm evidence
        group["task_ids"].append(row["task_id"])
        for event in _failed_events(row):
            group["evidence"].append({"task_id": row["task_id"], "split": "dev", "event": event})

    # Bước 3: lọc cụm nhỏ hoặc thiếu evidence, sắp tất định.
    clusters = [
        Cluster(key=key, task_ids=sorted(group["task_ids"]),
                evidence=sorted(group["evidence"], key=lambda item: (item["task_id"], item["event"].get("suite", ""),
                                                                     item["event"].get("attempt", 0))))
        for key, group in groups.items()
        if len(group["task_ids"]) >= min_size and len(group["evidence"]) >= 2
    ]
    # Cụm lớn đứng trước (proposer chỉ nhận tối đa 3 card đầu), hòa thì theo khóa.
    clusters.sort(key=lambda cluster: (-len(cluster.task_ids), cluster.key))
    return clusters
