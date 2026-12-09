import shutil
import tempfile
from pathlib import Path

# Giữ nguyên tên smoke ở mức module: test thay hàm này bằng bản giả.
# Cho sẵn thêm: harness.registry_ops.snapshot(registry_dir, version) kiểm schema
# state, checksum memory và manifest <version>.sha256.json; harness.contracts có
# file_hash, tree_hash, write_json, atomic_text; tools.lock có verify.
from harness.contracts import atomic_text, file_hash, read_json, tree_hash, write_json
from harness.registry_ops import ReleaseBlocked, smoke, smoke_label, snapshot
from tools import lock as candidate_lock

SMOKE_REQUIRED = 3


def _require_smoke(result) -> str:
    """Smoke phải đạt đủ 3/3; trả nhãn "3/3" để ghi biên bản."""
    if not isinstance(result, dict) or result.get("total") != SMOKE_REQUIRED or result.get("passed") != SMOKE_REQUIRED:
        raise ReleaseBlocked(f"Smoke chưa đạt: {smoke_label(result)}")
    return smoke_label(result)


def _active(registry: Path) -> str | None:
    path = registry / "ACTIVE"
    return path.read_text(encoding="utf-8").strip() if path.is_file() else None


def release(version: str, gate_report: Path, lock: Path, approve: bool) -> dict:
    """Nhận phiên bản v1, đường dẫn biên bản gate, lock và phê duyệt tường minh.

    lock là <workspace>/results/lock.json, vì vậy workspace = lock.parent.parent
    và registry = workspace/"versions". Trình tự:

    1. Chặn khi approve khác True hoặc version khác "v1".
    2. tools.lock.verify(workspace, lock) xác minh ứng viên và PREREG còn khớp.
    3. Biên bản gate phải ACCEPT, exit_code 0, lock_hash bằng file_hash(lock),
       cand_hash và prereg_hash khớp lock.
    4. Chép candidates/<tên trong lock> sang thư mục tạm, ghi lại
       state.json.memory_sha256 = file_hash(memory.jsonl).
    5. smoke(thư mục tạm, workspace) trả {"passed": 3, "total": 3} mới đi tiếp.
    6. Tạo versions/v1 (đã có mà tree_hash khác thì chặn), ghi
       versions/v1.sha256.json = {"snapshot_hash": ...}, rồi atomic_text ACTIVE.

    Trả {"active": "v1", "smoke": "3/3", "snapshot_hash": ...}; smoke là chuỗi
    do smoke_label tạo. Mọi điều kiện không đạt ném ReleaseBlocked và giữ
    ACTIVE. Ví dụ smoke 2/3 chặn phát hành v1.

    Xem docs/GUIDE.md § CP5, docs/CONTRACTS.md § Registry.
    """
    # 1. Người duyệt phải đồng ý tường minh (đúng True, không chỉ "truthy").
    if approve is not True:
        raise ReleaseBlocked("Release cần phê duyệt tường minh của người chạy")
    if version != "v1":
        raise ReleaseBlocked("Chỉ phát hành ứng viên v1")
    lock, gate_report = Path(lock), Path(gate_report)
    workspace = lock.parent.parent
    registry = workspace / "versions"

    # 2. Ứng viên và PREREG phải còn đúng như lúc khóa.
    try:
        locked = candidate_lock.verify(workspace, lock)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ReleaseBlocked(f"Lock không còn khớp workspace: {exc}") from exc

    # 3. Biên bản gate phải ACCEPT và gắn với đúng lock này.
    try:
        report = read_json(gate_report)
    except (OSError, ValueError) as exc:
        raise ReleaseBlocked("Không đọc được biên bản gate") from exc
    if report.get("decision") != "ACCEPT" or report.get("exit_code") != 0:
        raise ReleaseBlocked("Gate không ACCEPT, không được release")
    if report.get("lock_hash") != file_hash(lock) or report.get("cand_hash") != locked.get("cand_hash") \
            or report.get("prereg_hash") != locked.get("prereg_hash"):
        raise ReleaseBlocked("Biên bản gate không khớp lock, ứng viên hoặc PREREG")

    try:
        candidate = candidate_lock.candidate_path(workspace, locked["candidate"])
    except (ValueError, KeyError) as exc:
        raise ReleaseBlocked("Đường dẫn ứng viên không hợp lệ") from exc

    staging_root = Path(tempfile.mkdtemp(prefix="release-"))
    try:
        # 4. Bản nháp: cập nhật checksum memory trong state trước khi tính hash.
        staged = staging_root / version
        shutil.copytree(candidate, staged, ignore=shutil.ignore_patterns("__pycache__"))
        state = read_json(staged / "state.json")
        state["memory_sha256"] = file_hash(staged / "memory.jsonl")
        write_json(staged / "state.json", state)

        # 5. Smoke trên bản nháp, trước khi chạm vào registry.
        label = _require_smoke(smoke(staged, workspace))

        # 6. Đưa snapshot vào registry; nếu v1 đã có thì phải giống hệt.
        target = registry / version
        snapshot_hash = tree_hash(staged)
        if target.exists():
            if target.is_symlink() or tree_hash(target) != snapshot_hash:
                raise ReleaseBlocked("versions/v1 đã tồn tại với nội dung khác")
        else:
            shutil.copytree(staged, target)
        write_json(registry / f"{version}.sha256.json", {"snapshot_hash": snapshot_hash})
        snapshot(registry, version)  # kiểm lại schema, checksum và manifest trước khi đổi con trỏ
    except OSError as exc:
        raise ReleaseBlocked(f"Lỗi đọc/ghi khi release: {exc}") from exc
    finally:
        shutil.rmtree(staging_root, ignore_errors=True)

    # Bước cuối, một thao tác nguyên tử: lỗi trước đây thì ACTIVE vẫn giữ giá trị cũ.
    atomic_text(registry / "ACTIVE", version + "\n")
    return {"active": version, "smoke": label, "snapshot_hash": snapshot_hash}


def rollback(to: str, registry_dir: Path) -> dict:
    """Nhận phiên bản đích và thư mục registry, trả biên bản khôi phục.

    snapshot(registry_dir, to) kiểm snapshot và state trước, sau đó
    smoke(đường dẫn snapshot) phải đạt, cuối cùng mới đổi ACTIVE nguyên tử bằng
    atomic_text. registry_dir có thể là bản nháp ngoài versions/, smoke mặc
    định lấy tác vụ từ workspace của lab. Trả active, smoke (chuỗi "3/3"),
    state_restored, state_sha256 (file_hash của state.json), memory_sha256
    (giá trị trong state). Nếu ACTIVE đã đúng đích, không ghi lại con trỏ và
    trả cùng biên bản. Snapshot thiếu, lỗi schema hoặc smoke trượt gây
    ReleaseBlocked. Ví dụ v1 về v0 cho active="v0", state_restored=True.

    Xem docs/GUIDE.md § CP5, docs/CONTRACTS.md § Registry.
    """
    registry = Path(registry_dir)
    # 1. Snapshot đích phải toàn vẹn và tương thích (schema, checksum memory, manifest).
    path, state = snapshot(registry, to)
    # 2. Bản đích phải chạy được.
    label = _require_smoke(smoke(path))
    # 3. Chỉ đổi con trỏ khi cần, bằng thao tác nguyên tử.
    if _active(registry) != to:
        atomic_text(registry / "ACTIVE", to + "\n")
    # 4. Xác nhận state đang dùng đúng là state của snapshot đích.
    restored = _active(registry) == to and state["memory_sha256"] == file_hash(path / "memory.jsonl")
    return {"active": to, "smoke": label, "state_restored": restored,
            "state_sha256": file_hash(path / "state.json"), "memory_sha256": state["memory_sha256"]}
