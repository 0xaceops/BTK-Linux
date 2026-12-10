# Cập nhật nguồn quốc tế, bot và dữ liệu cũ

Hướng dẫn riêng: [Nhiệt độ và log từng máy](MACHINE-MONITORING.md) · [Khôi phục lịch sử Windows vào Ubuntu](RESTORE-HISTORY.md).

Mỗi người chạy Git bằng tài khoản Ubuntu của mình, không thêm `sudo`. Giữ nguyên `.env` của mỗi máy. Nếu `git status` có công việc chưa lưu thì giữ lại và xử lý trước khi pull.

## Máy 1 Web

```bash
cd ~/BTK-Linux
git status --short
git pull --ff-only origin main
sudo bash deploy/build-from-installed.sh web
sudo bash deploy/start-cluster.sh web --no-build
```

Build dùng image đã cài, chỉ tải các thư viện thiếu/không đáp ứng requirements. Image gốc được giữ lại; chỉ gán tag mới sau khi build và `pip check` thành công. Web đang chạy tiếp tục phục vụ trong lúc build. Máy mới chưa có container/image phải dùng lệnh build thông thường `sudo bash deploy/start-cluster.sh web`.

## Máy 2 Crawler

Phải cập nhật máy này vì worker mới là nơi đọc nguồn.

```bash
cd ~/BTK-Linux
git status --short
git pull --ff-only origin main
sudo bash deploy/build-from-installed.sh crawler
sudo bash deploy/start-cluster.sh crawler --no-build
```

Seed thêm các nguồn dưới đây nếu chưa có; giữ nguyên nguồn đã tạm dừng. Mở `/admin/sources`, bật nguồn muốn dùng, bấm kiểm tra lại/chạy crawl.

| Nguồn | API/RSS chính thức |
| --- | --- |
| Remotive | https://remotive.com/api/remote-jobs |
| Remote OK | https://remoteok.com/api |
| Arbeitnow | https://www.arbeitnow.com/api/job-board-api |
| Jobicy | https://jobicy.com/api/jobs?count=50 |
| We Work Remotely | https://weworkremotely.com/remote-jobs.rss |
| Braintrust | https://app.usebraintrust.com/jobs |

Viettel dùng đúng trang https://tuyendung.viettel.vn/recruitment-information/search. Tin mẫu đầu danh sách ngày 10/11/2026 đã đủ 30 ngày tại ngày kiểm tra 10/12/2026 nên bị loại dù hạn tuyển còn. Braintrust nhập thử thêm 3 tin: chỉ lấy ngày từ dữ liệu của chính JD, hoặc nhãn giờ/phút đăng cộng với HTTP Date của nguồn khi xác định được một ngày UTC+7 duy nhất; không dùng ngày máy crawl và không lấy ngày của các tin gợi ý bên cạnh.

Shopee https://careers.shopee.vn/jobs cũng được thêm nhưng mặc định tạm dừng. Đã kiểm tra trang và API công khai `https://ats.workatsea.com/ats/api/v1/user/job/list/?limit=50&offset=0`, cùng API chi tiết được trang chính thức gọi: có JD và yêu cầu nhưng schema được kiểm tra không có ngày đăng gốc. Không nhập các tin này vào bộ dữ liệu dưới 30 ngày. Bấm kiểm tra sau khi chủ nguồn cung cấp ngày hoặc adapter được cập nhật; không lấy số thứ tự job/ngày crawl để giả định tin mới.

Giữ ngày đăng gốc dưới 30 ngày, JD đầy đủ, link đã kiểm tra và hạn mức theo nguồn/doanh nghiệp. Jobicy phân trang bằng cursor, các nguồn khác đọc một feed có giới hạn. Lịch crawl 6 giờ/lần; tránh bấm liên tục khi bị 429. Không thay tin bị chặn bằng nội dung giả. Quốc gia/khu vực hạn chế được giữ nguyên; Remote không có nghĩa ứng viên Việt Nam luôn được nhận. Dữ liệu quốc tế không gộp vào mẫu thị trường Việt Nam.

Kiểm tra trực tiếp 10/12/2026: đồng bộ thử 3 tin/nguồn vào DB kiểm tra riêng (15 tin quốc tế); FPT đồng bộ thử 3 tin. Đây không phải dữ liệu đã nhập vào cụm của nhóm. Himalayas đọc được API nhưng một JD mẫu trả 403 nên chưa thêm mặc định. The Muse API thử trả 404 nên không thêm.

Facebook/TopCV cần quyền truy cập và LinkedIn trả 429 vẫn ghi trạng thái thật. Viettel chuẩn hóa trang chủ chính thức và bỏ liên kết sự kiện/trang phụ khi đọc tin; nếu toàn bộ tin quá cũ thì ghi chưa có tin dưới 30 ngày.

## Bot giám sát trên máy 1

`Unit careerhub-monitor-hub could not be found` nghĩa là chưa cài dịch vụ bot. Sau khi pull code mới:

```bash
cd ~/BTK-Linux
sudo bash deploy/install-monitor-hub.sh
```

Installer chạy được từ `~/BTK-Linux`, đặt chương trình tại `/opt/careerhub`, dùng user hệ thống `careerhub-monitor` và tự chạy khi bật Ubuntu. Chỉ chép các biến giám sát cần thiết sang `.env` của hub, không chép mật khẩu PostgreSQL/Redis. File Telegram có sẵn chỉ được chép nếu đích chưa có. Chạy lại installer khi đổi khóa admin Web để đồng bộ khóa API.

Nếu chưa có cấu hình bot, ghép nối riêng trong terminal:

```bash
sudo -u careerhub-monitor /opt/careerhub/.venv-monitor/bin/python \
  /opt/careerhub/deploy/host_monitor.py --configure-telegram
```

Nhập token (ẩn ký tự), mở link ghép nối, bấm Start rồi quay lại nhấn Enter. Không gửi token vào chat/Git. Chỉ một máy chạy polling cùng bot: dừng bộ giám sát Windows cũ trước khi chuyển sang Ubuntu. Bot CV dùng token riêng.

Nếu hub cùng máy Web, thêm/sửa `.env` Web:

```ini
HOST_METRICS_DIR=/opt/careerhub/runtime/monitoring
```

Sau đó:

```bash
sudo bash deploy/start-cluster.sh web --no-build
sudo systemctl restart careerhub-monitor-hub
sudo systemctl status careerhub-monitor-hub --no-pager
```

Trong Telegram gửi `/start`. Nối lại kênh nếu cần: chủ bot và bot là admin kênh Private; chuyển tiếp một bài từ kênh vào bot rồi xác nhận.

Chẩn đoán không in token, không lấy update hoặc gửi tin:

```bash
sudo -u careerhub-monitor /opt/careerhub/.venv-monitor/bin/python \
  /opt/careerhub/deploy/check-monitor-bot.py
sudo journalctl -u careerhub-monitor-hub -n 40 --no-pager
```

`configured: false`: thiếu cấu hình. `token_valid: false`: kiểm tra đúng token bot. `webhook_active: true`: cần thống nhất webhook/polling. `poll_error_code: 409`: kiểm tra polling trùng hoặc webhook.

## Kiểm tra dữ liệu/log thật

Trang việc làm chỉ hiển thị tin còn hoạt động, không bị gắn cờ và ngày đăng gốc dưới 30 ngày. Số hiển thị có thể giảm theo thời gian; không đồng nghĩa tổng bản ghi đã bị xóa. Audit log lưu trong PostgreSQL, không nằm trong Git/Redis. Trang log mặc định 3 ngày, hiện số log và số ngày có sự kiện trong toàn kho. Chọn khoảng thời gian khác sẽ xóa ô ngày cụ thể cũ.

Khi chưa có mốc tăng/giảm 30 ngày, các thẻ thị trường hiển thị ngành nhiều tin nhất, số tin an toàn thông tin, tỷ lệ remote và số doanh nghiệp của mẫu hiện tại. Không gắn nhãn tăng trưởng cho các số đếm này. Tăng/giảm chỉ tính khi đủ lịch sử cùng phạm vi và có mốc đúng 30 ngày trước, không lấy mốc cũ hơn tùy ý. Lịch sử hiện lưu riêng Việt Nam; thị trường quốc tế/toàn bộ chỉ hiển thị thống kê hiện tại. Thêm tin hôm nay không tạo ra lịch sử của tháng trước.

Sau khi cập nhật image, chạy trên máy 1:

```bash
cd ~/BTK-Linux
sudo docker compose --env-file .env -f docker-compose.cluster.yml \
  --profile web exec -T gateway python -m backend.data_audit
```

`jobs.stored` là tổng tin, `public_under_30_days` là số hiển thị. `logs.days` là số log theo ngày UTC+7, `distinct_days` là số ngày có sự kiện thật, `has_all_last_3_days` kiểm tra đủ cả ba ngày gần nhất. Lệnh chỉ đọc, không tạo schema/log và không in mật khẩu.

Clone GitHub không chuyển PostgreSQL Windows sang Ubuntu. Nếu chưa chuyển backup, DB mới chỉ có lịch sử của nó. Kiểm tra đúng host/database/volume/project. Volume PostgreSQL được giữ qua reboot/build; không chạy `down -v`, `docker volume prune` hay reset Docker khi tìm dữ liệu cũ.

## Sao lưu trên máy 3 Database

Máy 3 pull code mới (không cần build Database), rồi:

```bash
cd ~/BTK-Linux
sudo bash deploy/backup-database.sh
```

Dump đầy đủ nằm tại `/var/backups/careerhub`, bao gồm `audit_logs`; được kiểm tra danh mục archive và tạo SHA-256. File chưa hoàn tất giữ đuôi `.partial`. Không tự xóa backup/log. Chép dump sang máy khác qua kênh riêng; không đưa lên GitHub. Chạy trước khi di chuyển/sửa schema và sau mỗi ngày làm việc.

Phục hồi lịch sử Windows: sao lưu cả hai DB, kiểm tra dump cũ trong DB thử riêng, đối chiếu rồi mới gộp để không ghi đè dữ liệu mới. JSON sửa JD thường không chứa audit log và không thay thế backup DB. Không nhập demo hoặc đổi ngày log để đủ ba ngày. Nếu kho cũ không còn, ghi nhận khoảng thiếu và tiếp tục ghi sự kiện thật.

Đã tìm lại dump PostgreSQL Windows có 2.393 tin và 3.948 log ở 12 ngày thật, đã kiểm tra phục hồi/gộp trong DB riêng. Xem [RESTORE-HISTORY.md](RESTORE-HISTORY.md) để người quản lý máy 3 nhận file riêng và cả nhóm gộp an toàn; chưa tự chuyển dữ liệu sang Ubuntu.
