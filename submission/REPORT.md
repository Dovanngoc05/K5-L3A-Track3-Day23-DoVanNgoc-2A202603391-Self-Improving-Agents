# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | Mode `mock`, model `qwen/qwen3-coder-30b-a3b-instruct`, `seed = 2311`. |
| Lý do chọn ngưỡng trước val | Chốt trước khi tạo ứng viên theo chuẩn benchmark trên 40 cặp val: `min_net_gain=4` (+10 pp để tránh nhiễu nhỏ), `max_broken=2` (chặn trường hợp tăng ròng nhưng làm hỏng nhiều bài cũ), `max_protected_broken=0` và `max_critical=0` (bảo vệ tuyệt đối nhóm protected và an toàn thực thi), `max_token_increase_pct=20` (ngăn nhồi context), `require_significance=false` kèm `alpha=0.10` (vẫn báo cáo đầy đủ p-value McNemar và CI 90%), `smoke_required=3`. |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không (`used_example: false`, `edited_by_human: false`). Ứng viên `v1` được tạo tự động từ `submission/idea.json` thông qua `starter/propose.py`. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | e201f8ac93668008bcd94ffc92e11f2cde4c12480adcea648497cad7afb24792 |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 17.5 pp |
| Dự đoán Δtoken | 12.0 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 18 / 8 / 2 / 12 |
| Hồi quy protected | 0 |
| Δpass | 15,00 pp |
| McNemar exact p | 0,1094 |
| Khoảng tin cậy 90 % | 2,50 đến 27,50 pp |
| Δtoken | 15,88 % |
| Quyết định | ACCEPT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Câu 1 (về `chunk`): dựa trên cụm `chunk:edge_empty` gồm `dev-chunk-50ce085b3a`, `dev-chunk-5a0b7d48d0`, `dev-chunk-f227677edf` — cả 3 bài đều qua test `visible` nhưng trượt `evaluator` với tag `edge_empty` do không từ chối input rỗng và `size <= 0` theo `issue.md`. Câu 2 (về `moving_average` kèm rào tránh ảnh hưởng `paginate` và `merge_config`): dựa trên cụm `moving_average:edge_window` gồm `dev-moving-average-67f4d2b7bd`, `dev-moving-average-e03ee8f35c`, `dev-moving-average-fb26dc304b` — cả 3 qua `visible` nhưng trượt `evaluator` với tag `edge_window` do không từ chối `window <= 0`, `window > len(items)` hoặc input rỗng; đồng thời giữ nguyên xử lý input rỗng của `paginate` và `merge_config` đã nêu trong prompt `v0`. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | Quyết định **`ACCEPT`** (mã thoát `0`, `reasons: []`) vì thỏa toàn bộ ngưỡng đã khóa trong `PREREG.json`: `b - c = 8 - 2 = 6 ≥ min_net_gain (4)`, `c = 2 ≤ max_broken (2)`, `c_protected = 0 ≤ max_protected_broken (0)`, `critical = 0 ≤ max_critical (0)`, `token_increase_pct = +15,88 % ≤ max_token_increase_pct (20 %)`, `require_significance = false` (vẫn báo cáo đầy đủ `p_value = 0,1094` và khoảng tin cậy 90 % bootstrap `2,50` đến `27,50` pp), và smoke test khi release đạt `3/3 ≥ smoke_required (3)`. |
| Δpass và Δtoken: dự đoán so với đo thật | `Δpass`: dự đoán `+17.5 pp`, đo thật `+15,00 pp` (tăng từ 20/40 = 50 % lên 26/40 = 65 %, lệch `-2,50 pp` vì phát sinh 2 ca hồi quy `c` và phần `moving_average` không tạo thêm ca `b` trên `val`). `Δtoken`: dự đoán `+12.0 %`, đo thật `+15,88 %` (tăng từ 466,55 lên 540,65 token/task, cao hơn dự đoán `+3,88 %` do 2 câu bổ sung dài hơn ước tính ban đầu nhưng vẫn dưới trần 20 %). |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | Tổng 10 ca flip (`b = 8`, `c = 2`). **8 ca `b` (`v0` trượt sang `v1` đạt):** 5 bài `chunk` (`edge_empty`: `val-chunk-09ac7d7dec`, `val-chunk-0cb759c88b`, `val-chunk-3877a78313`, `val-chunk-89d0ae5397` [protected], `val-chunk-aca6163b3d`), 1 bài `merge_config` (`edge_none`: `val-merge-config-ab1d9cd77f`), 1 bài `paginate` (`edge_bounds`: `val-paginate-2f5a39369a`), 1 bài `round_money` (`edge_rounding`: `val-round-money-a9c0827bec`). **2 ca `c` (`v0` đạt sang `v1` trượt, đều `protected: false`):** `val-parse-ts-dec8951ad8` (`parse_ts`, trượt tag `edge_tz`) và `val-round-money-8efec29567` (`round_money`, trượt tag `edge_rounding`). |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | Cỡ mẫu nhỏ (`n = 40`), khoảng tin cậy 90 % còn rộng (`2,50` đến `27,50` pp) và McNemar exact `p = 0,1094 > 0,10` chưa đạt ý nghĩa thống kê ở `α = 0,10`; tồn tại nguy cơ thiên lệch chọn lọc (winner's curse / overfit vào `val`) nếu thử nhiều ứng viên rồi chọn theo điểm `val`; kết quả đo ở mode `mock` mang tính tất định theo từ khóa nên chưa phản ánh hết độ biến thiên khi gọi LLM thực. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | **CHƯA ĐO** (giảng viên sẽ đo trên tập held-out sau `FREEZE` cho cả `v0` và `v1` đã khóa). |
| Bước tiếp theo và cách kiểm chứng | Với kết quả `ACCEPT`: chờ điểm held-out để xác nhận không overfit; ở vòng cải tiến mới có thể rút gọn câu chữ để giảm `Δtoken` và xử lý riêng cụm `dedupe:edge_order` chưa được giải quyết. **Nếu kết quả là `REJECT` (hoặc hồi quy trên held-out):** giữ nguyên `ACTIVE = v0`, không sửa `PREREG` và không sửa đè ứng viên đã khóa; phân tích nguyên nhân 2 ca hồi quy `c` (`parse_ts`, `round_money`), tách thay đổi hẹp hơn (chỉ xử lý `chunk` hoặc tách từng họ sang `skills/*.md`), khóa lại ứng viên mới và kiểm chứng theo cặp trên tập đánh giá độc lập. |
