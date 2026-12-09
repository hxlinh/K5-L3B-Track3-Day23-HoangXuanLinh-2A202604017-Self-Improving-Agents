# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | `mock` cho toàn bộ core (dev, propose, val theo cặp, smoke), nhãn model `qwen/qwen3-coder-30b-a3b-instruct`, 0 lượt gọi mạng, 0 USD. Chạy bằng Python 3.12.16 trong WSL Ubuntu: trên Windows, preflight báo `task_hashes_ok: false` vì `tools/gen_tasks.py` ghi tệp bằng `write_text()` nên xuống dòng thành CRLF và hash sinh lại lệch; tệp này đóng băng nên không sửa, chuyển sang Linux thì mọi mục preflight đạt. |
| Lý do chọn ngưỡng trước val | Khóa và commit trước khi có ứng viên, chưa xem kết quả val. `min_net_gain = 4`: val chỉ có 40 cặp nên +4 cặp (+10 pp) là mức nhỏ nhất đủ tách khỏi dao động; 3 cặp (+7,5 pp) dễ là nhiễu. `max_broken = 2`: tăng ròng có thể che bài bị làm hỏng, cho phép tối đa 2 bài (5 %) hỏng vì 40 mẫu khó đòi c = 0. `max_protected_broken = 0`, `max_critical = 0`, `smoke_required = 3` cố định: không đánh đổi bài quan trọng hay độ ổn định. `max_token_increase_pct = 20`: một bài học ngắn nối vào prompt chỉ nên tăng chi phí vừa phải, tránh "cải thiện" bằng nhồi context. `require_significance = false` (alpha 0,10 vẫn ghi): với 40 cặp McNemar có power thấp; vẫn báo p và CI 90 % để đọc mức chắc chắn, nhưng quyết định dựa trên các ngưỡng tuyệt đối ở trên. |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không. Ứng viên sinh bởi `python run.py propose` từ `submission/idea.json` (`used_example: false`, `edited_by_human: false`). Không đọc `harness/llm_mock.py`, `patches.json`, `evaluator/` hay `tasks/val*` khi viết lesson. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | 088af9aab712b4868ef19ca82402f603fabc4f376bb337cfa362f16662302eee |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 15 pp |
| Dự đoán Δtoken | 12 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 19 / 4 / 1 / 16 |
| Hồi quy protected | 1 |
| Δpass | 7,50 pp |
| McNemar exact p | 0,3750 |
| Khoảng tin cậy 90 % | -2,50 đến 17,50 pp |
| Δtoken | 11,34 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Một thay đổi `edit_prompt`, nối 2 câu vào cuối prompt v0, nhắm cụm `chunk:edge_empty`. **Câu 1** ("Raise ValueError for each input the issue says to reject, such as empty input, a nonpositive size or window, or a window longer than the input"): cả 3 bài `dev-chunk-50ce085b3a`, `dev-chunk-5a0b7d48d0`, `dev-chunk-f227677edf` qua suite `visible` nhưng trượt suite `evaluator` với tag `edge_empty`; issue của cả ba ghi "Reject empty input and nonpositive size", còn source gốc không có nhánh từ chối nào. Cụm `moving_average:edge_window` (`dev-moving-average-67f4d2b7bd`, `-e03ee8f35c`, `-fb26dc304b`) có cùng nguyên nhân: issue ghi "Reject a nonpositive window and a window longer than the input, including empty input". **Câu 2** ("Inputs the issue says to accept or return empty for must not raise"): issue `dev-paginate-*` ghi "A past-end offset and empty input return an empty list", nên câu 1 nếu hiểu chung chung sẽ có thể làm hỏng paginate; câu 2 để phòng hồi quy đó. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | **REJECT**, gate thoát mã 1, bằng chứng hợp lệ (đủ 40 cặp, hash khớp lock, cùng mode, model, seed, run_id). Hai lý do: (1) `min_net_gain`: b − c = 4 − 1 = 3 < 4; (2) `max_protected_broken`: c_protected = 1 > 0. Các ngưỡng còn lại đạt: c = 1 ≤ `max_broken` 2; critical = 0 ≤ 0; Δtoken 11,34 % ≤ 20 %. `require_significance = false` nên p = 0,375 không dùng để quyết định, chỉ để đọc mức chắc chắn. Chạy lại `gate` hai lần ra cùng JSON và cùng mã thoát. Release không chạy, `ACTIVE` giữ v0. |
| Δpass và Δtoken: dự đoán so với đo thật | **Δpass:** dự đoán +15 pp (khoảng 6 cặp ròng), đo được +7,5 pp (v0 20/40, v1 23/40), lệch −7,5 pp. Dự đoán quá lạc quan: tôi giả định lesson sẽ sửa phần lớn 10 bài chunk/moving_average trên val, nhưng thực tế sửa được 0. **Δtoken:** dự đoán +12 %, đo được +11,34 % (466,55 lên 519,45 token/bài). Rất sát, vì dự đoán dựa trên phép tính trực tiếp: thêm khoảng 215 ký tự, tức khoảng 54 token, trên nền khoảng 460 token/bài ở dev. Dự đoán chi phí dễ hơn dự đoán hiệu quả. |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | 5 flip. **c = 1:** `val-paginate-0e8af1df35` (paginate, **protected**): v0 đạt, v1 trượt với tag `edge_bounds`. Đây đúng là rủi ro đã thấy từ dev: lesson nhắc "empty input" trong ngữ cảnh *raise*, trong khi paginate yêu cầu trả list rỗng; câu phòng hồi quy không đủ. **b = 4:** `val-merge-config-ab1d9cd77f` (merge_config, `edge_none`), `val-paginate-2f5a39369a` (paginate, `edge_bounds`), `val-parse-ts-8ddd7cdd5c` (parse_ts, `edge_tz`), `val-round-money-a9c0827bec` (round_money, `edge_rounding`). Cả 4 bài b đều **ngoài** nhóm lesson nhắm tới. Nhóm mục tiêu không đổi: chunk 0/5 lên 0/5 và moving_average 0/5 lên 0/5, vẫn cùng tag `edge_empty`/`edge_window`; dedupe 0/5 lên 0/5. Vì vậy 4 bài b nhiều khả năng là dao động do prompt đổi, không phải tác dụng của lesson; CI 90 % [−2,5; 17,5] pp chứa 0 cũng nói điều tương tự. |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | (1) **Ít mẫu:** 40 cặp, mỗi nhóm chỉ 5 bài; một flip là ±2,5 pp, và p = 0,375, CI chứa 0, nên không phân biệt được +7,5 pp với nhiễu. (2) **Bất đồng ít:** chỉ 5 cặp bất đồng, nên McNemar có power rất thấp. (3) **Thiên lệch chọn ứng viên:** ở đây chỉ thử 1 ứng viên nên chưa có winner's curse; nhưng giờ val đã bị nhìn, mọi ứng viên sau mà chọn theo val sẽ đánh giá quá cao. (4) **Mock tất định** theo từ khóa và cấu hình: kết quả chỉ đúng cho lượt đo này, và kết quả live có thể khác (BENCHMARK cho thấy b dao động 2–4 giữa các lượt live với cùng ứng viên). (5) 8 bài protected: một bài hỏng đã đủ để REJECT, đúng thiết kế, nhưng với ít mẫu thì quyết định nhạy với từng bài. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | **CHƯA ĐO.** Giảng viên đo held-out sau freeze (`results/FREEZE.json`, commit `6235d616ee85377a0e88fb96dcde1293cc22f8d7`, `ACTIVE = v0`, `candidate_hash` của v1) trên cả v0 và v1. Dự kiến held-out cũng không cho thấy cải thiện ở nhóm chunk/moving_average, vì val đã cho 0/10. |
| Bước tiếp theo và cách kiểm chứng | (1) **Giữ v0** (REJECT, đã diễn tập rollback: smoke 3/3, state khôi phục, snapshot không tương thích bị chặn). (2) **Sửa giả thuyết trên dev, không trên val:** lesson hiện tại không đổi được cách sửa của nhóm mục tiêu, nên viết lại cụ thể hơn theo từng họ (ví dụ "for batching, check `size <= 0` and empty input first") thay cho một câu gộp; tách hẳn ý "empty input" khỏi ngữ cảnh chung để không ảnh hưởng paginate; cân nhắc dùng `add_skill` theo họ thay vì sửa prompt chung. (3) **Kiểm chứng trên dev trước:** chạy `dev --version v1` trên bản sao để xem cụm `chunk:edge_empty` có giảm không. (4) **Đo trên tập chưa nhìn:** val đã bị dùng cho quyết định này, nên ứng viên mới phải khóa lại (PREREG giữ nguyên) và được đánh giá trên tập độc lập (ví dụ `val_b` hoặc held-out), kèm ghi rõ số ứng viên đã thử. (5) Nếu thử ở mode live, lặp ít nhất 3 lượt để đo dao động trước khi kết luận. |
