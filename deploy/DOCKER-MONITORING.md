# Giám sát container Docker trên từng Ubuntu

Mỗi VM có danh sách container riêng trong trang quản trị và menu Telegram. Bạn xem được tên, trạng thái, healthcheck, CPU và RAM. Chức năng này chỉ đọc số liệu, không điều khiển container từ Web/bot.

## 1. Khi cài mới

Làm theo [hướng dẫn nhóm 4 người](../HUONG-DAN-NHOM-4-NGUOI.md) để chạy hệ thống và [đăng ký agent cho từng VM](UBUNTU-MONITORING.md). Mỗi máy chỉ nhận file khóa của chính mình.

Trên từng VM, chạy installer với đường dẫn file khóa đã nhận:

```bash
cd /opt/careerhub
sudo bash deploy/install-ubuntu-agent.sh /duong/dan/config-cua-may-nay.json
```

Installer mới cài luôn bộ đọc Docker, timer và agent. Không cần thêm mật khẩu Database, mật khẩu admin hay token Telegram vào agent.

## 2. Nếu đã cài agent bản cũ

**Trên cả 4 VM**, cập nhật repo; giữ nguyên `.env` và khóa agent:

```bash
cd /opt/careerhub
sudo git pull --ff-only origin main
```

Nếu Git báo có thay đổi local hoặc nhánh bị lệch, xử lý thay đổi đó trước, không ghi đè bằng reset.

**Người 1 trên VM Web:** cập nhật API và giao diện trước:

```bash
sudo bash deploy/start-cluster.sh web
```

Nếu VM Web đã cài Telegram hub, khởi động lại hub để nạp phần hiển thị mới:

```bash
sudo systemctl restart careerhub-monitor-hub
```

Sau đó **mỗi người trên VM mình** chạy lại installer bằng khóa đang có. Không cần đăng ký ID hoặc tạo khóa mới:

```bash
cd /opt/careerhub
sudo bash deploy/install-ubuntu-agent.sh /etc/careerhub-monitor/node.json
```

Nếu hub đặt ở VM khác thì pull mã và restart hub trên đúng VM đó. Không bật thêm một hub Telegram.

## 3. Kiểm tra trên từng VM

```bash
sudo systemctl status careerhub-docker-metrics.timer --no-pager
sudo systemctl status careerhub-vm-agent --no-pager
sudo cat /run/careerhub-docker/stats.json
```

- Timer cần `active (waiting)` hoặc đang kích hoạt collector; agent cần `active (running)`.
- File JSON cần `available: true` và danh sách `containers` đúng máy này. Nếu máy không có container, danh sách rỗng là hợp lệ.
- Collector là service chạy một lần mỗi lượt; trạng thái `inactive (dead)` giữa các lượt là bình thường nếu timer vẫn hoạt động và file tiếp tục cập nhật.

Mở `http://IP_WEB_THAT:8080/admin` → phần các máy Ubuntu → xem **Container Docker** bên trong từng máy. Chờ khoảng 15–30 giây sau khi cập nhật. Telegram: `/start` → **Các máy Ubuntu** → chọn tên máy.

## 4. Nếu chưa thấy số liệu

```bash
sudo docker ps -a
sudo systemctl start careerhub-docker-metrics.service
sudo journalctl -u careerhub-docker-metrics.service -n 30 --no-pager
sudo journalctl -u careerhub-vm-agent -n 30 --no-pager
```

| Hiển thị | Cách xử lý |
| --- | --- |
| Chưa có bộ đọc Docker | Pull mã và chạy lại installer trên đúng VM |
| Chưa đọc được Docker | Kiểm tra Docker Engine đang chạy, rồi chạy collector một lần bằng lệnh trên |
| Mẫu Docker đã cũ | Kiểm tra timer và log collector; mẫu quá 90 giây không được coi là mới |
| Có trạng thái nhưng CPU/RAM là `—` | Chưa đo được hoặc container đã dừng; không phải CPU/RAM bằng 0 |
| VM mất tín hiệu | Kiểm tra agent, đồng hồ và kết nối tới Web/Redis; không kết luận mọi container đã dừng |

## Các điểm cần hiểu

- Bộ đọc chạy trên **từng Ubuntu**, đọc Docker Engine tại `/var/run/docker.sock`. Hướng dẫn này dùng Docker Engine cài bằng APT ở đường dẫn `/usr/bin/docker`; Docker rootless hoặc socket tùy chỉnh chưa được hỗ trợ.
- Chỉ bộ đọc riêng chạy bằng root, với script cài đặt thuộc root; nó gọi các lệnh cố định `docker ps` và `docker stats`. Agent vẫn chạy bằng user `careerhub-monitor`, không được thêm vào nhóm Docker. Web không nhận Docker socket.
- Snapshot chỉ chứa tên/ID rút gọn, trạng thái, healthcheck và chỉ số tài nguyên; không gửi biến môi trường, lệnh khởi động, nhãn hoặc log container về Web.
- CPU Docker **100% tương đương một vCPU**, nên container có thể vượt 100%. RAM hiển thị bộ nhớ dùng / giới hạn Docker báo; nếu chưa đặt giới hạn riêng, giới hạn có thể bằng RAM mà Docker được dùng. RAM theo Docker CLI trên Linux có loại phần cache theo cách tính của CLI ([Docker stats](https://docs.docker.com/reference/cli/docker/container/stats/)).
- Mỗi mẫu gửi tối đa **32 container/VM**, sắp theo tên; nếu nhiều hơn sẽ ghi rõ số lượng bị giới hạn. Telegram hiện tối đa 8 container/máy và hướng dẫn xem thêm trên Web.
- Container thiếu healthcheck được ghi rõ; `running` không tự chứng minh ứng dụng bên trong khỏe. Số liệu VM cũ được đánh dấu, không trình bày như trạng thái hiện tại.
- CPU/RAM container phục vụ xem số liệu; cảnh báo tài nguyên VM vẫn giữ ngưỡng hiện có. Để tự gửi log INFO/WARN/ERROR của từng máy và xem trong bot, làm theo [TELEGRAM-MACHINE-LOGS.md](TELEGRAM-MACHINE-LOGS.md).

Không mở Docker API TCP ra mạng và không chép token Telegram hoặc `.env` vào snapshot. Chỉ người có quyền quản trị Web hoặc thành viên Telegram đã xác minh mới xem được số liệu qua các kênh tương ứng.

Mã có kiểm thử bộ đọc, dữ liệu lỗi/cũ, phân quyền và giao diện. Kết nối thật trên các VM của nhóm vẫn cần kiểm tra bằng các bước trên.
