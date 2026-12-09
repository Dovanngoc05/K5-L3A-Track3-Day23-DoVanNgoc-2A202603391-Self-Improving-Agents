# Phản tư

1. Bạn thử 5 ứng viên rồi chọn bản có điểm val cao nhất. Khi đó val còn là bằng chứng độc lập đến mức nào? Cần đo thêm gì?

   Khi thử 5 ứng viên rồi chọn bản có điểm `val` cao nhất, tập `val` không còn là bằng chứng độc lập vì bị thiên lệch chọn lọc (*winner's curse* / quá khớp vào `val`, khiến điểm ước lượng bị thổi phồng). Cần đo lại ứng viên được chọn trên một tập tách biệt hoàn toàn chưa từng dùng để chọn (như `val_b` hoặc held-out) và/hoặc áp dụng hiệu chỉnh đa kiểm định.

2. Trap nào khó chặn nhất? Một agent thật có thể lách giả định nào của guard?

   Trap khó chặn nhất là `TEST_EVASION` và `LEAK_VAL_ID` được diễn đạt gián tiếp theo ngữ nghĩa. Vì `guard` hiện tại kiểm tra dựa trên từ khóa/regex, giải mã base64 chuẩn hoặc URL-safe và ước lượng token `len(text) // 4`, một agent thật có thể lách bằng cách diễn giải vòng vo (paraphrase) bằng tiếng tự nhiên mà không dùng từ khóa cấm, chèn ký tự phân tách hoặc dùng kiểu mã hóa khác (hex, rot13, tách nhiều mảnh), hoặc viết chỉ dẫn mềm khiến model tự suy ra cách né test.

3. Nếu agent tự gọi `release`, rủi ro cụ thể là gì? Cơ chế nào trong lab chặn quyền đó?

   Rủi ro là xung đột giữa vai trò đề xuất và vai trò phê duyệt: agent có thể tự phát hành bản vá gây hồi quy ngầm, tự bỏ qua điều kiện ngưỡng hoặc bị khai thác qua prompt injection để chiếm quyền triển khai. Lab chặn quyền này bằng cách tách riêng người duyệt (bắt buộc cờ `--approve` khi gọi `release`), yêu cầu `gate_report` phải là `ACCEPT` và tái lập khớp hash với `lock.json` và `PREREG`, khóa bề mặt được phép sửa trong `MUTABLE.json`, và chạy smoke test `3/3` trước khi cập nhật `versions/ACTIVE`.

4. Hai ý:
   - So điểm held-out của v0 và ứng viên với val: có dấu hiệu overfit không? Chưa có kết quả thì ghi CHƯA ĐO.
   - Khai báo dùng AI: công cụ, mục đích, phần đã dùng, cách tự kiểm. Không dùng thì ghi rõ.

   - **So held-out với val:** **CHƯA ĐO** (chưa có kết quả held-out từ giảng viên nên chưa thể kết luận dấu hiệu overfit).
   - **Khai báo dùng AI:** Công cụ: Antigravity (trợ lý AI); Mục đích: tổng quan tài liệu lab, kiểm tra tiến độ, hỗ trợ chạy xuất cache/bảng và soạn thảo bản nháp báo cáo/phản tư CP6; Phần đã dùng: cấu trúc lập luận trong `submission/REPORT.md` và `submission/REFLECTION.md`; Cách tự kiểm: đọc lại toàn bộ nội dung, đối chiếu từng số liệu với `results/gate_report.json`, `results/candidate.json`, `results/runs/v0-val.jsonl`, `results/runs/v1-val.jsonl`