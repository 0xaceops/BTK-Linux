# Trợ lý việc làm nội bộ

Trợ lý xuất hiện ở góc phải phía dưới trang Việc làm và Bản tin. Nó giúp tìm tin đang hoạt động, xem tóm tắt mẫu thị trường và hướng dẫn dùng CareerHub.

## Dữ liệu và quyền riêng tư

- API chạy cùng Web trên cụm CareerHub, truy vấn PostgreSQL nội bộ.
- Không gọi API AI bên ngoài, không gửi hội thoại đến Telegram và không lưu lịch sử chat. Nội dung chỉ còn trong trang hiện tại; tải lại trang sẽ xóa.
- Chỉ trả lời các chủ đề tuyển dụng/CareerHub; câu hỏi ngoài phạm vi sẽ được hướng người dùng hỏi đúng chủ đề.
- Job suggestions chỉ lấy tin đang hoạt động, chưa bị gắn cờ, không phải dữ liệu demo và có ngày đăng gốc trong 30 ngày. Mỗi câu trả tối đa 3 tin; link dẫn tới bài gốc HTTPS.
- Thống kê xu hướng là mẫu crawler hiện có, không đại diện toàn bộ thị trường.

## Phạm vi trả lời hiện tại

Nhận diện tất cả 22 nhóm nghề của dự án từ tên ngành/biến thể tiếng Việt có dấu hoặc không dấu và tên tiếng Anh. Tìm theo ngành, kỹ năng, tỉnh/thành hiện có, phạm vi Việt Nam/quốc tế, remote và thực tập/chưa kinh nghiệm. Kỹ năng được hỏi là điều kiện lọc, không dùng từ chung trong mô tả để đưa việc khác ngành vào kết quả.

Phân biệt câu hỏi tìm việc, yêu cầu kỹ năng, mức lương và mẫu thị trường. Câu hỏi kỹ năng trả số lần kỹ năng xuất hiện trong tin; câu hỏi lương dùng trung vị điểm giữa dải lương tháng VND của tin Việt Nam có dữ liệu, kèm cỡ mẫu. Không suy từ “thỏa thuận” hoặc USD/năm. Kết quả gợi ý chưa phải bảo đảm phù hợp hồ sơ.

Hỏi tiếp như “Còn ở Đà Nẵng?” hoặc “Mức lương bao nhiêu?” giữ bộ lọc đang hỏi trong bộ nhớ trang. Tải lại trang sẽ mất ngữ cảnh; server không lưu hội thoại. Hỏi ngành mới sẽ thay ngữ cảnh. Payload `context` gửi về chỉ chứa bộ lọc hữu hạn được kiểm tra, không phải quyền truy cập dữ liệu riêng.

Với tính toán/chủ đề ngoài nghề nghiệp, trợ lý trả: “Tôi được tạo ra để hỗ trợ tìm việc, tra cứu ngành nghề, kỹ năng, mức lương trong tin tuyển dụng và hướng dẫn sử dụng CareerHub. Tôi không phục vụ tính toán hay các yêu cầu ngoài phạm vi này.” Câu chưa rõ ngành/vị trí sẽ hỏi lại thay vì trả vài việc ngẫu nhiên.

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
