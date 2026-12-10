# Các trang quản trị

Đăng nhập tại `/admin/login`. Tất cả trang dưới đây yêu cầu phiên admin; người chưa đăng nhập được chuyển về trang đăng nhập.

| Đường dẫn | Nội dung |
| --- | --- |
| `/admin` | Tổng quan dữ liệu, kết nối máy và lượt crawl gần nhất |
| `/admin/sources` | Thêm, bật/tạm dừng nguồn tuyển dụng; chạy crawl và kiểm tra lại nguồn |
| `/admin/news` | Nguồn RSS và thu thập tin tức |
| `/admin/monitoring` | CPU, RAM, ổ đĩa và container theo từng Ubuntu VM |
| `/admin/moderation` | Phân trang tin bị gắn cờ; duyệt hoặc ẩn tin |
| `/admin/import` | Xác minh và nhập bài tuyển dụng từ nội dung được cung cấp |
| `/admin/logs` | Lọc nhật ký INFO/WARN/ERROR và xuất CSV |
| `/admin/notifications` | Trạng thái Telegram, chính sách khẩn cấp và hướng dẫn kết nối kênh |

Trang tổng quan không tải toàn bộ danh sách nguồn, log, tin kiểm duyệt hay tài nguyên chi tiết. Các phần chi tiết chỉ tải trên trang tương ứng. Thời gian hiển thị UTC+7; máy mất kết nối được ghi là mẫu cuối, không xem như số liệu đang đo.

## Cập nhật trên VM1 Web

Kiểm tra thay đổi của mình trước khi kéo mã mới:

```bash
cd ~/BTK-Linux
git status --short
git pull --ff-only origin main
sudo bash deploy/start-cluster.sh web
```

Nếu Git báo có thay đổi gây xung đột, giữ lại công việc đó và xử lý trước; không dùng `reset --hard` để vượt lỗi. Lệnh khởi động Web build lại Gateway và nạp lại nginx, bao gồm các đường dẫn mới. Không dùng `--no-build` cho lần cập nhật này vì template và JavaScript được đóng trong image.

Mở `/admin`, thử menu từng trang, đăng xuất rồi kiểm tra một trang con bị yêu cầu đăng nhập. API nhận số liệu agent và cấu hình trên các VM còn lại giữ nguyên. Việc cập nhật này không xóa dữ liệu hay volume.
