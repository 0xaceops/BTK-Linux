# Hướng dẫn triển khai và phân công nhóm 4 người

**Nhóm đã thêm người thứ 5:** giữ bốn vai trò dưới đây, thêm [VM5 sao lưu](deploy/VM5-BACKUP.md) theo [hướng dẫn nhóm 5 người](HUONG-DAN-NHOM-5-NGUOI.md). Monitor hub vẫn ở VM1, không chuyển sang VM5.

**Mục tiêu:** 4 Ubuntu Server cùng chạy một hệ thống CareerHub. Mỗi người clone cùng repo nhưng chỉ chạy vai trò của máy mình. Thay “Người 1–4” bằng tên thành viên khi nhóm thống nhất.

| Thành viên | Máy phụ trách | File cấu hình mẫu | Phần phát triển tiếp |
| --- | --- | --- | --- |
| Người 1 | Web + giám sát | `deploy/cluster/web.env.example` | Giao diện, API, phân quyền, tích hợp |
| Người 2 | Crawler | `deploy/cluster/crawler.env.example` | Nguồn tuyển dụng và chất lượng dữ liệu |
| Người 3 | PostgreSQL + Redis | `deploy/cluster/database.env.example` | Database, mạng, backup/restore |
| Người 4 | AI local | `deploy/cluster/ai.env.example` | So khớp CV và đánh giá độ phù hợp |

## 1. Cả nhóm chuẩn bị mạng và lấy mã nguồn

- Các VM cần kết nối được qua LAN hoặc cùng VPN. Nếu mỗi người ở một nhà, dùng một mạng Tailscale chung; người tạo mạng mời các bạn vào, mỗi bạn dùng tài khoản riêng.
- Cài VPN **trong Ubuntu VM**. Máy tính mở trình duyệt cũng phải truy cập được mạng đó.
- Cả 4 VM phải có Git, Python 3, Docker Engine và Docker Compose plugin. Nếu thiếu Docker, cài theo [hướng dẫn Ubuntu của Docker](https://docs.docker.com/engine/install/ubuntu/).

Trên **mỗi VM**, chạy:

```bash
sudo apt update
sudo apt install -y git python3 python3-venv curl openssl nano openssh-server
sudo systemctl enable --now ssh
sudo systemctl enable --now docker
sudo docker compose version
sudo timedatectl set-timezone Asia/Ho_Chi_Minh
sudo timedatectl set-ntp true
```

Nếu dùng Tailscale, thực hiện theo [hướng dẫn cài](https://tailscale.com/download/linux), rồi lấy IP:

```bash
sudo tailscale up
tailscale ip -4
tailscale status
```

Ghi lại **IP thật** của 4 VM. Các giá trị dưới đây chỉ minh họa, không được giữ nguyên nếu khác IP máy mình:

```dotenv
WEB_IP=100.64.0.11
CRAWLER_IP=100.64.0.12
DATA_IP=100.64.0.13
AI_IP=100.64.0.14
MONITOR_IP=100.64.0.11
```

Cả bốn file `.env` phải điền cùng bảng IP. Với 4 máy, `MONITOR_IP` bằng `WEB_IP`.

Nếu đã có IP Web/Crawler/Database nhưng chưa có IP AI, đặt `AI_IP=` trống. Database, Crawler và Web vẫn khởi động được; Web dùng đánh giá CV theo quy tắc khi model chưa sẵn sàng. Khi bật VM4, điền IP AI thật vào cấu hình liên quan; không dùng IP mẫu để giả lập kết nối.

Cho phép các kết nối cần thiết trong LAN/VPN:

| Đích | Cổng TCP | Máy được kết nối |
| --- | --- | --- |
| Web | 8080 | Trình duyệt của nhóm |
| API Web | 8888 | Crawler và agent giám sát các VM |
| Database | 5432, 6379 | Web và Crawler |
| AI | 8890 | Web |

Giới hạn truy cập bằng chính sách VPN/firewall. Cổng Docker publish có thể đi qua quy tắc UFW thông thường; xem [lưu ý Docker](https://docs.docker.com/engine/network/packet-filtering-firewalls/).

Sau đó **mỗi VM clone một lần**:

```bash
sudo git clone https://github.com/0xaceops/BTK-Linux.git /opt/careerhub
cd /opt/careerhub
```

Nếu đã có repo thì không clone đè. Nếu đã có `.env` riêng thì mở sửa, không sao chép mẫu đè lên cấu hình đã điền.

## 2. Người 3 chạy Database trước

```bash
cd /opt/careerhub
sudo cp deploy/cluster/database.env.example .env
sudo chmod 600 .env
openssl rand -hex 24
openssl rand -hex 24
sudo nano .env
```

Trong `.env`:

1. Thay năm IP bằng bảng IP thật.
2. Điền chuỗi ngẫu nhiên thứ nhất vào `POSTGRES_PASSWORD`, chuỗi thứ hai vào `REDIS_PASSWORD`.
3. Chuyển riêng hai giá trị này cho Người 1 và Người 2 để điền giống nhau. Không gửi lên issue/PR hoặc commit vào Git.

```bash
sudo bash deploy/start-cluster.sh database
sudo docker compose -f docker-compose.cluster.yml --profile database ps
```

**Đạt:** `db` và `redis` báo `healthy`.

## 3. Người 4 chạy AI

```bash
cd /opt/careerhub
sudo cp deploy/cluster/ai.env.example .env
sudo chmod 600 .env
sudo nano .env
```

Thay năm IP. Giữ `AI_MODEL` mặc định; không cần mật khẩu Database/admin.

```bash
sudo bash deploy/start-cluster.sh ai
sudo docker compose -f docker-compose.cluster.yml logs --tail 40 ai
```

**Đạt:** API AI phản hồi tại `http://IP_AI_THAT:8890/health`. Lần đầu build/tải model cần Internet và có thể mất thời gian. Sau khi có job, thử CV trên Web để xác nhận engine `local_embedding`; chỉ `/health` chưa chứng minh model đã nạp.

## 4. Người 1 chạy Web

Sau khi Database và AI đã mở cổng:

```bash
cd /opt/careerhub
sudo cp deploy/cluster/web.env.example .env
sudo chmod 600 .env
openssl rand -hex 24
openssl rand -hex 24
sudo nano .env
```

Điền các mục sau:

| Biến | Giá trị |
| --- | --- |
| Năm biến IP | Bảng IP thật; `MONITOR_IP` bằng `WEB_IP` |
| `POSTGRES_PASSWORD`, `REDIS_PASSWORD` | Hai mật khẩu nhận từ Người 3 |
| `ADMIN_API_KEY` | Chuỗi mới thứ nhất, dùng làm mật khẩu admin |
| `SECRET_KEY` | Chuỗi mới thứ hai, dùng ký phiên đăng nhập |
| `CAREERHUB_API` | `http://IP_WEB_THAT:8888`, thay bằng IP dạng số |
| `MONITOR_MODE` | Giữ `cluster` |
| `PUBLIC_HTTPS` | Giữ `0` khi dùng HTTP qua LAN/VPN |

```bash
sudo bash deploy/start-cluster.sh web
curl --fail http://127.0.0.1:8888/health
```

**Đạt:** mở được `http://IP_WEB_THAT:8080`. Trang quản trị là `/admin`, nhật ký là `/admin/logs`. Tài khoản `admin`, mật khẩu bằng `ADMIN_API_KEY` vừa đặt.

## 5. Người 2 chạy Crawler cuối cùng

Sau khi Database đã chạy (script Crawler mới tự khởi tạo bảng và nguồn nếu Web chưa chạy):

```bash
cd /opt/careerhub
sudo cp deploy/cluster/crawler.env.example .env
sudo chmod 600 .env
sudo nano .env
```

Thay năm IP; điền `POSTGRES_PASSWORD` và `REDIS_PASSWORD` nhận từ Người 3. Giữ giới hạn crawl mặc định lúc thử kết nối.

```bash
sudo bash deploy/start-cluster.sh crawler
sudo docker compose -f docker-compose.cluster.yml exec -T crawler celery -A backend.tasks.celery_app inspect ping
sudo docker compose -f docker-compose.cluster.yml logs --tail 40 crawler scheduler
```

**Đạt:** worker trả `pong`. Người 1 vào admin kích hoạt crawl; job lấy từ VM2 phải xuất hiện trên Web VM1.

**Chỉ VM2 chạy Scheduler/Beat.** Git không chuyển dữ liệu job từ Windows; database mới cần crawl hoặc phục hồi backup riêng.

## 6. Cả nhóm kiểm tra tích hợp và giám sát

- [ ] Web mở được từ máy của các thành viên.
- [ ] Job crawl thật xuất hiện, JD chia đúng mục, ngày đăng là ngày nguồn và dưới 30 ngày.
- [ ] Chưa đăng nhập không đọc được log quản trị.
- [ ] Phân tích CV gọi AI trên VM4 và hiển thị đúng engine.
- [ ] Cài agent trên cả 4 VM; admin thấy CPU/RAM/ổ đĩa riêng của từng Ubuntu.
- [ ] Trong từng VM, xem đúng danh sách container Docker, trạng thái, healthcheck, CPU và RAM; không lẫn với danh sách máy Windows/hub.
- [ ] Thử khởi động lại từng VM và kiểm tra dịch vụ hoạt động lại.

Người 1 đăng ký agent trên Web và chuyển đúng file khóa cho từng máy theo [hướng dẫn giám sát](deploy/UBUNTU-MONITORING.md). Mỗi bạn cài agent trên chính VM mình, ngoài Docker.

Để không phải chia sẻ mật khẩu Ubuntu, dùng [quy trình gửi riêng file agent](deploy/AGENT-HANDOFF.md): Người 1 chỉ gửi `vm2.json`/`vm3.json`/`vm4.json` cho đúng người nhận; mỗi người tự nhập mật khẩu của mình khi cài. Tài liệu này cũng có bước chuyển sang máy AI mới.

Installer mới cài luôn bộ đọc Docker. Nếu đã cài agent bản cũ, cả nhóm cập nhật theo [hướng dẫn giám sát container từng VM](deploy/DOCKER-MONITORING.md); Người 1 cập nhật Web trước, sau đó mỗi bạn chạy lại installer với khóa đang có. Không cần tạo khóa mới hoặc thêm agent vào nhóm Docker.

Telegram hub đặt trên VM1. Trước khi chuyển bot từ Windows, dừng bộ giám sát Windows và chuyển cấu hình riêng theo [hướng dẫn Telegram](deploy/UBUNTU-CLUSTER.md#7-telegram-và-monitoring-hub). Chỉ một hub chạy bot; các VM khác không cần token Telegram.

Nếu không chạy được, xem log trên máy bị lỗi:

```bash
cd /opt/careerhub
sudo docker compose -f docker-compose.cluster.yml logs --tail 80
```

Lỗi preflight thường cần kiểm tra lại IP, mật khẩu, VPN/firewall hoặc máy phụ thuộc chưa lên. Không chạy tất cả vai trò trên một VM và không dùng `docker compose up -d` mặc định cho cụm này.

## 7. Phân công xây dựng tiếp

Đây là việc **cần làm và kiểm chứng tiếp**, chưa phải chức năng đã hoàn thành.

| Người | Việc cụ thể | Sản phẩm phải bàn giao |
| --- | --- | --- |
| 1 — Web/API | Hoàn thiện giao diện tìm việc, JD và kết quả CV trên điện thoại; kiểm tra quyền admin; hoàn thiện trạng thái giám sát bốn VM; ghép và thử luồng toàn hệ thống | PR giao diện/API; kết quả kiểm tra phân quyền; video tìm việc → xem JD → CV → giám sát |
| 2 — Crawler | Bổ sung nguồn Việt Nam theo ngành/tỉnh còn thiếu; sửa adapter JD/ngày đăng; phân biệt nguồn bị chặn với hết hạn; cải thiện chống trùng theo công ty, vị trí và địa điểm | PR crawler; bảng nguồn đọc được/chưa đọc được; kiểm tra mẫu ít nhất 30 tin đa nguồn, ghi số lỗi và ví dụ |
| 3 — Database/vận hành | Kiểm tra kết nối và quyền truy cập PostgreSQL/Redis; quản lý thay đổi schema có phiên bản; tạo backup và thử restore vào DB thử nghiệm; kiểm tra reboot, dung lượng và giới hạn log | Sơ đồ dữ liệu/mạng; quy trình backup/restore có minh chứng; kết quả thử phục hồi và khởi động lại |
| 4 — AI | Cải thiện cách chọn việc thay cho giới hạn chỉ xét 200 tin mới; mở rộng nhận diện kỹ năng; kiểm tra gợi ý đúng ngành; đo thời gian và tài nguyên | PR AI; bộ CV/JD có nhãn không chứa thông tin cá nhân thật; bảng đánh giá top 3 trước/sau và CPU/RAM/thời gian |

Gợi ý nơi sửa: Người 1 ở `templates/`, `static/`, các route liên quan trong `app.py`; Người 2 ở các module crawler/nguồn/ngày/JD trong `backend/`; Người 3 ở phần database, `deploy/` và Compose; Người 4 ở `backend/ai_engine.py`, `backend/ai_server.py` và luồng match CV. Nếu cùng sửa `app.py` hoặc Compose, báo nhau trước khi ghép PR.

Mỗi người viết phần báo cáo của mình: đã làm gì, cách chạy, kết quả kiểm tra, hạn chế. Mẫu 30 tin chỉ dùng kiểm tra chất lượng, không chứng minh đại diện thị trường. Phân tích tăng/giảm cần lịch sử thật ít nhất 30 ngày với phương pháp ổn định; nếu chưa đủ thì ghi rõ chưa đủ dữ liệu.

## 8. Cách làm việc chung trên GitHub

1. Mỗi người tạo nhánh riêng: `feat/web-admin`, `feat/crawler-quality`, `feat/database-ops`, `feat/ai-matching`.
2. Tạo issue cho từng việc, ghi người phụ trách và điều kiện hoàn thành. Chọn ngày bàn giao trong buổi họp nhóm.
3. Hoàn thành một việc → kiểm thử → push nhánh → tạo PR vào `main`. Ít nhất một bạn khác xem trước khi merge.
4. Phát triển trong bản clone thuộc tài khoản cá nhân, tách khỏi `/opt/careerhub` đang triển khai. Không sửa trực tiếp trên máy chạy rồi quên đưa mã lên repo.
5. Sau khi merge, cập nhật cùng phiên bản trên cả 4 VM. Backup trước thay đổi schema; mỗi máy chỉ build lại đúng vai trò.

Ví dụ cập nhật **riêng VM2**, sau khi chắc chắn không có thay đổi local chưa xử lý:

```bash
cd /opt/careerhub
sudo git pull --ff-only origin main
sudo bash deploy/start-cluster.sh crawler
```

Trên VM1/VM3/VM4 thay `crawler` lần lượt bằng `web`/`database`/`ai`. Với phần thay đổi schema cần thống nhất thời điểm triển khai giữa các máy.

**Ba mốc chung:** (1) bốn máy kết nối và chạy được luồng thật; (2) hoàn thành PR của từng người; (3) kiểm tra tích hợp, phục hồi, báo cáo và video. Chưa đánh dấu hoàn thành trước khi có minh chứng.

Không commit `.env`, token, file khóa agent hoặc backup. Không dùng `docker compose down -v` khi cần giữ database. Hướng dẫn cấu hình chi tiết nằm trong [UBUNTU-CLUSTER.md](deploy/UBUNTU-CLUSTER.md).
