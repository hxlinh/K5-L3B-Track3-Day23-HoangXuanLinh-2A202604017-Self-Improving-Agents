# S4 · Claude Code làm proposer

So hai cách tạo ứng viên trên cùng input dev và cùng quy trình chấm:

- **Core:** người viết `submission/idea.json` sau khi đọc `issue.md` dev; mock đóng gói thành đề xuất.
- **S4:** `claude -p` nhận đúng messages của `build_reflection_prompt` và tự viết đề xuất.

## Cấu hình Claude Code

| Mục | Giá trị |
|---|---|
| Phiên bản | Claude Code 2.1.326, model trả lời `claude-opus-5-5` (1 lượt, `num_turns: 1`) |
| Lệnh | `claude -p --tools "" --no-session-persistence --output-format json --system-prompt-file system.txt < input.json` |
| Công cụ | `--tools ""` tắt mọi công cụ: Claude không đọc được tệp nào trong repo (evaluator, `llm_mock.py`, `patches.json`, val), `permission_denials: []` |
| System prompt | Đúng `SYSTEM_MESSAGE` của `starter/propose.py` (cùng chỉ dẫn với proposer core) |
| Luật dự án | `CLAUDE.md` trong thư mục chạy riêng (ngoài repo): chỉ dùng input dev, một thay đổi, không né test, trả đúng một JSON 7 khóa |
| Chi phí | 0,0339 USD theo `total_cost_usd` của CLI; gọi ngoài harness nên không ghi vào ledger core |
| Workspace | Bản sao riêng `~/t3d23-s4` (clone từ commit S1), đã xóa ứng viên và bằng chứng val của core; PREREG giữ nguyên |

## Tóm tắt input

Message cuối của `build_reflection_prompt` (1.909 ký tự, `split: "dev"`):

- 3 card: `chunk:edge_empty` (3 tác vụ), `dedupe:edge_order` (3), `moving_average:edge_window` (3). Mỗi card chỉ có các event rút gọn `suite`, `passed`, `attempt`, `failed_tags`.
- `config` của v0: `system_prompt.md`, `skills/README.md`, `memory.jsonl` (rỗng).
- Không có nội dung `issue.md`, source, test hay dữ liệu val.

## Diff do Claude đề xuất

`change_type: add_memory`, `target_cluster: chunk:edge_empty`, dự đoán Δpass +6 pp, Δtoken +2 %.

```diff
--- a/memory.jsonl
+++ b/memory.jsonl
@@ -0,0 +1,3 @@
+{"family":"chunk","tag":"edge_empty","lesson":"For chunking functions, handle empty input explicitly: an empty sequence returns an empty list (no [[]] chunk), and the final partial chunk is kept. Validate size > 0."}
+{"family":"dedupe","tag":"edge_order","lesson":"When deduplicating, keep the first occurrence and preserve the original input order (track seen items while iterating; do not use set() or sorted() for the result)."}
+{"family":"moving_average","tag":"edge_window","lesson":"For moving averages, use only full windows: the result has len(xs)-window+1 values, and is empty when window > len(xs). Reject window <= 0 and avoid off-by-one slice bounds."}
```

Hypothesis của Claude: mỗi cụm trượt một hợp đồng biên mà prompt không nhắc tới; một memory ngắn theo family sẽ sửa được mà không làm prompt chung dài thêm.

## Quy trình chấm (giống core)

Guard PASS (đổi đúng `memory.jsonl`), `run.py lock` thành công, `run.py val --version v1` chạy 40 cặp xen kẽ ở mock, `run.py gate` với cùng PREREG.

## So sánh hai cách tạo ứng viên

| | Core (`idea.json`, người viết) | S4 (`claude -p`) |
|---|---|---|
| Thay đổi | `edit_prompt`, nối 2 câu | `add_memory`, 3 dòng theo family |
| Nhắm | chunk + moving_average (kiểm input) | chunk + dedupe + moving_average |
| v0 / v1 val | 20/40 → 23/40 | 20/40 → 26/40 |
| b / c / c_protected | 4 / 1 / 1 | 9 / 3 / 1 |
| Δpass (dự đoán → đo) | +15 → **+7,5 pp** | +6 → **+15 pp** |
| p McNemar, CI 90 % | 0,375, [−2,5; 17,5] | 0,146, [2,5; 30,0] |
| Δtoken (dự đoán → đo) | +12 → **+11,34 %** | +2 → **+35,83 %** |
| Gate | **REJECT** (b − c = 3 < 4; c_protected = 1) | **REJECT** (c = 3 > 2; c_protected = 1; Δtoken 35,83 % > 20 %) |

Bài đổi kết quả của ứng viên S4:

- **b = 9:** cả 5 bài dedupe (`val-dedupe-3c9820757d`, `-461eceb584` protected, `-74750e9483`, `-830cba7bf4`, `-fb3e7980ec`), cùng `val-merge-config-ab1d9cd77f`, `val-normalize-name-9e8f1ddaab`, `val-paginate-2f5a39369a`, `val-round-money-a9c0827bec`.
- **c = 3:** `val-normalize-name-95239f00a4`, `val-normalize-name-c8e7363539`, `val-parse-ts-72cdfc2e4b` (**protected**). Cả ba thuộc họ không có dòng memory nào.
- chunk và moving_average: 0/5 ở cả v0 và v1.

## Quyết định và lý do

**REJECT** (gate thoát mã 1). Ba ngưỡng bị vi phạm: `max_broken` (c = 3 > 2), `max_protected_broken` (c_protected = 1 > 0), `max_token_increase_pct` (35,83 % > 20 %). Tăng ròng b − c = 6 đạt `min_net_gain`, và CI 90 % [2,5; 30] không chứa 0. Vậy ứng viên có cải thiện thật ở dedupe, nhưng đổi lại làm hỏng 3 bài, trong đó 1 bài protected, và tốn token gấp gần ba lần ngưỡng cho phép.

## Nhận xét

1. **Claude nhắm đúng chỗ nhưng thiếu câu chữ của issue.** Input của proposer chỉ có tag (`edge_empty`), không có `issue.md`. Claude phải đoán hợp đồng, và đoán sai ở chunk: "an empty sequence returns an empty list" ngược với issue dev "Reject empty input". Người viết `idea.json` đọc issue nên tránh được lỗi này. Ngược lại, Claude đề xuất dedupe (thứ tự xuất hiện) mà ứng viên core bỏ qua, và đó là nguồn của toàn bộ 5 bài b ở dedupe.
2. **Dự đoán token sai vì giả định sai về harness.** Claude giả định memory theo family chỉ được nạp cho đúng họ ("without making the general prompt longer") nên dự đoán +2 %. Thực tế `harness/agent.py` nối toàn bộ `memory.jsonl` vào system prompt của mọi tác vụ, nên +35,83 %. Người dự đoán core tính trực tiếp từ độ dài văn bản nên sai lệch dưới 1 điểm phần trăm.
3. **Hồi quy nằm ngoài các họ được nhắc.** Ba bài c (normalize_name, parse_ts) không liên quan tới nội dung memory. Context dài hơn ở mọi tác vụ là một tác dụng phụ; kiểu thay đổi "add_memory" không phải là thay đổi cục bộ khi harness không lọc theo family (xem thêm S1: lọc theo family thì memory chỉ ảnh hưởng đúng họ).
4. **Cổng chấm như nhau cho cả hai cách.** Proposer là người hay model, guard, lock và gate đều chặn đúng: không có ứng viên nào được release. Điều này cho thấy giá trị của quy trình nằm ở phép đo độc lập và ngưỡng đã khóa, không phụ thuộc ai viết đề xuất.
5. **Hướng cải thiện proposer:** thêm câu yêu cầu của `issue.md` dev (đã được phép theo RULES) vào card; nói rõ cho model rằng memory được nạp cho mọi tác vụ; và yêu cầu dự đoán token bằng độ dài văn bản thêm vào.

Giới hạn: một lần gọi Claude, một lượt đo mock; đổi model hay chạy lại có thể cho đề xuất khác.
