# Một hệ thống chung trên 4–5 máy Ubuntu Server

**Mô hình hiện tại của nhóm:** VM5 là máy sao lưu, monitor hub vẫn ở VM1. VM5 làm theo [VM5-BACKUP.md](VM5-BACKUP.md), không dùng profile monitoring/node5 cũ. Bốn máy ứng dụng làm theo các bước bên dưới.

Mỗi máy clone **cùng repo**, tạo **`.env` riêng** và chỉ bật dịch vụ đúng vai trò. Web và crawler dùng **một PostgreSQL và một Redis chung**; Web gọi **một dịch vụ AI nội bộ** khi máy AI sẵn sàng. Nếu VM AI tạm dừng, Web vẫn chạy; so khớp CV tạm dùng đối chiếu từ khóa nội bộ. Compose chỉ điều khiển máy đang chạy lệnh, không tự triển khai sang các máy khác.

## 1. Chọn sơ đồ máy

| Máy | Vai trò | Cấu hình mẫu | Dịch vụ |
| --- | --- | --- | --- |
| VM1 | Web | `deploy/cluster/web.env.example` | Flask API + Nginx; giao diện, admin, log |
| VM2 | Crawler | `deploy/cluster/crawler.env.example` | Celery worker + **một** Celery Beat |
| VM3 | Database | `deploy/cluster/database.env.example` | PostgreSQL + Redis dùng chung |
| VM4 | AI | `deploy/cluster/ai.env.example` | MiniLM chạy CPU, API `/match` |
| VM5 mới | Backup | `deploy/cluster/backup.json.example` | pg_dump, kiểm tra archive, lịch systemd và phục hồi thử |

**Nếu có 4 VM:** đặt monitoring hub trên VM1, đặt `MONITOR_IP` bằng `WEB_IP`. VM1 dùng `web.env.example`; file này đã có biến để chạy hub. Cài agent trên cả 4 VM.

**Với VM5 Backup:** giữ monitoring hub trên VM1 và `MONITOR_IP=WEB_IP`; cài agent trên cả 5 VM. Cấu hình monitoring.env.example chỉ dành cho cách triển khai monitoring riêng cũ.

Số người không quyết định số VM. Các profile cũ `node1`…`node5` vẫn là bí danh của vai trò tương ứng.

## 2. Chuẩn bị kết nối

Các VM cần cùng LAN có định tuyến được hoặc cùng VPN riêng, chẳng hạn Tailscale. IP `100.64.0.11`…`.15` trong các file chỉ là **ví dụ**, không phải IP máy thật của nhóm. Ghi lại IP thật rồi thay thống nhất `WEB_IP`, `CRAWLER_IP`, `DATA_IP`, `AI_IP`, `MONITOR_IP` trong tất cả file `.env`. IP dùng để bind phải đang được gán trên đúng VM đó.

**Nếu chưa có IP máy AI:** để `AI_IP=` trống. Database/Crawler/Web khởi động được sau khi có cấu hình và phụ thuộc của từng vai trò; Web dùng đánh giá CV theo quy tắc khi AI chưa chạy. Khi bật VM4 thì điền IP thật và cập nhật dịch vụ liên quan. Không dùng IP minh họa thay cho máy AI chưa có.

| Đích | Cổng TCP | Máy cần truy cập |
| --- | --- | --- |
| Web | 8080 | Trình duyệt thành viên qua LAN/VPN |
| API Web | 8888 | Agent các VM, crawler và monitoring hub |
| PostgreSQL | 5432 | Web, Crawler và VM5 Backup |
| Redis | 6379 | Web và Crawler |
| AI | 8890 | Web |
| Uptime Kuma, tùy chọn | 3001 | Người quản trị qua LAN/VPN |

Các cổng chỉ bind vào IP LAN/VPN đã khai báo. Dùng chính sách VPN/firewall để giới hạn theo bảng; không forward database/Redis/AI ra Internet. Không chỉ dựa vào `ufw`: cổng Docker publish có thể đi qua quy tắc khác ([tài liệu Docker](https://docs.docker.com/engine/network/packet-filtering-firewalls/)). Nginx giữ kiểm tra phiên admin ở ứng dụng và loại `X-Admin-Key` do trình duyệt gửi qua proxy.

## 3. Lấy mã nguồn trên từng VM

Cài Git, Python 3 và Docker Engine kèm Compose plugin theo [hướng dẫn Ubuntu chính thức](https://docs.docker.com/engine/install/ubuntu/), rồi kiểm tra:

```bash
git --version
python3 --version
sudo docker version
sudo docker compose version
sudo git clone https://github.com/0xaceops/BTK-Linux.git /opt/careerhub
cd /opt/careerhub
```

Lần đầu clone repo mới. Nếu `/opt/careerhub` đã có mã nguồn, không clone đè; kiểm tra thay đổi của máy đó rồi cập nhật bằng Git.

Mỗi máy sao chép **đúng một** file mẫu, ví dụ VM1:

```bash
sudo cp deploy/cluster/web.env.example .env
sudo chmod 600 .env
sudo nano .env
```

VM2/VM3/VM4 lần lượt thay `web` bằng `crawler`/`database`/`ai` trong tên file. VM5 dùng JSON theo hướng dẫn riêng, không sao chép .env này. Điền IP thật và thay các giá trị `CHANGE_ME...` trước khi chạy.

Tạo từng giá trị bí mật bằng `openssl rand -hex 24`. Truyền các giá trị qua kênh riêng:

- `POSTGRES_PASSWORD`: giống nhau trên Web, Crawler và Database.
- `REDIS_PASSWORD`: giống nhau trên Web, Crawler và Database.
- `ADMIN_API_KEY`: giống nhau trên Web và Monitoring; đây là mật khẩu đăng nhập `admin` của cụm mới.
- `SECRET_KEY`: tạo riêng cho Web để ký phiên đăng nhập.
- AI không cần mật khẩu database hay mật khẩu admin.

Dùng mật khẩu riêng cho từng mục. Không commit `.env`, token Telegram hay file khóa agent. Không sao chép `.env` Windows hiện tại: nó có cổng/model path dành riêng máy thử nghiệm.

`PUBLIC_HTTPS=0` dùng khi trình duyệt truy cập HTTP qua LAN/VPN riêng. Chỉ đổi thành `1` khi đã cấu hình điểm truy cập HTTPS thật. Không dùng mật khẩu admin đang chạy trên Windows làm mật khẩu mặc định của repo.

## 4. Khởi động theo thứ tự

Trong `/opt/careerhub` trên **đúng máy**, chạy:

```bash
# 1. VM3: khởi động trước
sudo bash deploy/start-cluster.sh database

# 2. VM4: mô hình AI tải lần đầu có thể mất thời gian
sudo bash deploy/start-cluster.sh ai

# 3. VM1: sau khi Database/Redis đã mở cổng; AI có thể bật sau
sudo bash deploy/start-cluster.sh web

# 4. VM2: sau khi Database hoạt động; script tự khởi tạo schema/nguồn
sudo bash deploy/start-cluster.sh crawler

# 5. Trên VM5: cài riêng theo VM5-BACKUP.md
sudo bash deploy/install-vm5-backup.sh
```

Không chạy cả khối lệnh trên một VM. Script kiểm tra cấu hình, IP thuộc máy hiện tại và các cổng phụ thuộc; nó không in mật khẩu. Script cũng chuẩn bị quyền ghi cho reports/scheduler trước khi bật dịch vụ. Sau lần build đầu, có thể thêm `--no-build` để dùng image có sẵn. Chỉ có **một scheduler/Beat** trong toàn cụm.

Mở `http://IP_WEB_THAT:8080`, trang quản trị ở `/admin`, log ở `/admin/logs`. Tài khoản `admin`, mật khẩu bằng `ADMIN_API_KEY` trong `.env` của Web. Không mở firewall cho IP minh họa chưa thay.

## 5. Kiểm tra kết nối và dữ liệu

Trên VM1:

```bash
curl --fail http://127.0.0.1:8888/health
sudo docker compose -f docker-compose.cluster.yml --profile web ps
sudo docker compose -f docker-compose.cluster.yml logs --tail 40 gateway
```

Trên VM2:

```bash
sudo docker compose -f docker-compose.cluster.yml exec -T crawler celery -A backend.tasks.celery_app inspect ping
sudo docker compose -f docker-compose.cluster.yml logs --tail 40 crawler scheduler
```

Trên VM3 kiểm tra `db` và `redis` báo healthy. Trên VM4, `curl --fail http://IP_AI_THAT:8890/health` chỉ xác nhận API đã lên; thử một CV mẫu trên Web để xác nhận `local_embedding` thực sự hoạt động. Nếu engine là `lexical`, xem log AI và cache mô hình; không giới thiệu kết quả đó là embedding đã nạp thành công.

Git chuyển mã nguồn và cấu hình mẫu, **không chuyển dữ liệu PostgreSQL** từ Windows. Cụm mới có thể bắt đầu với nguồn đã seed và kích hoạt crawl trong admin. Nếu muốn giữ dữ liệu cũ, chuyển bản backup database qua kênh riêng và phục hồi có kiểm soát trên VM3 trước khi cho Web/Crawler ghi vào DB. Không đưa backup vào Git. Không bật dữ liệu demo để làm giả số liệu thị trường.

## 6. Đo tài nguyên thật của từng VM

Trên VM1, đăng ký từng máy theo [hướng dẫn agent](UBUNTU-MONITORING.md), ví dụ:

```bash
sudo python3 deploy/register_vm.py --id vm1 --name "Ubuntu Web" --owner "Thanh vien 1" --role web --hub http://IP_WEB_THAT:8888
```

Chuyển đúng file `runtime/node-configs/vm1.json` qua kênh riêng đến VM1; lặp lại với ID khác cho từng máy. Mỗi máy chỉ nhận khóa của mình, không nhận toàn bộ registry cấu hình bí mật.

Trên mỗi VM, chạy installer bằng đường dẫn config của chính máy đó:

```bash
sudo bash deploy/install-ubuntu-agent.sh /duong/dan/config-cua-may-nay.json
sudo systemctl status careerhub-vm-agent --no-pager
```

Agent chạy trong Ubuntu của VM, ngoài Docker. Kiểm tra đồng hồ hệ thống đã đồng bộ; mẫu lệch quá 120 giây bị từ chối. Trang admin trên Web nhận số liệu qua Redis từ các agent.

Installer mới cũng cài bộ đọc Docker riêng trên từng VM. Mỗi thẻ máy có danh sách container, healthcheck, CPU và RAM; xem [cách kiểm tra/cập nhật giám sát Docker](DOCKER-MONITORING.md). Máy đã cài agent bản cũ cần pull mã và chạy lại installer bằng `/etc/careerhub-monitor/node.json` như hướng dẫn đó.

## 7. Telegram và monitoring hub

Chọn **một** máy làm hub: VM5 khi có 5 máy, hoặc VM1 khi có 4 máy. Đặt checkout ở `/opt/careerhub`, `.env` có `MONITOR_MODE=cluster`, `CAREERHUB_API=http://IP_WEB_THAT:8888` và đúng `ADMIN_API_KEY`.

Khi thật sự chuyển bot từ Windows sang Ubuntu, dừng `deploy/Stop-Monitor.ps1` trên Windows trước. Chuyển riêng `runtime/telegram-monitor.json`, `runtime/telegram-channel.json` và `runtime/telegram-bot-state.json` tới thư mục runtime của **máy hub**. Không bật hai tiến trình polling cùng bot; không chia token cho các VM còn lại.

Sau khi các dịch vụ và agent đã sẵn sàng, trên hub:

```bash
sudo bash deploy/install-monitor-hub.sh
sudo systemctl status careerhub-monitor-hub --no-pager
```

Uptime Kuma ở `http://IP_MONITOR_THAT:3001` là tùy chọn, phải tự tạo tài khoản quản trị và khai báo monitor. Nó không thay thế agent CPU/RAM/ổ đĩa của dự án.

## 8. Cập nhật sau này

Mỗi VM giữ `.env` và dữ liệu runtime riêng; cập nhật cùng commit mã nguồn rồi build lại đúng vai trò trên máy đó. Thống nhất thời điểm triển khai; backup database trước thay đổi schema. Không chạy `docker compose down -v` vì tùy chọn đó xóa volume dữ liệu.

Đây là bộ cấu hình đã kiểm tra cú pháp và chọn dịch vụ theo profile. Chưa xác nhận hoạt động đa máy thật cho đến khi nhóm điền IP, cấu hình mạng và chạy các bước kiểm tra trên các Ubuntu của nhóm.
