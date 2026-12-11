# Trợ lý việc làm nội bộ

Trợ lý xuất hiện ở góc phải phía dưới trang Việc làm và Bản tin. Nó giúp tìm tin đang hoạt động, xem tóm tắt mẫu thị trường và hướng dẫn dùng CareerHub.

## Dữ liệu và quyền riêng tư

- API chạy cùng Web trên cụm CareerHub, truy vấn PostgreSQL nội bộ.
- Không gọi API AI bên ngoài, không gửi hội thoại đến Telegram và không lưu lịch sử chat. Nội dung chỉ còn trong trang hiện tại; tải lại trang sẽ xóa.
- Chỉ trả lời các chủ đề tuyển dụng/CareerHub; câu hỏi ngoài phạm vi sẽ được hướng người dùng hỏi đúng chủ đề.
- Job suggestions chỉ lấy tin đang hoạt động, chưa bị gắn cờ, không phải dữ liệu demo và có ngày đăng gốc trong 30 ngày. Mỗi câu trả tối đa 3 tin; link dẫn tới bài gốc HTTPS.
- Thống kê xu hướng là mẫu crawler hiện có, không đại diện toàn bộ thị trường.

## Phạm vi trả lời hiện tại

Tìm việc theo từ khóa trong vị trí, kỹ năng, doanh nghiệp và địa điểm; tóm tắt số lượng/nhóm ngành Việt Nam trong mẫu 30 ngày; hướng dẫn cách dùng bộ lọc, ứng tuyển, nguồn dữ liệu và so khớp CV.

Đây là trợ lý tra cứu theo quy tắc và bản ghi thật, không phải mô hình ngôn ngữ sinh câu trả lời. Mô hình AI local hiện có của dự án dùng cho so khớp CV bằng embedding.

## Triển khai thay đổi

API và giao diện nằm trong image Gateway/Web. Trên VM1, giữ lại thay đổi cá nhân trước khi kéo mã mới:

```bash
cd ~/BTK-Linux
git status --short
git pull --ff-only origin main
sudo bash deploy/build-from-installed.sh web
sudo bash deploy/start-cluster.sh web --no-build
```

Nếu Web dùng Nginx ở cổng 8080, `start-cluster.sh` cũng nạp lại cấu hình route cho `/api/career-assistant`. Không cần cập nhật VM Crawler, Database hay AI cho tính năng này.

Endpoint nội bộ công khai của Web: `POST /api/career-assistant`, JSON `{"message":"Tìm việc kế toán ở Hà Nội"}`. Tối đa 500 ký tự và có giới hạn tốc độ.
