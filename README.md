# NV13 – Ứng dụng lập báo cáo tuần

Ứng dụng chạy trên máy Mac với Python 3.10 trở lên và Ollama. Giao diện, API và cơ sở dữ liệu dùng thư viện chuẩn Python.

## Chạy ứng dụng

1. Mở Terminal tại thư mục mã nguồn và chạy `zsh ./Chay-ung-dung.command`. Lệnh khởi động backend và mở trình duyệt tại http://127.0.0.1:8013.
2. Trong giao diện, chọn **Dùng nhật ký mẫu**, dán nội dung hoặc tải tệp `.txt` UTF-8. Chọn **Tạo báo cáo**.
3. Xem hai bước xử lý, kiểm tra **Báo cáo tuần** và **Dữ kiện nguồn**, rồi tải kết quả. Tab **Lịch sử** hiển thị 20 lượt gần nhất, kể cả lượt lỗi.

Nếu chạy từ Terminal, mở Ollama trước rồi chạy `python3 app.py` trong thư mục mã nguồn. Nếu Ollama chưa có mô hình mặc định, chạy `ollama pull qwen3:4b`. Nếu cổng 8013 đang bận, dùng `python3 app.py --port 8014` và mở địa chỉ được in trong Terminal.

## Cách hoạt động

Backend Python nhận nhật ký tối đa 6.000 ký tự, gọi hai agent trong `bao_cao_tuan.py` và lưu kết quả vào SQLite trong thư mục `du-lieu-app`. Agent 1 trích xuất dữ kiện và tham chiếu, Agent 2 lập báo cáo từ phần bàn giao. Mỗi lần chỉ chạy một báo cáo để hai lượt gọi mô hình không tranh tài nguyên. Dữ liệu được xử lý cục bộ qua Ollama tại 127.0.0.1.

Các đường dẫn chính gồm `POST /api/runs` để tạo lượt, `GET /api/runs` để lấy lịch sử, và `GET /api/runs/<id>` để lấy tiến trình hoặc kết quả. CLI cũng chạy độc lập. Ví dụ: `python3 bao_cao_tuan.py vi-du/nhat-ky.txt --out ket-qua-demo`. Có thể chọn thư mục SQLite khác bằng `--data-dir`.
