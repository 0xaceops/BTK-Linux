# Cập nhật nguồn crawl trên máy 2

Máy 2 Crawler: `100.116.234.103`. Chạy các lệnh dưới đây bằng tài khoản Ubuntu của người phụ trách máy 2.

## 1. Lấy bản sửa và khởi động lại Crawler

```bash
cd ~/BTK-Linux
git pull --ff-only origin main
sudo bash deploy/start-cluster.sh crawler
```

Lệnh này dựng lại Crawler/Scheduler bằng code mới, giữ `.env` và dữ liệu PostgreSQL đang có. Không cần cài lại máy 3 Database hoặc máy 4 AI. Chỉ chạy một Scheduler trên máy 2.

Khi khởi động, hệ thống sửa URL cũ đã biết, xóa thời gian chờ do lỗi của URL được sửa và bổ sung nguồn CareerViet nếu còn thiếu. Nguồn đã tạm dừng vẫn được giữ tạm dừng.

## 2. Kiểm tra ngay FPT và Hoteljob

```bash
sudo docker compose -f docker-compose.cluster.yml exec -T crawler \
  python -m backend.source_audit --repair-known-urls --crawl \
  --source-domain career.fpt-software.com --source-domain hoteljob.vn
```

Đây là lượt kiểm tra nhỏ, tối đa 2 tin mỗi nguồn, bỏ qua thời gian chờ thử lại. `synced` là số tin được xác minh và đồng bộ; `new_records` là số bản ghi thêm mới. Tin đã tồn tại có thể được cập nhật nên hai số này có thể khác nhau. Nguồn tạm dừng không được tự bật lại.

Báo cáo nằm trong `reports/source-audit-*.json` trên máy 2. Bản danh sách nguồn trước khi sửa được lưu riêng trong cùng thư mục. Có thể lặp lại `--source-domain` để kiểm tra JobsGO (`jobsgo.vn`), CareerLink (`careerlink.vn`), Vieclamnhamay (`vieclamnhamay.vn`) hoặc CareerViet (`careerviet.vn`).

## 3. Crawl đủ hạn mức

Mở trang quản trị → bắt đầu crawl. Theo dõi **log mới** ở `/admin/logs`; các log cũ được giữ lại để đối chiếu. Nếu không chạy thủ công, Scheduler chạy theo lịch hiện có, mỗi 6 giờ.

- FPT: dùng API công khai chính thức tại `career.fpt-software.com/service/api/v1.0/public`. Bộ đọc HTML cũ không thấy JD vì trang mới tải bằng JavaScript. Kiểm tra đúng slug, tiêu đề, trạng thái mở, mô tả đầy đủ, ngày đăng và hạn tuyển trước khi nhập. Link ứng tuyển vẫn dẫn tới trang `/jobs/<slug>`.
- Hoteljob/Vieclamnhamay: ưu tiên ID bài lớn trước để giảm đọc quảng cáo cũ được đẩy lên. ID chỉ dùng sắp thứ tự đọc; ngày đăng vẫn lấy từ bài gốc.
- Tin từ 30 ngày trở lên và tin hết hạn được loại. Khi nguồn đồng bộ được tin, các lượt loại theo ngày được gộp thành `INFO` theo lý do. Nếu chưa đồng bộ được tin nào, bản tổng hợp là `WARN` để dễ kiểm tra.
- Lỗi truy cập, mạng, thiếu ngày đăng và lỗi bộ đọc vẫn có `WARN`/`ERROR` riêng. `HTTP 200` của trang giới thiệu hoặc trang đăng nhập không được tính là crawl thành công.

## Kết quả kiểm tra bản sửa ngày 05/12/2026

Đã chạy bộ đọc thật, xác minh link và lưu vào database thử nghiệm tách riêng, tối đa 2 tin mỗi nguồn:

| Nguồn | Tin xác minh được | Ngày đăng gốc của các tin thử |
| --- | ---: | --- |
| FPT Software | 2 | 30/11/2026 |
| Hoteljob | 2 | 03/12 và 05/12/2026 |
| Vieclamnhamay | 2 | 12/11 và 04/12/2026 |
| JobsGO | 2 | 04/12 và 05/12/2026 |
| CareerLink | 2 | 13/11 và 05/12/2026 |
| CareerViet | 2 | 05/12/2026 |

Đây là kiểm tra từ máy phát triển, chưa xác nhận trạng thái mạng hoặc phiên bản code trên VM2. Báo cáo do chính VM2 chạy ở bước 2 mới xác nhận được kết nối của máy đó. Số 2 là hạn mức thử, không phải tổng số tin của nguồn.

TopCV trả 403 trong lần kiểm tra; các nhóm Facebook không trả feed bài đăng trong phản hồi công khai, LinkedIn gặp thời gian chờ. Những nguồn này chưa được xác nhận crawl thành công. Cần nguồn/API hoặc bản xuất dữ liệu được phép sử dụng khi nội dung yêu cầu quyền truy cập; không dùng ngày crawl thay ngày đăng để bù dữ liệu thiếu.
