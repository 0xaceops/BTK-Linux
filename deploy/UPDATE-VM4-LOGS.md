# Bật log VM4

VM4 có CPU/RAM nhưng chưa có log: cần cập nhật cả agent và bộ đọc log.
Bộ đọc mới nhận container `btk-linux-main-ai-1`, `careerhub-*` và các dịch vụ
trong `docker-compose.cluster.yml`; không lấy container dự án khác.

Trên **VM4**, tại thư mục dự án:

```bash
cd ~/BTK-Linux-main
git status --short
sudo git pull --ff-only origin main
sudo bash deploy/install-ubuntu-agent.sh /etc/careerhub-monitor/node.json
sudo systemctl start careerhub-machine-logs.service
sudo systemctl restart careerhub-vm-agent
sudo systemctl status careerhub-machine-logs.timer careerhub-vm-agent --no-pager
```

Giữ file `/etc/careerhub-monitor/node.json` hiện có của VM4, không dùng file của máy khác.
Nếu Git báo có thay đổi riêng, lưu công việc của thành viên trước khi pull; không reset.

Sau khoảng 30 giây, mở `/admin/machine-logs`, chọn VM4 và phạm vi 3 ngày.
Trong Telegram chọn Log từng máy → VM4. Không cần cấu hình lại bot.

Nếu vẫn chưa có log:

```bash
sudo journalctl -u careerhub-machine-logs.service -u careerhub-vm-agent --since '5 minutes ago' --no-pager -n 40
sudo python3 -c 'import json; d=json.load(open("/run/careerhub-logs/events.json")); print("status:",d["status"],"events:",len(d["events"]),"unavailable:",d.get("unavailable"))'
```

Không gửi file cấu hình chứa token. HTTP 202 là máy chủ đã nhận log;
HTTP 400/404 cần kiểm tra phiên bản Web, HTTP 401 cần kiểm tra cấu hình node.
