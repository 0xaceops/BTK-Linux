# Phạm vi phân tích và cách mở rộng dữ liệu

Hệ thống đo mẫu **tin tuyển dụng trực tuyến** đọc và xác minh được. Số tin không bằng số chỗ làm đang trống hoặc số người có việc làm. Hiện chưa có cơ sở kết luận mẫu đại diện thị trường lao động Việt Nam. Không dùng mốc số tin bất kỳ (ví dụ 1.000 hay 10.000) để tự tuyên bố đã đủ đại diện.

## Những điểm đã sửa

- Giờ hiển thị, lọc ngày và CSV dùng UTC+7; dữ liệu gốc tiếp tục lưu UTC. Không cộng thêm 7 giờ vào bản ghi trong DB.
- Mỗi nguồn có quota độc lập, mặc định 60 lượt đồng bộ/chu kỳ, tối đa 3 trang danh sách. Không còn quota 10 chung cho cả loại nguồn làm các nguồn sau bị bỏ qua. Nguồn trùng dùng một kết nối trong chu kỳ dù các dòng cấu hình đều đang bật.
- CareerViet đọc danh sách tất cả ngành. Phân trang hiện dùng JavaScript không có href, nên adapter đọc luân phiên những danh mục thực sự được trang liên kết. Log nêu rõ giới hạn, không gọi đó là đã đọc toàn bộ nguồn.
- Các trang/danh mục được lấy xen kẽ trong quota để tránh chỉ lấy hết từ trang đầu. Đây là mẫu thu thập có chủ đích để mở rộng nghề, chưa phản ánh tỷ trọng ngành trong toàn bộ nguồn.
- Remotive/RemoteOK bỏ bộ lọc tiêu đề chỉ chọn IT/AI; Remotive dùng feed toàn ngành được API cung cấp. Dữ liệu quốc tế tách khỏi Việt Nam.
- Bộ phân loại có 22 nhóm nghề quy ước và mục chưa xác định; không gán tất cả tin chưa phân loại vào CNTT. Đây chưa phải hệ phân ngành thống kê chính thức hoặc mô hình đã đo độ chính xác trên bộ nhãn lớn.
- Tin có lỗi truy cập tạm thời, 403/429, TLS hoặc mạng không bị tự coi là hết tuyển. Chỉ trạng thái link/nội dung không còn hợp lệ mới được ẩn; thời gian xác minh lại được ghi riêng.
- Có thể chọn so sánh 1/7/30 ngày; mỗi kỳ cần baseline đúng ngày và chữ ký nguồn/phương pháp khớp hiện tại. Kỳ 7/30 ngày cần ít nhất 7/30 ngày quan sát cùng phương pháp. Thay nguồn, quota hoặc phiên bản phân loại sẽ làm phần so sánh cần tích lũy lại. Biến động khi có cũng chỉ là số tin trong mẫu, chịu ảnh hưởng crawler và tin hết hạn. Xem [cách triển khai và giới hạn](../deploy/MARKET-ANALYSIS.md).
- Nhóm chưa có dữ liệu không được hiển thị 0% tăng trưởng; ngành không có tin trong mẫu không bị kết luận không có nhu cầu tuyển.
- Lương hiển thị là trung vị điểm giữa dải lương chào tháng bằng VND, kèm n; không lấy mức tối thiểu hay USD/năm làm thu nhập bình quân lao động Việt Nam.

## Xử lý nguồn lỗi

| Trường hợp | Cách xử lý |
|---|---|
| URL cũ, redirect, 404 | Dùng URL chính thức, theo redirect giới hạn; kiểm tra JD cuối; ẩn tin thực sự hỏng/hết tuyển |
| 403/401 hoặc trang đăng nhập | Ghi Cần quyền/API nguồn; thử lại có backoff; dùng API/feed được bên nguồn cấp hoặc nội dung xuất được phép sử dụng |
| TLS EOF, timeout, 5xx, 429 | Giữ xác minh TLS, giảm tần suất và thử lại; không diễn giải thành doanh nghiệp dừng tuyển |
| HTTP 200 nhưng không có JD | Cần adapter HTML/JSON-LD/API/JavaScript đúng nguồn; trang giới thiệu hay metadata xem trước không xác nhận đã cào được job |
| Nguồn trùng | Hiện dòng cấu hình trùng; chu kỳ lấy một kết nối chính, tránh lấy lặp và làm tăng số nguồn giả |

FPT/TopCV hiện vẫn chặn worker. Facebook guest HTML không cung cấp feed đầy đủ. LinkedIn ngắt TLS ở đường kết nối hiện tại. Không lấy tài khoản/cookie để giả định rằng đã có quyền tích hợp hoặc báo đã sửa các hạn chế này.

## Điều kiện để nghiên cứu thị trường đáng tin hơn

1. Chốt phạm vi: Việt Nam, thời gian, tỉnh/thành, nhóm nghề và loại vị trí; xem remote quốc tế thành lát dữ liệu riêng.
2. Bổ sung nhiều nguồn **Việt Nam** độc lập theo ma trận ngành × địa phương × quy mô doanh nghiệp, ưu tiên feed/API/ATS hợp tác, website doanh nghiệp và dữ liệu được phép xuất. Tăng nguồn quốc tế không khắc phục thiếu mẫu Việt Nam.
3. Thu thập đều theo cùng phương pháp, duy trì ngày đăng gốc, ngày thấy lần đầu/lần xác minh, hết hạn và nguồn gốc; kiểm tra nguồn mất kết nối để không nhầm với giảm cầu lao động.
4. Đo độ trùng và độ chính xác phân loại trên bộ tin gán nhãn thủ công. Cách khử trùng hiện tại theo tiêu đề + công ty có thể gộp những vị trí khác địa điểm; cần đánh giá trước khi dùng làm ước lượng số vacancy.
5. Công khai tỷ trọng nguồn lớn nhất, số ngành/địa phương có mẫu, phần thiếu ngày đăng/xác minh và lịch sử. Lập dashboard thiếu mẫu để ưu tiên thu thập, không tạo tin giả lấp chỗ trống.
6. Đối chiếu bối cảnh bằng số liệu lao động chính thức. Chỉ hiệu chỉnh trọng số khi có benchmark phù hợp và kiểm định phương pháp; không dùng cơ cấu người đang có việc làm làm trọng số vacancy một cách mặc định.

Nguồn phương pháp: ILO, https://webapps.ilo.org/static/english/intserv/working-papers/wp075/index.html . Số liệu bối cảnh Việt Nam: https://www.nso.gov.vn/lao-dong/ . Hai loại nguồn này không phải feed JD để tăng số tin trong ứng dụng.

## Vận hành

Trong container đã cấu hình DB/Redis:

```bash
python -m backend.source_audit
python -m backend.sync_multisector --quota 60
```

Xem lỗi và lịch thử lại trong quản trị; nút Kiểm tra lại đưa riêng nguồn đó vào Celery. CRAWL_JOBS_PER_SOURCE và CRAWL_LIST_PAGES là giới hạn bảo vệ tải, cần tăng theo khả năng server và giới hạn từng nguồn; không tăng vô hạn để thay cho quyền truy cập hoặc chất lượng mẫu.
