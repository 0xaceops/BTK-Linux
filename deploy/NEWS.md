# Tin tức thị trường việc làm và thông báo

Trang mới: **`/news`**. Trên trang việc làm có nút **Tin tức** kèm chuông; mở chuông rồi chọn **Xem tin thị trường việc làm**.

## Có những gì?

- Thu thập tiêu đề, trích đoạn ngắn và link bài gốc từ RSS chính thức của **Dân trí, VietNamNet, VnExpress**.
- Lọc 4 chủ đề: thị trường lao động, tuyển dụng, kỹ năng/nghề nghiệp, chính sách lao động. Đây là lọc theo từ khóa tiêu đề, có thể cần điều chỉnh khi nội dung nguồn thay đổi.
- Hiển thị ngày đăng của báo, chỉ lấy tin 0–29 ngày; không dùng giờ crawl làm ngày đăng.
- Tìm theo tiêu đề, lọc theo báo/chủ đề và phân trang. Có ghi nguồn, nút mở bài gốc; không sao chép toàn bộ bài báo.
- Chuông báo số tin mới, danh sách ngắn và nút **Đã đọc tất cả**. Không bật hộp thoại, âm thanh hay tự gửi Telegram cho từng bài báo.
- Trang quản trị có mục **Tin tức thị trường việc làm** để thu thập ngay, tạm dừng/bật từng nguồn và xem lỗi.

Trạng thái đã đọc lưu trên trình duyệt đang dùng, chưa đồng bộ giữa các thiết bị. Lần mở đầu tiên không báo toàn bộ tin cũ là chưa đọc. Khi trang đang mở, chuông kiểm tra mỗi phút; không phải push khi đóng trình duyệt. Scheduler thu thập mỗi giờ, độc lập lịch crawl việc làm 6 giờ/lần. Telegram giữ chế độ chỉ tự gửi cảnh báo khẩn cấp hiện có.

## Cập nhật cụm Ubuntu của nhóm

Bật máy 3 Database và máy 4 AI trước khi chạy các lệnh cập nhật. Script Web hiện kiểm tra kết nối tới các dịch vụ này; chức năng tin tức không dùng mô hình AI.

**Máy 1 Web (`100.104.195.97`) chạy trước:**

```bash
cd ~/BTK-Linux
git pull --ff-only origin main
sudo bash deploy/start-cluster.sh web
```

Lệnh này dựng lại Gateway, tạo hai bảng tin tức trong PostgreSQL đang có và nạp lại Nginx để mở các endpoint mới. Không xóa dữ liệu việc làm. Máy 3 Database cần đang chạy.

**Máy 2 Crawler (`100.116.234.103`) tiếp theo:**

```bash
cd ~/BTK-Linux
git pull --ff-only origin main
sudo bash deploy/start-cluster.sh crawler
```

Lấy tin lần đầu ngay trên máy 2:

```bash
sudo docker compose -f docker-compose.cluster.yml exec -T crawler \
  python -m backend.news --crawl
```

Hoặc đăng nhập quản trị → **Tin tức thị trường việc làm** → **Thu thập tin tức**. Nút này đưa việc vào hàng đợi trên máy 2; cần Crawler/Redis hoạt động. Không cần cập nhật máy 4 AI cho chức năng này.

Mở `http://100.104.195.97:8080/news` khi đang kết nối Tailscale, hoặc thêm `/news` vào địa chỉ Cloudflare đang chạy. Link Cloudflare tạm thời có thể đổi khi khởi động lại tunnel.

## Endpoint

| Endpoint | Quyền và chức năng |
| --- | --- |
| `GET /news` | Trang bản tin công khai |
| `GET /api/news` | Danh sách; nhận `page`, `limit` (1–50), `q`, `publisher`, `topic` |
| `GET /api/news/notifications?after_id=123` | Tin mới sau mốc đã đọc; thiếu mốc thì tạo điểm bắt đầu, không báo tin cũ |
| `GET /api/admin/news/sources` | Admin: nguồn RSS và trạng thái lần đọc gần nhất |
| `POST /api/admin/news/crawl` | Admin: đưa tác vụ tin tức vào hàng đợi |
| `POST /api/admin/news/sources/<id>/toggle` | Admin: bật/tạm dừng nguồn |

Mã chủ đề: `market`, `recruitment`, `skills`, `policy`; `all` để xem tất cả. API quản trị dùng cùng phiên đăng nhập hoặc khóa quản trị đang có. Nginx giữ cơ chế xóa khóa API từ yêu cầu công khai như trước; không đưa mật khẩu vào JavaScript.

## Dữ liệu và vận hành

Tin lưu trong hai bảng riêng `market_news_sources` và `market_news_articles` trên máy 3. Tắt/bật máy vẫn giữ dữ liệu nếu volume PostgreSQL còn nguyên. Đọc lại cùng URL chỉ cập nhật bài cũ, không tạo thêm thông báo. Bộ khóa PostgreSQL ngăn các lượt thu thập tin tức chạy chồng lên nhau trong cùng database.

Các nguồn mặc định do code kiểm soát; bài viết phải thuộc đúng tên miền nhà xuất bản. RSS bị lỗi, đổi định dạng hoặc bị chặn sẽ được ghi rõ trong nguồn và nhật ký, không coi HTTP 200 là đủ để nhập dữ liệu. XML có giới hạn kích thước/số mục, chặn DTD và entity bên ngoài.

Tin từ báo có thể nói về Việt Nam hoặc quốc tế. Đây là bản tin tham khảo; **không cộng số bài báo vào số việc làm hoặc phân tích mẫu tuyển dụng**.

Kiểm tra ngày 07/12/2026 trên máy phát triển: đọc 4 RSS của 3 báo, lưu được 48 bài theo bộ lọc; đã kiểm tra giao diện, bộ lọc, tìm kiếm và chuông trên trình duyệt. Đây không phải số liệu đã nhập trên cụm Ubuntu; nhóm chạy các lệnh trên để triển khai và lấy dữ liệu thật từ mạng của máy 2.
