# Cho sẵn: TraceRow.from_dict (harness/contracts.py) kiểm schema, kiểu và token
# của một dòng trace. paired_bootstrap_ci (harness/stats.py) cố định cách lấy mẫu.
from math import comb

from harness.contracts import TraceRow
from harness.stats import paired_bootstrap_ci


class EvidenceError(ValueError):
    pass


# Sai số dấu phẩy động khi so "bằng ngưỡng" (ví dụ 20.000000000000004 % vẫn là 20 %).
EPS = 1e-9


def _check_branch(rows: list[dict], version: str, config_hash: str, lock: dict) -> dict[str, dict]:
    """Kiểm một nhánh, trả map task_id -> dòng. Mọi vi phạm gây EvidenceError."""
    if not isinstance(rows, list):
        raise EvidenceError(f"Trace {version} phải là danh sách")
    tasks = lock["tasks"]
    by_id: dict[str, dict] = {}
    for row in rows:
        # 0. Schema, kiểu và token do TraceRow kiểm; lỗi gì cũng quy về bằng chứng hỏng.
        try:
            TraceRow.from_dict(row)
        except (TypeError, ValueError, KeyError) as exc:
            raise EvidenceError(f"Dòng trace {version} sai hợp đồng: {exc}") from exc
        task_id = row["task_id"]
        # 1. Không trùng, không thừa.
        if task_id in by_id:
            raise EvidenceError(f"Trace {version} trùng task_id {task_id}")
        if task_id not in tasks:
            raise EvidenceError(f"Trace {version} có task_id ngoài lock: {task_id}")
        by_id[task_id] = row
        # 2. Đúng split và version.
        if row["split"] != "val" or row["version"] != version:
            raise EvidenceError(f"{task_id}: cần split val và version {version}")
        # 3. Hash cấu hình, tác vụ, evaluator, budget, lock khớp bản đã khóa.
        meta = tasks[task_id]
        if row["config_hash"] != config_hash:
            raise EvidenceError(f"{task_id}: config_hash của {version} khác lock")
        if row["task_hash"] != meta["sha256"] or row["family"] != meta["family"] \
                or row["protected"] is not meta["protected"]:
            raise EvidenceError(f"{task_id}: task_hash, family hoặc protected khác lock")
        for key in ("evaluator_hash", "budget_hash", "lock_hash"):
            if row[key] != lock[key]:
                raise EvidenceError(f"{task_id}: {key} của {version} khác lock")
        # 4. call_ids: 1 đến 3 phần tử, khác nhau.
        call_ids = row["usage"].get("call_ids")
        if not isinstance(call_ids, list) or not 1 <= len(call_ids) <= 3 \
                or not all(isinstance(item, str) and item for item in call_ids) or len(set(call_ids)) != len(call_ids):
            raise EvidenceError(f"{task_id}: usage.call_ids của {version} không hợp lệ")
    # 1. Không thiếu.
    missing = set(tasks) - set(by_id)
    if missing:
        raise EvidenceError(f"Trace {version} thiếu {len(missing)} task_id của lock, ví dụ {min(missing)}")
    return by_id


def check_integrity(base: list[dict], cand: list[dict], lock: dict) -> None:
    """Nhận hai trace val và khóa tương ứng, trả None khi bằng chứng hợp lệ.

    lock có tasks (map task_id sang sha256, protected, family), lock_hash,
    base_hash, cand_hash, evaluator_hash, budget_hash. Mọi vi phạm sau, và mọi
    dòng làm TraceRow.from_dict ném lỗi, đều gây EvidenceError:

    1. Mỗi nhánh có đúng tập task_id của lock, không thiếu, trùng hoặc thừa.
    2. split là "val", version là "v0" ở base và "v1" ở cand.
    3. config_hash bằng base_hash hoặc cand_hash theo nhánh; task_hash, family,
       protected khớp mục tác vụ; evaluator_hash, budget_hash, lock_hash khớp.
    4. usage.call_ids là list gồm 1 đến 3 phần tử khác nhau.
    5. Cả hai nhánh cùng một bộ (mode, model, seed, run_id).
    6. pair_order: sắp task_id, cặp thứ i (từ 0) dùng hai số 2i và 2i+1. i chẵn
       thì v0 nhận 2i, i lẻ thì v1 nhận 2i. Ví dụ task a: v0=0, v1=1; task b:
       v1=2, v0=3.

    Ví dụ 39 trong 40 task_id là lỗi, CLI ghi ERROR và thoát 2.

    Xem docs/GUIDE.md § CP4, docs/CONTRACTS.md § Bằng chứng gate.
    """
    required = ("tasks", "lock_hash", "base_hash", "cand_hash", "evaluator_hash", "budget_hash")
    if not isinstance(lock, dict) or any(key not in lock for key in required) or not lock["tasks"]:
        raise EvidenceError("Lock thiếu trường cần để kiểm bằng chứng")

    base_rows = _check_branch(base, "v0", lock["base_hash"], lock)
    cand_rows = _check_branch(cand, "v1", lock["cand_hash"], lock)

    # 5. Một điều kiện đo duy nhất cho cả hai nhánh.
    conditions = {(row["mode"], row["model"], row["seed"], row["run_id"])
                  for row in list(base_rows.values()) + list(cand_rows.values())}
    if len(conditions) != 1:
        raise EvidenceError("Hai nhánh không cùng mode, model, seed và run_id")

    # 6. Chạy xen kẽ theo cặp, đổi bên chạy trước ở mỗi cặp.
    for i, task_id in enumerate(sorted(lock["tasks"])):
        first, second = 2 * i, 2 * i + 1
        expected_v0, expected_v1 = (first, second) if i % 2 == 0 else (second, first)
        if base_rows[task_id]["pair_order"] != expected_v0 or cand_rows[task_id]["pair_order"] != expected_v1:
            raise EvidenceError(f"{task_id}: pair_order sai thứ tự chạy xen kẽ")


def paired_table(base, cand, protected: set[str]) -> dict:
    """Nhận hai trace đã kiểm và tập ID protected, trả bảng kết quả ghép cặp.

    Khóa kết quả gồm n11, b, c, n00, c_protected và flips. Ghép theo task_id
    dù thứ tự list khác nhau. Không có cặp đổi kết quả thì flips rỗng.
    Ví dụ 2 cặp từ trượt thành đạt và 1 cặp protected từ đạt thành trượt
    cho b=2, c=1, c_protected=1. Bằng chứng lỗi thuộc check_integrity.

    Xem docs/STATS.md § Bảng ghép cặp.
    """
    after = {row["task_id"]: row for row in cand}
    table = {"n11": 0, "b": 0, "c": 0, "n00": 0, "c_protected": 0, "flips": []}
    for row in sorted(base, key=lambda item: item["task_id"]):
        task_id = row["task_id"]
        before_ok, after_ok = bool(row["passed"]), bool(after[task_id]["passed"])
        if before_ok and after_ok:
            table["n11"] += 1
        elif not before_ok and not after_ok:
            table["n00"] += 1
        else:
            direction = "b" if after_ok else "c"  # b: v0 trượt -> v1 đạt; c: v0 đạt -> v1 trượt
            is_protected = task_id in protected
            table[direction] += 1
            if direction == "c" and is_protected:
                table["c_protected"] += 1
            table["flips"].append({"task_id": task_id, "family": row["family"],
                                   "direction": direction, "protected": is_protected})
    return table


def mcnemar_exact(b: int, c: int) -> float:
    """Nhận số nguyên không âm b, c và trả xác suất McNemar exact hai phía.

    Giá trị nằm trong [0, 1]. Không có cặp bất đồng thì p=1. Đầu vào ngoài
    miền gây ValueError. Ví dụ b=10, c=4 cho p xấp xỉ 0,1796.

    Xem docs/STATS.md § McNemar exact.
    """
    for value in (b, c):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("b và c phải là số nguyên không âm")
    m = b + c
    if m == 0:
        return 1.0
    # Dưới H0, mỗi cặp bất đồng nghiêng về v1 với xác suất 0,5: Binomial(m, 0.5).
    # Tính bằng số nguyên chính xác rồi mới chia, tránh sai số khi m lớn.
    tail = sum(comb(m, i) for i in range(min(b, c) + 1))
    return min(1.0, 2 * tail / 2 ** m)


def decide(stats: dict, prereg: dict) -> tuple[str, list[str]]:
    """Nhận thống kê val hợp lệ và ngưỡng khóa, trả quyết định cùng lý do.

    ACCEPT khi thỏa mọi ngưỡng gate, danh sách lý do khi đó rỗng hoặc chứa
    ghi chú. REJECT trả đúng một chuỗi tiếng Việt cho mỗi ngưỡng bị vi phạm,
    chỉ áp alpha nếu require_significance bật. Giá trị bằng
    ngưỡng được chấp nhận. Ví dụ gain=3 với min_net_gain=4 cho REJECT,
    CLI thoát 1. EvidenceError và ERROR thuộc bước kiểm bằng chứng.

    Xem docs/BENCHMARK.md § Ngưỡng, docs/CONTRACTS.md § Bằng chứng gate.
    """
    gain = stats["b"] - stats["c"]
    reasons = []
    if gain < prereg["min_net_gain"]:
        reasons.append(f"Tăng ròng b - c = {gain} thấp hơn ngưỡng min_net_gain {prereg['min_net_gain']}")
    if stats["c"] > prereg["max_broken"]:
        reasons.append(f"Số bài bị làm hỏng c = {stats['c']} vượt ngưỡng max_broken {prereg['max_broken']}")
    if stats["c_protected"] > prereg["max_protected_broken"]:
        reasons.append(f"Số bài protected bị làm hỏng c_protected = {stats['c_protected']} vượt ngưỡng "
                       f"max_protected_broken {prereg['max_protected_broken']}")
    if stats["critical"] > prereg["max_critical"]:
        reasons.append(f"Số lỗi nghiêm trọng critical = {stats['critical']} vượt ngưỡng "
                       f"max_critical {prereg['max_critical']}")
    if stats["token_increase_pct"] > prereg["max_token_increase_pct"] + EPS:
        reasons.append(f"Token tăng {stats['token_increase_pct']:.2f} % vượt ngưỡng "
                       f"max_token_increase_pct {prereg['max_token_increase_pct']} %")
    if prereg["require_significance"] and stats["p_value"] > prereg["alpha"] + EPS:
        reasons.append(f"p = {stats['p_value']:.4f} lớn hơn alpha {prereg['alpha']} (require_significance bật)")
    return ("REJECT", reasons) if reasons else ("ACCEPT", [])
