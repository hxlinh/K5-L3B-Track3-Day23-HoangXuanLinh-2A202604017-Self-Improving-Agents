# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | _(điền)_ |
| Lý do chọn ngưỡng trước val | Khóa và commit trước khi có ứng viên, chưa xem kết quả val. `min_net_gain = 4`: val chỉ có 40 cặp nên +4 cặp (+10 pp) là mức nhỏ nhất đủ tách khỏi dao động; 3 cặp (+7,5 pp) dễ là nhiễu. `max_broken = 2`: tăng ròng có thể che bài bị làm hỏng, cho phép tối đa 2 bài (5 %) hỏng vì 40 mẫu khó đòi c = 0. `max_protected_broken = 0`, `max_critical = 0`, `smoke_required = 3` cố định: không đánh đổi bài quan trọng hay độ ổn định. `max_token_increase_pct = 20`: một bài học ngắn nối vào prompt chỉ nên tăng chi phí vừa phải, tránh "cải thiện" bằng nhồi context. `require_significance = false` (alpha 0,10 vẫn ghi): với 40 cặp McNemar có power thấp; vẫn báo p và CI 90 % để đọc mức chắc chắn, nhưng quyết định dựa trên các ngưỡng tuyệt đối ở trên. |
| Có dùng ứng viên mẫu hoặc sửa tay không | _(điền)_ |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Cấu hình khóa, ứng viên và cụm dev | _(điền)_ |
| Dự đoán, bảng ghép cặp và thống kê | _(điền)_ |
| Token, quyết định và rollback | _(điền)_ |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | _(điền)_ |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | _(điền)_ |
| Δpass và Δtoken: dự đoán so với đo thật | _(điền)_ |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | _(điền)_ |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | _(điền)_ |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | _(điền)_ |
| Bước tiếp theo và cách kiểm chứng | _(điền)_ |
