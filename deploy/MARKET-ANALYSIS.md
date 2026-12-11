# Phân tích mẫu tuyển dụng

Trang xu hướng hiện phân tích được cơ cấu ngành, kỹ năng đã trích xuất, địa điểm chính và số tin CNTT/ATTT trong kho. Đây là mẫu tin online thu thập được, không phải ước lượng toàn thị trường hay số chỗ làm thực tế.

## Các lỗi đã sửa

- Bộ lọc ATTT dùng chung bộ phân ngành với thống kê và chatbot. Không dùng `%SOC%`: Social, Associate và chip SoC không phải tin an toàn thông tin. Không suy ngành theo một từ trong mô tả dài.
- Danh sách có bộ chọn Việt Nam/Quốc tế. Khi đối chiếu số ATTT với trang xu hướng, chọn cùng thị trường, bỏ các bộ lọc phụ và không gộp demo.
- Lương USD không tự đồng nghĩa làm từ xa.
- Chat hỏi security chỉ gợi ý ngành ATTT. Không có tin thì trả lời chưa tìm thấy; không dùng việc kinh doanh để lấp kết quả. Gợi ý theo ngành chưa phải đánh giá đầy đủ độ phù hợp hồ sơ.

## So sánh theo thời gian

Chọn so với hôm qua, 7 ngày hoặc 30 ngày trước. Mỗi kỳ cần snapshot đúng ngày gốc, cùng tập website có tin, quota và phiên bản phân ngành. Kỳ 7/30 ngày cần lần lượt ít nhất 7/30 ngày quan sát cùng phương pháp; khoảng trống không tự điền bằng 0. Không lấy mốc 45 ngày để gọi là 30 ngày. Gốc bằng 0 thì không tính phần trăm tăng vô hạn.

Các số so sánh là **số tin hiện còn hoạt động trong cửa sổ ngày đăng gốc 0–29 ngày** so với số tin đã lưu ở ngày gốc. Số hôm nay có thể thay đổi khi crawl; biến động còn chịu ảnh hưởng của truy cập nguồn, quota và tin hết hạn, nên chưa được kết luận là tăng/giảm nhu cầu toàn thị trường. Lịch sử hiện chỉ lưu riêng Việt Nam; quốc tế chỉ phân tích cơ cấu hiện tại.

Thay đổi cách phân ngành lần này tạo chữ ký phương pháp mới. Lịch sử cũ vẫn còn nhưng không được gắn nhãn cùng phương pháp để tạo số tăng/giảm giả. Thẻ lịch sử hiển thị các snapshot thực có; snapshot thiếu nhóm ngành không tự cộng thành tổng hoàn chỉnh.

## Triển khai

Giữ lại công việc cá nhân nếu `git status --short` có thay đổi. Chỉ pull khi đã xử lý thay đổi đó; không dùng force/reset.

VM1 Web:

```bash
cd ~/BTK-Linux
git status --short
git pull --ff-only origin main
sudo bash deploy/build-from-installed.sh web
sudo bash deploy/start-cluster.sh web --no-build
```

VM2 Crawler cũng cần cập nhật để lưu snapshot theo cùng cách phân ngành:

```bash
cd ~/BTK-Linux
git status --short
git pull --ff-only origin main
sudo bash deploy/build-from-installed.sh crawler
sudo bash deploy/start-cluster.sh crawler --no-build
```

Để lưu **mẫu hiện tại hôm nay** ngay trên VM1 (không tạo lịch sử cho ngày trước):

```bash
sudo docker compose --env-file .env -f docker-compose.cluster.yml --profile web exec -T gateway python -c 'from backend.db import Session; from backend.services import snapshot; db=Session(); snapshot(db); db.commit(); db.close(); print("Saved current sample")'
```

Sau đó để VM2 crawl đều; kết thúc chu kỳ sẽ lưu/cập nhật snapshot ngày. DB nằm trên VM3 cần giữ volume và sao lưu theo `RESTORE-HISTORY.md`. Khôi phục lịch sử cũ chỉ dùng số có thật và phương pháp tương thích.

## Để tăng độ bao phủ CNTT/ATTT

Kiểm tra riêng Việt Nam và quốc tế. Trong `/admin/sources`, phân biệt nguồn đã đồng bộ với nguồn cần quyền/429; bật nguồn không đồng nghĩa có tin. Theo dõi số tin CNTT/ATTT theo nguồn và xem JD mẫu trước khi tăng quota. Ưu tiên bổ sung adapter cho trang công ty hoặc API/feed công khai có vị trí thật, ngày gốc và JD; giữ lịch crawl ổn định sau khi chốt mẫu. Thêm nguồn quốc tế không bù thiếu dữ liệu CNTT/ATTT Việt Nam. Bản sửa này không tuyên bố đã thêm hay mở khóa nguồn nào.
