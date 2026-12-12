# Kiểm duyệt có căn cứ

Sàng lọc chạy cục bộ bằng quy tắc có ngữ cảnh, chưa gọi model AI VM4.
Zalo/Telegram, tên ngành, mức lương hoặc từ “nhiệm vụ” riêng lẻ không phải lý do gắn cờ.

Các dấu hiệu hiện hỗ trợ: yêu cầu ứng viên nộp tiền/cọc để nhận việc;
nhiệm vụ đi kèm ứng tiền; yêu cầu gửi OTP/mật khẩu;
cam kết thu nhập cao đi kèm việc nhẹ/không cần kinh nghiệm.
Phủ định, cảnh báo và ngữ cảnh thu tiền khách hàng được bỏ qua ở mức câu/mệnh đề.
Từng dấu hiệu có trích đoạn để quản trị viên kiểm tra. Câu phức tạp có thể bị hiểu sai.

Điểm nội bộ là mức ưu tiên theo quy tắc, chưa hiệu chuẩn thành xác suất lừa đảo.
Không xác minh doanh nghiệp hay danh tính; không kết luận tin an toàn khi thiếu dấu hiệu.
Không tự suy ra doanh nghiệp giả chỉ do thiếu email/địa chỉ.

API hàng chờ trả `screening` tính lại từ nội dung hiện có, gồm phiên bản,
mức cần kiểm tra và trích đoạn. Điểm cũ được ghi rõ là điểm đã lưu, không dùng
để giả làm lý do hiện tại. Tin cũ giữ nguyên hàng chờ để người quản trị quyết định.
Các lần thu thập mới dùng cùng hàm sàng lọc tại bước lưu tin đã xác minh.
