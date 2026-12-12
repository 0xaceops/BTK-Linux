# VM5 — Sao lưu PostgreSQL sang máy riêng

**Mô hình chốt:** VM1 Web/monitor hub, VM2 Crawler, VM3 Database, VM4 AI, **VM5 Backup**. VM5 chỉ đọc PostgreSQL của VM3 và lưu bản sao trên ổ đĩa VM5. Web vẫn khởi động được khi VM5 hoặc AI tạm dừng.

VM5 **không** dùng profile `monitoring`/`node5` cũ (đó là Uptime Kuma). Giữ bot và monitor hub trên VM1, `MONITOR_IP=WEB_IP`. Không chuyển token bot, mật khẩu admin Web hoặc `.env` của VM3 sang VM5.

| Máy | IP hiện có | Người phụ trách |
| --- | --- | --- |
| VM1 Web/hub | `100.104.195.97` | Người 1 |
| VM2 Crawler | `100.116.234.103` | Người 2 |
| VM3 PostgreSQL/Redis | `100.113.160.26` | Người 3 |
| VM4 AI | `100.68.23.73` | Người 4 |
| VM5 Backup | Lấy bằng `tailscale ip -4` | Người 5 |

Chưa có IP VM5 vẫn chuẩn bị được cấu hình mẫu: VM5 chủ động kết nối VM3, không cần mở cổng nhận truy cập. Khi có IP, cho phép VM5 → VM3 TCP 5432 trong chính sách VPN/firewall. Agent VM5 cần VM1:8888.

## 1. Người 3 tạo tài khoản chỉ đọc trên VM3

Database phải đang chạy. Tại repo trên VM3:

```bash
cd ~/BTK-Linux
sudo docker compose -f docker-compose.cluster.yml --profile database \
  exec db psql -U careerhub -d careerhub
```

Trong psql, chạy **CREATE ROLE một lần**; nếu role đã tồn tại thì bỏ dòng CREATE và dùng `\password` để đặt lại khi cần:

```sql
CREATE ROLE careerhub_backup LOGIN;
GRANT CONNECT ON DATABASE careerhub TO careerhub_backup;
GRANT USAGE ON SCHEMA public TO careerhub_backup;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO careerhub_backup;
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO careerhub_backup;
ALTER DEFAULT PRIVILEGES FOR ROLE careerhub IN SCHEMA public
  GRANT SELECT ON TABLES TO careerhub_backup;
ALTER DEFAULT PRIVILEGES FOR ROLE careerhub IN SCHEMA public
  GRANT SELECT ON SEQUENCES TO careerhub_backup;
\password careerhub_backup
\q
```

Nhập mật khẩu riêng **ít nhất 24 ký tự** ở lời nhắc ẩn của `\password`. Người 3 gửi riêng mật khẩu của **careerhub_backup** cho Người 5; không gửi mật khẩu quản trị PostgreSQL hoặc SSH. Các câu GRANT có thể chạy lại khi xuất hiện bảng mới do chủ sở hữu khác tạo. Mặc định dự án tạo bảng dưới role `careerhub`; nếu đổi chủ sở hữu, chỉnh `FOR ROLE` tương ứng.

Tài khoản này đọc dữ liệu trong database để sao lưu, không được cấp quyền INSERT/UPDATE/DELETE. Dump không chứa các role/mật khẩu toàn cụm và không chứa tệp cấu hình máy hay model cache; các phần đó cần kế hoạch sao lưu riêng.

## 2. Người 5 chuẩn bị Ubuntu và lấy repo

Cài Tailscale theo [hướng dẫn Linux](https://tailscale.com/download/linux), đăng nhập mạng của nhóm, rồi:

```bash
sudo apt-get update
sudo apt-get install -y git python3 docker.io
sudo systemctl enable --now docker
sudo timedatectl set-timezone Asia/Ho_Chi_Minh
sudo timedatectl set-ntp true
tailscale ip -4
tailscale ping 100.113.160.26
git clone https://github.com/0xaceops/BTK-Linux.git
cd BTK-Linux
```

Nếu Docker đã cài từ nguồn chính thức, **không cài thêm docker.io**. Nếu repo đã có, chỉ `git status --short` rồi `git pull --ff-only origin main` khi không có sửa đổi cục bộ cần giữ. VM5 không cần cài Web, AI, Redis hay PostgreSQL server. Script dùng công cụ PostgreSQL 16 trong container chạy tạm, không publish cổng.

Nên cấp ổ đĩa đủ cho nhiều bản sao; khởi đầu khoảng 20–30 GiB rồi điều chỉnh theo kích thước dump thực tế. Script mặc định từ chối chạy khi trống dưới 2 GiB; cần còn đủ chỗ cho **toàn bộ bản mới** trước khi dọn bản cũ.

## 3. Cài script và sửa cấu hình riêng VM5

```bash
sudo bash deploy/install-vm5-backup.sh
sudo nano /etc/careerhub-backup/backup.json
```

Installer chỉ tạo cấu hình khi chưa có; cài lại không ghi đè cấu hình/mật khẩu. File mẫu gốc: [`cluster/backup.json.example`](cluster/backup.json.example).

| Trường | Ý nghĩa |
| --- | --- |
| `data_host` | IP PostgreSQL của VM3; đã điền `100.113.160.26` |
| `database`, `user` | `careerhub`, `careerhub_backup` |
| `backup_dir` | Thư mục **trên VM5**, mặc định `/var/backups/careerhub-vm5` |
| `retention_days` | Chỉ dọn bộ sao lưu hoàn chỉnh cũ hơn 14 ngày |
| `keep_min_backups` | Luôn giữ ít nhất 3 bộ hoàn chỉnh mới nhất |
| `min_free_mb` | Dừng trước khi tạo dump nếu không đủ mức trống tối thiểu |
| `timeout_seconds` | Giới hạn mỗi lệnh client, mặc định 900 giây |

Giữ các đường dẫn mặc định để dễ làm theo. Nếu thay `backup_dir`, chọn đường dẫn dưới `/var/backups/` hoặc `/srv/`, không có khoảng trắng; **chạy lại installer** để cập nhật quyền ghi của service. Giữ `client_image=postgres:16-alpine` tương ứng PostgreSQL 16 hiện có.

Nhập mật khẩu backup nhận riêng từ Người 3 (chương trình hỏi ẩn hai lần):

```bash
sudo python3 /opt/careerhub-backup/vm5_backup.py --configure-password
sudo python3 /opt/careerhub-backup/vm5_backup.py --check
```

Lệnh đầu tạo `/etc/careerhub-backup/pgpass`, quyền 600; không in mật khẩu, không đưa mật khẩu vào tham số tiến trình hoặc Git. Nếu đổi host/port/database/user trong JSON, chạy lại `--configure-password` để cập nhật dòng pgpass.

## 4. Chạy một lượt, rồi mới bật lịch tự động

```bash
sudo systemctl start careerhub-backup.service
sudo journalctl -u careerhub-backup.service -n 25 --no-pager
sudo python3 /opt/careerhub-backup/vm5_backup.py --status
sudo ls -lh /var/backups/careerhub-vm5
```

Chỉ khi có `Backup OK` và `status: complete`, bật lịch:

```bash
sudo systemctl enable --now careerhub-backup.timer
systemctl list-timers careerhub-backup.timer --all
```

Lịch mặc định: **quanh 03:00–03:06 giờ Việt Nam mỗi ngày**. `Persistent=true` chạy bù sau khi bật lại nếu bỏ lỡ lịch; cả VM3 và VM5 cần sẵn sàng. `active (waiting)` của timer, `inactive (dead)` của service oneshot sau khi thành công là bình thường. Khi lỗi, service thử lại sau 10 phút, giới hạn 3 lần khởi chạy trong một giờ. Nếu đã chạm giới hạn, sau khi VM3 bật dùng `sudo systemctl reset-failed careerhub-backup.service` rồi chạy lại service thủ công.

Muốn đổi giờ: `sudo systemctl edit careerhub-backup.timer`, nhập:

```ini
[Timer]
OnCalendar=
OnCalendar=*-*-* 21:00:00 Asia/Ho_Chi_Minh
```

Sau đó `sudo systemctl daemon-reload` và `sudo systemctl restart careerhub-backup.timer`. Muốn dừng lịch: `sudo systemctl disable --now careerhub-backup.timer`.

## 5. Mỗi bộ sao lưu có gì?

- `careerhub-<UTC>-<id>.dump`: bản sao PostgreSQL dạng custom, gồm JD, nguồn, audit log, lịch sử xu hướng, tin tức và các bảng khác mà tài khoản đọc được.
- Cùng tên thêm `.toc`: danh mục archive; `.sha256`: mã kiểm tra toàn tệp; `.json`: thời điểm, dung lượng, nguồn và mức kiểm tra.
- `last-run.json`: trạng thái lượt gần nhất, có thể là `failed` dù các bản thành công cũ vẫn còn.

Script dùng khóa chống chạy chồng. Bản mới được kiểm tra header, đọc TOC bằng `pg_restore --list`, yêu cầu có dữ liệu bảng `job_postings`/`audit_logs`, tính SHA-256 rồi mới hoàn tất bộ tệp. Khi lỗi không dọn bản cũ. Retention chỉ dọn bộ hoàn chỉnh do script quản lý, cùng nguồn/database; không dọn tệp lạ hoặc `.partial`.

**Kiểm tra archive chưa phải thử phục hồi đầy đủ.** Metadata ghi `full_restore_tested=false`. Mất điện có thể để lại tệp `.partial`; xem log và đối chiếu trước khi dọn thủ công. Volume database trên VM3 không bị script này xóa hoặc chỉnh sửa.

## 6. Kiểm tra và phục hồi thử trên VM5

Lấy tên một dump hoàn chỉnh từ bước 4, rồi thay đường dẫn ví dụ:

```bash
DUMP=/var/backups/careerhub-vm5/careerhub-TEN-THAT.dump
sudo python3 /opt/careerhub-backup/vm5_backup.py --verify "$DUMP"
```

Để thử phục hồi, tạo **container thử độc lập, không mạng và không publish cổng**:

```bash
sudo docker run -d --rm --name careerhub-restore-test --network none \
  -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16-alpine
sudo docker exec careerhub-restore-test pg_isready -h 127.0.0.1 -U postgres
```

Đợi `accepting connections` (chạy lại lệnh pg_isready sau vài giây nếu cần). Sau đó:

```bash
sudo sh -c 'docker exec -i careerhub-restore-test pg_restore \
  -U postgres -d postgres --no-owner --no-acl --exit-on-error < "$1"' _ "$DUMP"
sudo docker exec careerhub-restore-test psql -U postgres -d postgres \
  -c 'SELECT count(*) FROM job_postings; SELECT count(*) FROM audit_logs;'
```

Đối chiếu một số ID tin/log đã có trước lúc sao lưu. Nếu crawler tiếp tục ghi dữ liệu sau đó, tổng ở VM3 có thể lớn hơn bản sao; không yêu cầu bằng số hiện tại. Khi đã chụp minh chứng, dọn **đúng container thử**:

```bash
sudo docker rm -f careerhub-restore-test
```

Không chạy restore vào VM3 đang dùng, không thêm `--clean` vào database thật. Script hiện không tự restore hàng ngày; Người 5 phải thực hiện lần nghiệm thu riêng và ghi kết quả.

## 7. Hiển thị VM5 trên Web và Telegram

Trên **VM1**, chỉ khi chưa có ID vm5, đăng ký:

```bash
cd ~/BTK-Linux
sudo python3 deploy/register_vm.py --id vm5 --name 'VM5 - Backup' \
  --owner 'Nguoi 5' --role backup --hub http://100.104.195.97:8888
```

Gửi riêng `runtime/node-configs/vm5.json` cho Người 5 theo [AGENT-HANDOFF.md](AGENT-HANDOFF.md); không chia sẻ mật khẩu Ubuntu. Trên VM5, đặt file tại `$HOME/careerhub-node.json`, rồi:

```bash
sudo bash deploy/install-ubuntu-agent.sh "$HOME/careerhub-node.json"
sudo systemctl status careerhub-vm-agent --no-pager
```

Web/bot hiển thị tài nguyên và log máy theo agent hiện có. **Trạng thái bản sao mới nhất vẫn đọc bằng `--status`/journalctl**; bản cập nhật này chưa thêm dashboard hay thông báo Telegram riêng cho từng lượt backup. Container client chạy ngắn nên có thể không xuất hiện trong snapshot Docker giữa hai lần lấy mẫu.

## 8. Ảnh minh chứng của Người 5

1. `tailscale ip -4`, hostname và timer có lịch tiếp theo.
2. Log `Backup OK`, file dump/TOC/SHA256/JSON có dung lượng trên VM5.
3. `--status` và `--verify` thành công; che mọi mật khẩu/file pgpass.
4. Phục hồi vào container thử và truy vấn được JD/audit log; không dùng riêng ảnh tạo dump để kết luận đã phục hồi.
5. Thẻ **VM5 - Backup** trên Web sau khi agent gửi dữ liệu.

Khi cập nhật code: kiểm tra thay đổi cục bộ, `git pull --ff-only origin main`, rồi chạy lại installer. Nếu timer đã bật, cấu hình/lịch hiện có được giữ; kiểm tra lại `list-timers` và chạy thử một lượt sau cập nhật.

Tham khảo: [pg_dump PostgreSQL 16](https://www.postgresql.org/docs/16/app-pgdump.html), [password file](https://www.postgresql.org/docs/16/libpq-pgpass.html), [systemd timer](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html).
