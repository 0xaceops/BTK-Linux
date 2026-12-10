# Log từng máy Ubuntu trong Telegram

Bot có mục **Log từng máy** và lệnh `/logs`. Chọn máy → chọn `Tất cả / INFO / WARN / ERROR` → **Cũ hơn** để xem tiếp. Bot đọc các log máy đã lưu trong PostgreSQL qua API nội bộ; không mở SSH hay chạy lệnh trên máy của thành viên.

Web có nút **Log từng máy trong bot** tại Giám sát, Log máy Ubuntu và Thông báo. Trong từng thẻ máy, **Xem log trong bot** mở đúng máy đó. Nếu Telegram hỏi, bấm **Start** để nhận nội dung. Chỉ chủ bot hoặc thành viên đang ở kênh riêng đã kết nối được xem log trong bot. Trang web và API vẫn cần quyền admin.

## Máy 1: cập nhật Web và hub

Giữ nguyên `.env`, token và cấu hình agent. Nếu Git báo có thay đổi đang làm dở thì lưu/commit phần đó trước khi pull.

```bash
cd ~/BTK-Linux
git status --short
git pull --ff-only origin main
sudo bash deploy/build-from-installed.sh web
sudo bash deploy/start-cluster.sh web --no-build
sudo bash deploy/install-monitor-hub.sh
```

Installer chép chương trình mới sang `/opt/careerhub` và khởi động lại hub, giữ token/kênh đã ghép nối. Không cần nhập lại token nếu bot đang được cấu hình đúng. Nếu hub ở máy riêng, người quản lý máy đó cũng pull và chạy `install-monitor-hub.sh`.

Nếu trước đây đã cài agent hỗ trợ `machine-logs`, máy 2/3/4 không cần build lại để có Telegram. Nếu chưa có log trên Web, làm theo [MACHINE-MONITORING.md](MACHINE-MONITORING.md) để cập nhật agent trên từng máy trước.

Đợi khoảng 30–60 giây, mở bot `/start` hoặc `/logs`. Tên bot trên nút Web được lấy từ `getMe` của đúng bot đang cấu hình, không cố định tên trong mã nguồn. Nút sẽ hiện sau khi hub nhận được tên bot và Web đọc được snapshot của hub.

## Cách gửi tự động

- **ERROR:** ưu tiên ở các vòng kiểm tra của hub, khoảng 15 giây/vòng khi mạng/dịch vụ bình thường.
- **INFO/WARN:** gom riêng theo máy, khoảng mỗi phút; tin gửi không yêu cầu rung/chuông. Cài đặt thông báo của Telegram có thể ảnh hưởng cách thiết bị hiển thị.
- Mỗi đợt tối đa 12 dòng trích; có nút mở log của đúng máy. Bot giới hạn tối đa 4 tin/vòng, xoay vòng giữa các máy. Khi nhiều log, các đợt chờ được đọc tiếp từ PostgreSQL, có thể đến chậm hơn.
- Kênh riêng đã ghép nối là nơi nhận. Nếu chưa nối kênh, gửi cho chủ bot đã ghép nối.
- Lần đầu bật hoặc đổi nơi nhận, bot bắt đầu từ mốc hiện tại để không đổ toàn bộ log cũ vào kênh. Log cũ vẫn xem bằng menu bot (3 ngày) hoặc trên Web (chọn thời gian dài hơn).
- Mốc đã gửi lưu tại `/opt/careerhub/runtime/telegram-machine-log-state.json`. Khởi động lại hub sẽ đọc tiếp; gửi lỗi không tăng mốc, có chờ theo `retry_after` khi Telegram giới hạn tốc độ. Nếu Telegram đã nhận tin nhưng kết nối đứt trước khi xác nhận/lưu mốc, lần thử lại có thể lặp một đợt.

Cảnh báo CPU/RAM/đĩa/mất tín hiệu vẫn hoạt động theo ngưỡng trước đây. Log `ERROR` là mức của dòng log, không tự đồng nghĩa máy đã hỏng hay tin tuyển dụng là giả. Đây là log vận hành đã được agent thu thập có giới hạn, không phải toàn bộ journal của hệ điều hành.

Mặc định tự gửi log bật. Nếu muốn tắt tự gửi nhưng vẫn dùng menu xem log, đặt trong `.env` của checkout trên máy hub:

```ini
TELEGRAM_MACHINE_LOGS=0
```

Rồi chạy lại `sudo bash deploy/install-monitor-hub.sh` để đồng bộ cấu hình. Đặt `1` để bật lại; bot tiếp tục từ mốc đã lưu. Không xóa file mốc nếu muốn giữ tiến độ gửi.

## Nếu chưa thấy log

```bash
sudo systemctl status careerhub-monitor-hub --no-pager
sudo journalctl -u careerhub-monitor-hub -n 40 --no-pager
```

Kiểm tra Web có log từng máy, hub dùng `CAREERHUB_API` nội bộ cổng `8888` và khóa `ADMIN_API_KEY` khớp Web. Không dùng URL qua Nginx public để gọi API bằng khóa header vì proxy xóa header đó. Hub phải đọc được API `/api/system/machine-logs` và `/api/system/machine-logs/feed`.

Không chạy hai hub polling cùng bot. Chỉ khởi động lại một hub sau khi cập nhật; không gửi token hoặc file trạng thái riêng lên GitHub.
