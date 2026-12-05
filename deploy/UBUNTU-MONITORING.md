# Giám sát nhiều máy Ubuntu Server của nhóm

Không cố định số máy hoặc vai trò. Mỗi máy có ID, tên, thành viên và khóa agent riêng. Agent chạy trực tiếp **trong Ubuntu của máy ảo**, đo phần vCPU/RAM/ổ đĩa mà hệ điều hành guest nhìn thấy. Không chạy agent trong container và không đo máy Windows vật lý thay cho guest.

Luồng: agent từng Ubuntu → HTTPS hoặc IP gateway qua VPN → API trung tâm → Redis lưu mẫu cuối → trang quản trị và menu Telegram. Bot kiểm tra thành viên kênh riêng; thành viên chọn máy, chỉ xem dữ liệu. Chỉ một máy chạy bộ điều phối Telegram, tránh nhiều tiến trình getUpdates tranh cùng bot.

Agent mới gửi thêm trạng thái, healthcheck, CPU và RAM từng container. Installer cài một bộ đọc Docker riêng bằng systemd; agent chỉ đọc snapshot đã lọc. Cách cài mới/cập nhật nằm trong [hướng dẫn giám sát Docker](DOCKER-MONITORING.md).

**Bàn giao file mà không chia sẻ mật khẩu Ubuntu:** làm theo [hướng dẫn gửi agent riêng](AGENT-HANDOFF.md). Người quản trị lấy file bằng tài khoản của chính mình, gửi đúng file cho từng người; người nhận tự cài trên VM của mình.

## 1. Gateway trung tâm

Gateway chạy bản API mới với Redis, đặt `MONITOR_NODES_FILE` tới registry. docker-compose.yml và docker-compose.cluster.yml đã có mount `runtime/monitor-private` chỉ đọc vào gateway. Không chuyển toàn bộ runtime Windows vào Ubuntu. Registry và agent config đều ngoài Docker build/Git.

Nếu dùng cấu hình cluster hiện có, thay các IP minh họa bằng IP/VPN thật của nhóm; số máy giám sát không bị giới hạn bởi 5 profile tham khảo của ứng dụng. Gateway cần kết nối Redis; chỉ cho Redis truy cập từ các máy được phép qua VPN.

## 2. Đăng ký từng máy khi nhóm chốt danh sách

Chạy tại thư mục dự án **trên gateway**, ví dụ:

```bash
python3 deploy/register_vm.py --id vm-an --name "Ubuntu cua An" --owner "An" --role crawler --hub http://IP_VPN_GATEWAY:8888
```

Thay `IP_VPN_GATEWAY` bằng IP thật dạng số; không giữ chữ mẫu. Hoặc dùng URL HTTPS cố định của gateway. Script tạo `runtime/node-configs/vm-an.json`, chứa khóa chỉ dành cho máy này; không in khóa lên màn hình. Registry chỉ lưu hash khóa và thông tin phân công. Không ghi đè ID có sẵn. Lặp lại với các ID khác tùy số thành viên. Tên/role không làm thay đổi chức năng của VM.

Nếu gateway đang là máy Windows thử nghiệm, chạy lệnh bằng `python` thay `python3`. Endpoint public đã hỗ trợ nhận mẫu có khóa agent riêng; không cần mật khẩu admin hoặc token Telegram trên máy thành viên. Quick Tunnel đổi URL thì phải cập nhật hub_url trong từng agent config; nên dùng IP VPN ổn định khi triển khai thật.

## 3. Cài trong mỗi máy ảo Ubuntu

Chép thư mục `deploy` và **đúng tệp config của máy đó** vào Ubuntu qua kênh riêng của nhóm, rồi chạy tại thư mục dự án:

```bash
sudo bash deploy/install-ubuntu-agent.sh /duong-dan-rieng/vm-an.json
sudo systemctl status careerhub-vm-agent --no-pager
sudo journalctl -u careerhub-vm-agent -n 30 --no-pager
```

Installer dùng Python virtualenv, tạo user hệ thống không đăng nhập, đặt config tại `/etc/careerhub-monitor/node.json` với quyền root/nhóm agent đọc, tạo systemd service tự chạy khi VM khởi động. Agent không vào nhóm Docker và không chạy root. Bộ đọc Docker riêng chạy root bằng script thuộc root, chỉ xuất snapshot số liệu. Script yêu cầu Ubuntu và từ chối chạy trong Docker. Nếu cần kiểm tra một lần:

```bash
sudo -u careerhub-monitor /opt/careerhub-monitor/venv/bin/python /opt/careerhub-monitor/ubuntu_agent.py --config /etc/careerhub-monitor/node.json --once
```

Đồng hồ Ubuntu cần đồng bộ thời gian; gateway từ chối mẫu lệch quá 120 giây. Mẫu gửi mỗi 15 giây, giới hạn 32 KiB; khóa không được đi theo redirect. HTTPS được xác minh chứng chỉ; HTTP chỉ chấp nhận IP riêng/VPN dạng số. Không dùng IP public với HTTP.

### Nếu agent báo `203/EXEC`

Đây là lỗi systemd chưa thực thi được Python của agent, chưa đến bước gửi số liệu qua mạng. Có thể do Python/venv bị thiếu, đường dẫn không có quyền truy cập hoặc filesystem không cho phép thực thi. Hai máy cùng mã nguồn vẫn có thể khác quyền hoặc môi trường Python.

Xem nguyên nhân trên đúng VM bị lỗi:

```bash
sudo journalctl -u careerhub-vm-agent -n 20 --no-pager
sudo namei -l /opt/careerhub-monitor/venv/bin/python
sudo -u careerhub-monitor /opt/careerhub-monitor/venv/bin/python --version
```

Installer mới đặt umask rõ ràng, sửa quyền đọc/chạy của **riêng venv** cho nhóm agent và kiểm tra import bằng tài khoản service trước khi bật service. Chạy lại bằng khóa đang có; không cần đăng ký lại hoặc thay khóa:

```bash
cd ~/BTK-Linux
git pull --ff-only origin main
sudo bash deploy/install-ubuntu-agent.sh /etc/careerhub-monitor/node.json
sudo systemctl status careerhub-vm-agent --no-pager
```

Nếu log là `Permission denied` và đường dẫn venv tồn tại, có thể sửa riêng quyền code trước khi restart:

```bash
sudo chgrp -Rh careerhub-monitor /opt/careerhub-monitor/venv
sudo chmod -R g+rX /opt/careerhub-monitor/venv
sudo -u careerhub-monitor /opt/careerhub-monitor/venv/bin/python --version
sudo systemctl reset-failed careerhub-vm-agent
sudo systemctl restart careerhub-vm-agent
```

Nếu vẫn lỗi, gửi log và kết quả `namei`; giữ nguyên bảo vệ service, không dùng `chmod 777`, không đổi agent sang chạy root. Không gửi nội dung khóa JSON.

## 4. Máy điều phối Telegram

Ở môi trường thử nghiệm, bộ giám sát đang chạy trên Windows và kênh riêng đã kết nối. Trước khi chuyển bot sang Ubuntu, dừng `deploy/Stop-Monitor.ps1` trên Windows để tránh hai bộ polling cùng token.

Trên một máy Ubuntu được chọn làm monitoring hub, đặt code ở `/opt/careerhub`, tạo `.venv-monitor` bằng `python3 -m venv`, cài `deploy/requirements-monitor.txt`. User service là `careerhub-monitor`; cần quyền đọc code và `.env`, quyền ghi `/opt/careerhub/runtime`. `.env` của riêng hub chỉ cần:

```dotenv
MONITOR_MODE=cluster
CAREERHUB_API=http://IP_VPN_GATEWAY:8888
ADMIN_API_KEY=MAT_KHAU_ADMIN_RIENG_DANG_DUNG
```

Thay toàn bộ giá trị mẫu. Chuyển riêng hai tệp `runtime/telegram-monitor.json` và `runtime/telegram-channel.json` từ môi trường thử nghiệm sang hub bằng kênh riêng; giữ quyền đọc cho user service. Có thể chuyển `runtime/monitor-state.json` và `runtime/telegram-bot-state.json` để giữ chống gửi trùng và offset. Không chép token bot vào máy thành viên khác.

Cài `deploy/careerhub-monitor-hub.service` vào `/etc/systemd/system/`, chạy `sudo systemctl daemon-reload` rồi `sudo systemctl enable --now careerhub-monitor-hub`. File service cho phép ghi duy nhất thư mục runtime. Bot monitor và bot nhận CV phải dùng token khác nhau; compose cluster đã tách bot CV thành profile `cvbot` tùy chọn, biến `TELEGRAM_CV_BOT_TOKEN` riêng. Đăng ký agent cho chính VM monitoring hub nếu muốn nó xuất hiện trong danh sách các VM.

## 5. Xem và cảnh báo

Quản trị → Máy Ubuntu của các thành viên; Telegram /start → Các máy Ubuntu → chọn máy. Máy chưa gửi lần nào hiện **Chờ agent kết nối**, không hiển thị CPU/RAM giả. Mẫu quá 90 giây hiện cũ; quá 180 giây hiện mất tín hiệu và báo khẩn cấp một lần theo tên VM. Mẫu cuối vẫn giữ để đối chiếu, không gọi đó là số liệu hiện tại.

Ngưỡng máy thật: CPU ≥95% trong 5 phút; RAM ≥95% hoặc còn <500 MiB trong 2 phút; ổ dùng ≥98%, hoặc phân vùng từ 10 GiB còn <2 GiB, trong 1 phút. Với phân vùng nhỏ như /boot và EFI, chỉ ngưỡng phần trăm đầy được dùng để tránh báo khẩn do kích thước phân vùng vốn nhỏ. Mỗi sự cố chỉ báo một lần, sau phục hồi rồi tái diễn mới báo lại. Không đẩy log nguồn, tiến độ crawl hoặc báo cáo định kỳ. Tài nguyên Windows thử nghiệm không phát cảnh báo CPU/RAM/ổ đĩa vào kênh.

Nếu bộ điều phối/API/mạng trung tâm mất kết nối thì không thể kết luận mọi VM cùng tắt; hệ thống báo lỗi đường giám sát thay vì dùng số liệu cũ để báo quá tải. Khi VM chạy bot bị tắt hẳn, cần một dịch vụ uptime bên ngoài để báo sự cố của chính bộ điều phối.
