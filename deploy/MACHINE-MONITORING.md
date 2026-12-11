# Nhiệt độ và log của từng máy Ubuntu

Để gửi log thường/lỗi và xem log từng máy trong bot, làm theo [TELEGRAM-MACHINE-LOGS.md](TELEGRAM-MACHINE-LOGS.md).

Web hiển thị tại:

- `/admin/monitoring`: CPU, RAM, ổ đĩa, nhiệt độ CPU và container theo từng máy.
- `/admin/machine-logs`: log dịch vụ Ubuntu và container của từng máy, lọc máy, thời gian, mức `INFO/WARN/ERROR` và dịch vụ.

Cả trang và API đọc log đều cần đăng nhập admin. Đây là log vận hành riêng, không trộn với nhật ký crawl tại `/admin/logs`.

## 1. Máy 1 cập nhật Web trước

```bash
cd ~/BTK-Linux
git status --short
git pull --ff-only origin main
sudo bash deploy/build-from-installed.sh web
sudo bash deploy/start-cluster.sh web --no-build
```

Web khởi tạo thêm bảng `machine_logs` trong PostgreSQL, không xóa các bảng cũ. Sao lưu trước theo `deploy/backup-database.sh` trên máy 3.

## 2. Mỗi người cập nhật agent trên máy mình

Không gửi file `node.json`/token vào nhóm hoặc lên Git. Dùng lại file riêng đã được cấp cho máy đó; không lấy file của máy khác.

```bash
cd ~/BTK-Linux
git status --short
git pull --ff-only origin main
sudo bash deploy/install-ubuntu-agent.sh /etc/careerhub-monitor/node.json
```

Lần đầu cài thì thay đường dẫn cuối bằng file cấu hình riêng vừa nhận. Không cần build lại Database/AI khi chỉ cập nhật agent. Agent tự chạy lại khi Ubuntu khởi động; các timer đọc số liệu/log cũng tự chạy. Mỗi người tự nhập mật khẩu sudo trên máy mình.

## 3. Kiểm tra trên mỗi máy

```bash
sudo systemctl status careerhub-vm-agent --no-pager
sudo systemctl status careerhub-machine-logs.timer --no-pager
sudo journalctl -u careerhub-vm-agent -n 30 --no-pager
sudo journalctl -u careerhub-machine-logs -n 20 --no-pager
```

Sau khoảng 30–60 giây, tải lại trang giám sát rồi bấm “Xem log máy”. HTTP 401 nghĩa là token của máy/đăng ký không khớp; HTTP 404 thường do Web hoặc Nginx chưa cập nhật. `203/EXEC` là đường dẫn Python/quyền thực thi của agent: chạy lại installer trên chính máy đó.

## Nhiệt độ có chính xác không?

Agent đọc cảm biến CPU mà Ubuntu cung cấp qua `psutil`, hiển thị giá trị cao nhất và từng cảm biến. Không dùng nhiệt độ ổ SSD thay CPU. Máy ảo thường không được hypervisor cung cấp cảm biến CPU: khi không đọc được sẽ ghi **“Không có cảm biến”**, không hiện 0 °C và không lấy số của Windows thay thế. Không thể suy ra nhiệt độ máy vật lý từ % CPU của máy ảo.

Đối chiếu trực tiếp, không cần cài thêm thư viện:

```bash
sudo -u careerhub-monitor /opt/careerhub-monitor/venv/bin/python -c \
  'import psutil; print(psutil.sensors_temperatures())'
```

Nếu kết quả `{}`, VM hiện không cung cấp cảm biến; cài `lm-sensors` không bảo đảm khắc phục được giới hạn của hypervisor. Số liệu cũ khi máy mất tín hiệu được ghi rõ là mẫu cuối.

### Khi thẻ ghi “Cần cập nhật agent”

Trên chính từng VM cần cập nhật (VM1/VM4 trong ảnh), dùng lại cấu hình riêng đã cài. Máy offline phải bật lên trước. Không cần tạo lại token hay gửi mật khẩu cho thành viên khác:

```bash
cd ~/BTK-Linux
git status --short
git pull --ff-only origin main
sudo bash deploy/install-ubuntu-agent.sh /etc/careerhub-monitor/node.json
sudo systemctl status careerhub-vm-agent --no-pager
```

Nếu Git có thay đổi cá nhân, giữ lại/xử lý trước khi pull. Sau 30–60 giây tải lại giám sát. Nếu đổi thành “Không có cảm biến”, agent mới đã gửi trạng thái nhưng chưa có số CPU hợp lệ.

### Khi thẻ ghi “Không có cảm biến”

VM2/VM3 trong ảnh đã gửi trạng thái này; không phải lỗi chưa bật chức năng. Xem cảm biến thô và bộ lọc CPU bằng đúng Python của agent:

```bash
sudo -u careerhub-monitor /opt/careerhub-monitor/venv/bin/python -c 'import sys,psutil; sys.path.insert(0,"/opt/careerhub-monitor"); from ubuntu_agent import collect_temperature; print("Sensors:",psutil.sensors_temperatures()); print("CPU:",collect_temperature())'
systemd-detect-virt
```

Nếu cảm biến rỗng hoặc chỉ có SSD/ACPI chưa xác nhận là CPU thì chưa có nhiệt độ CPU để hiển thị. Nếu chạy Ubuntu trực tiếp trên phần cứng, kiểm tra driver cảm biến đúng loại CPU bằng công cụ của máy đó. Nếu chạy guest trên VMware/VirtualBox/KVM, cần hypervisor cung cấp cảm biến tương ứng; không có một lệnh Ubuntu đảm bảo bật được cảm biến phần cứng trong mọi VM.

Nếu cần nhiệt độ máy vật lý, đo từ hệ điều hành host/BMC rồi xây nguồn số liệu riêng có nhãn “CPU host”. Nhiều VM cùng host không có nhiệt độ CPU vật lý riêng cho từng VM; không chép cùng một số vào các thẻ VM hoặc ước lượng từ % CPU.

Đã có agent riêng cho host Windows và khu vực riêng trên Web: [cài LibreHardwareMonitor, cấp khóa cho từng thành viên và chạy agent](WINDOWS-HOST-TEMPERATURE.md). Số host không trộn vào nhóm VM Ubuntu.

Tham khảo hành vi API cảm biến: https://psutil.io/api/#psutil.sensors_temperatures .

## Log thu thập những gì?

- Journal của Docker, containerd, Tailscale, SSH, agent và hub giám sát.
- stdout/stderr của tối đa 6 container thuộc Compose project `btk-linux` trên mỗi máy; không đọc container dự án khác.
- Mỗi lượt đọc tối đa 40 dòng journal gần nhất và 4 dòng/container trong 72 giờ gần đây; gửi tối đa 64 sự kiện, khoảng 15–60 giây/lượt tùy thời gian đọc.

Đây là bản theo dõi hoạt động gần nhất, **không cam kết đủ mọi dòng trong luồng log có lưu lượng cao**. Log nguyên bản vẫn xem bằng `journalctl` hoặc `docker compose logs` trên máy tương ứng. Chức năng không cho chạy lệnh từ xa, không đọc `.env` hay `docker inspect`; bộ thu cố định chạy root, agent gửi mạng chạy user riêng và không thuộc nhóm Docker. Các mẫu mật khẩu/token/URL có thông tin xác thực được che trước khi gửi và kiểm tra lại khi lưu; tránh ghi bí mật vào log ứng dụng.

Log đã nhận được lưu ở PostgreSQL máy 3, chống trùng theo máy/sự kiện, không tự xóa khi agent restart hay khi Web build lại. Backup DB bao gồm bảng này. Thu thập bắt đầu từ log còn đọc được ở máy và từ lúc cài agent mới; không tạo log quá khứ hoặc log khi máy đang tắt. Khi hub mất kết nối lâu hoặc nguồn log quá nhiều, có thể có khoảng thiếu do giới hạn mẫu trên.
