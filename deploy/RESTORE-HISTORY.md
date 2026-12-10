# Lấy lại dữ liệu Windows, giữ nguyên dữ liệu Ubuntu

Đã tìm được PostgreSQL cũ trên Windows và tạo dump ngày 10/12/2026: **2.393 tin, 3.948 log, 254 snapshot thị trường**. Log thật nằm ở 12 ngày từ 24/11 đến 10/12; không có nghĩa đủ ba ngày liên tiếp gần nhất. Đã phục hồi vào DB thử và kiểm tra gộp hai lần: lần hai không thêm bản ghi trùng.

File trên Windows: `D:\VKU\Linux\backups\careerhub-windows-postgresql-20261210T153041563637Z.dump`.

SHA-256:
```text
ad33ef66b8461c2d083e2f64413b8916fb1b6307688b1b46a82a6f0f2898e135
```

Dump chứa dữ liệu riêng của hệ thống. Gửi riêng cho người quản lý máy 3; không commit lên GitHub và không cần chia sẻ mật khẩu Ubuntu. Người máy 3 tự tải file về `$HOME/careerhub-windows.dump`.

## 1. Máy 3: sao lưu DB đang chạy

```bash
cd ~/BTK-Linux
git status --short
git pull --ff-only origin main
sudo bash deploy/backup-database.sh
sha256sum "$HOME/careerhub-windows.dump"
```

Đối chiếu đúng SHA-256 ở trên rồi tiếp tục. Không chạy `down -v` hoặc phục hồi đè vào database `careerhub`.

## 2. Máy 3: phục hồi vào DB riêng

```bash
sudo docker compose --env-file .env -f docker-compose.cluster.yml \
  --profile database exec -T db createdb -U careerhub careerhub_recovery_windows_20261210

sudo docker compose --env-file .env -f docker-compose.cluster.yml \
  --profile database exec -T db pg_restore -U careerhub \
  -d careerhub_recovery_windows_20261210 --exit-on-error --single-transaction \
  --no-owner --no-acl < "$HOME/careerhub-windows.dump"
```

Nếu `createdb` báo tên đã tồn tại, dừng kiểm tra DB đó; không xóa nó hoặc chạy restore lại vào DB đã có dữ liệu. Có thể chọn tên mới cùng tiền tố `careerhub_recovery_` và dùng đúng tên đó ở các lệnh tiếp theo.

## 3. Máy 1: xem thử phần sẽ gộp

Máy 1 phải cập nhật và build Web mới theo [QUICK-UPDATE.md](QUICK-UPDATE.md) trước. `.env` vẫn nối DB máy 3.

```bash
cd ~/BTK-Linux
sudo docker compose --env-file .env -f docker-compose.cluster.yml \
  --profile web exec -T gateway python -m backend.history_restore \
  --source-database careerhub_recovery_windows_20261210
```

Đây là `dry-run`: `would_insert` là số bản ghi chưa có, chưa ghi vào DB đích. Kiểm tra đủ tên bảng, số log và tin; giữ bản sao lưu bước 1 trước khi ghi.

## 4. Gộp một lần, giữ dữ liệu mới

Trên máy 2, tạm dừng worker để không ghi song song:

```bash
cd ~/BTK-Linux
sudo docker compose --env-file .env -f docker-compose.cluster.yml \
  --profile crawler stop crawler scheduler
```

Trên máy 1:

```bash
sudo docker compose --env-file .env -f docker-compose.cluster.yml \
  --profile web exec -T gateway python -m backend.history_restore \
  --source-database careerhub_recovery_windows_20261210 --apply

sudo docker compose --env-file .env -f docker-compose.cluster.yml \
  --profile web exec -T gateway python -m backend.data_audit
```

Lệnh chỉ thêm bản ghi thiếu, giữ nguyên bản ghi mới đã có, giữ ngày gốc và bỏ demo. Tin trùng URL/hash, log trùng sự kiện không được thêm lần hai. Nguồn cũ chưa có sẽ được nhập ở trạng thái tạm dừng. Không đổi ngày để tạo lịch sử giả. Nếu lệnh thất bại, transaction gộp được rollback.

Trên máy 2, chạy lại:

```bash
sudo bash deploy/start-cluster.sh crawler --no-build
```

Chờ cache danh sách cập nhật rồi tải lại web. Tin quá 30 ngày vẫn nằm trong kho lịch sử nhưng không hiện ở danh sách tìm việc. `/admin/logs`: chọn thời gian chứa ngày 24/11–10/12 hoặc lọc ngày cụ thể. Kho cũ không có sự kiện ngày 08/12 và 09/12; không tự tạo thêm.

Giữ dump và DB phục hồi riêng đến khi cả nhóm đối chiếu xong. Mô hình/phạm vi các snapshot cũ có thể khác hiện tại; khôi phục snapshot không tự bảo đảm đủ điều kiện so sánh tăng trưởng 30 ngày.
