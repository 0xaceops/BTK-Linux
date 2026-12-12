# Nhóm 5 người — một hệ thống chung

Ba công nghệ chính: **Docker/Compose, PostgreSQL, AI Local**. Thêm VM5 sao lưu dữ liệu; giữ bốn máy hiện có và monitor hub trên VM1.

| Người | Máy | Việc cần làm | Hướng dẫn |
| --- | --- | --- | --- |
| 1 | VM1 Web, API, monitor hub | Web, phân quyền, nguồn dữ liệu hiển thị; đăng ký agent vm5 | [Bốn vai trò ứng dụng](HUONG-DAN-NHOM-4-NGUOI.md) |
| 2 | VM2 Crawler | Nguồn crawl, nội dung JD, ngày đăng, kiểm tra kết quả | [Cập nhật nguồn](deploy/CRAWLER-SOURCES.md) |
| 3 | VM3 Database | PostgreSQL/Redis; tạo tài khoản chỉ đọc cho VM5; hỗ trợ đối chiếu dữ liệu | [Bước 1 VM5](deploy/VM5-BACKUP.md#1-người-3-tạo-tài-khoản-chỉ-đọc-trên-vm3) |
| 4 | VM4 AI | Nạp model, API /similarities, kiểm tra local_embedding và đối chiếu CV | [Kiến trúc/khởi chạy](deploy/UBUNTU-CLUSTER.md) |
| 5 | VM5 Backup | Script, lịch sao lưu, kiểm tra dung lượng/checksum, phục hồi thử, ảnh minh chứng | [Cài VM5 từng bước](deploy/VM5-BACKUP.md) |

```mermaid
flowchart LR
  W[VM1 Web và API] --> D[VM3 PostgreSQL và Redis]
  C[VM2 Crawler] --> D
  W --> A[VM4 AI Local]
  B[VM5 Backup] -->|pg_dump qua VPN| D
  B --> F[Ổ đĩa sao lưu trên VM5]
```

## Người mới bắt đầu ở đâu?

1. Cài Ubuntu, Docker, Python 3 và Tailscale; lấy IP VM5.
2. Người 3 tạo `careerhub_backup`, chỉ gửi riêng mật khẩu của tài khoản đó cho Người 5.
3. Người 5 clone repo, chạy `sudo bash deploy/install-vm5-backup.sh`.
4. Điền `/etc/careerhub-backup/backup.json`, nhập mật khẩu bằng `--configure-password`, chạy `--check`.
5. Chạy một lượt thành công rồi bật `careerhub-backup.timer`.
6. Thử phục hồi trên container riêng, chụp ảnh kết quả và cài agent vm5.

Tất cả lệnh chi tiết, cách đổi giờ và xử lý lỗi nằm trong [VM5-BACKUP.md](deploy/VM5-BACKUP.md). VM5 không cần file `.env` Web/Database, mật khẩu admin, token Telegram hoặc mật khẩu Ubuntu của người khác.

## Cả nhóm cần thay đổi gì?

- VM1–4 đang chạy ổn không cần tạo lại container chỉ để thêm VM5. Người 3 cấp quyền đọc database; người quản trị mạng cho VM5 kết nối VM3:5432 và VM1:8888.
- Giữ `MONITOR_IP=WEB_IP`. **Không chạy `start-cluster.sh monitoring` hoặc `node5` trên VM5 Backup.** Profile đó vẫn được giữ để tương thích mô hình giám sát riêng cũ.
- Chỉ VM5 chạy lịch backup mới; không bật thêm lịch tự động cùng nhiệm vụ trên VM3 nếu chưa thống nhất.
- Một lượt backup đạt chỉ được ghi sau khi tạo/kiểm tra archive. Một lượt phục hồi đạt chỉ được ghi sau khi nạp vào database thử và đọc được dữ liệu. Không phục hồi thử lên VM3 đang dùng.

## Kết quả thành viên 5 cần bàn giao

File cấu hình mẫu đã điền địa chỉ (không có mật khẩu), script đã cài, timer có lịch tiếp theo, một bộ dump/TOC/SHA256/manifest riêng tư, log lượt thành công và ảnh thử phục hồi. Tệp sao lưu và pgpass không đưa lên GitHub. Tình trạng VM5 có thể xem qua agent trên Web; tình trạng bản sao gần nhất xem bằng `vm5_backup.py --status`.
