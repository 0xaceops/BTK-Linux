# Đánh giá CV và mức đáp ứng tiêu chí

Phiên bản `cv-evidence-v1` thay điểm cosine/từ khóa bằng mức thông tin CV đáp ứng từng tiêu chí nhận diện từ tin. Đây là công cụ hỗ trợ đọc CV, chưa phải mô hình tuyển dụng đã được hiệu chuẩn với đánh giá của nhà tuyển dụng. Không gọi điểm này là xác suất được tuyển, năng lực thực tế hay điểm chất lượng tổng thể của con người.

## Người dùng thấy gì?

- **Nhận xét CV**: mục đã thấy, điểm đã thể hiện, gợi ý bổ sung dự án/công việc/kết quả, chứng chỉ tự khai hoặc đang học. Không chấm ngoại hình, tuổi, giới tính hoặc tình trạng hôn nhân.
- **Từng tin**: tiêu chí, trạng thái, trích đoạn CV và tin gốc, lý do và trọng số. Mở “Vì sao có kết quả này?” để xem.
- **Chưa thấy trong CV** khác với kết luận không có kỹ năng. Trường hợp thiếu ngành/kỹ năng phù hợp sẽ không trả danh sách công việc ngẫu nhiên; nhận xét CV vẫn hiển thị.
- Phần cần làm rõ tổng quan lấy từ **tin đứng đầu**, không gộp yêu cầu các nghề khác nhau thành danh sách phải học.

## Cách ghi nhận

`backend/cv_knowledge.py` là danh mục biên soạn nội bộ gồm tên chuẩn, cách viết Việt/Anh, viết tắt và quan hệ có hướng. Ví dụ `BurpSuite` = `Burp Suite`, `web penetration testing` = `kiểm thử xâm nhập ứng dụng web`; `PostgreSQL` chỉ hỗ trợ một phần yêu cầu SQL, không tự chứng minh mọi kỹ năng SQL.

Chứng chỉ được tách khỏi kỹ năng. OSCP hỗ trợ một phần kiến thức Pentest, không chứng minh đã dùng Burp Suite; CCNP không tự thay thế yêu cầu đích danh CCNA. Phần liên quan đều có hệ số công khai trong code, chưa phải quy tắc công nhận chính thức giữa tổ chức cấp chứng chỉ. Đang học/ôn thi chưa tính như đã có chứng chỉ. IELTS/TOEIC có mức điểm được đối chiếu với ngưỡng trong tin; điểm cao hơn không bị trừ. Hiệu lực và tính thật của chứng chỉ vẫn cần người tuyển xác minh.

Điểm = `100 × tổng(trọng số × mức ghi nhận) / tổng(trọng số)`:

- Yêu cầu bắt buộc/tối thiểu: trọng số 2; yêu cầu liệt kê: 1; ưu tiên: 0,5.
- Cùng kỹ năng sau chuẩn hóa: mức ghi nhận 1. Quan hệ liên quan: ghi nhận một phần theo bảng có hướng. Đang học: 0,25.
- Chưa thấy thông tin: 0 trong mức **đáp ứng đã có thông tin**, nhưng ghi rõ chưa xác định; không kết luận ứng viên không có khả năng.
- “Python hoặc Java” là một tiêu chí lựa chọn, không bắt có cả hai. Kỹ năng/chứng chỉ thêm không đưa vào mẫu số để trừ điểm.
- Kinh nghiệm lấy từ số năm tự nêu hoặc các khoảng tháng/năm trong mục kinh nghiệm. Gộp thời gian chồng lấn, không cộng học vấn; vẫn cần xác nhận tính liên quan của kinh nghiệm. Cấp senior/lead được yêu cầu làm rõ thay vì suy ra chỉ từ tên công cụ.

Phần yêu cầu công việc có cấu trúc được ưu tiên hơn tag/miêu tả tổng hợp. Không có tiêu chí nhận diện thì không tạo phần trăm giả. Mức bằng chứng thấp khi đoạn CV ngắn hoặc ít tiêu chí/thực hành; không xem CV mẫu một câu như CV hoàn chỉnh.

## Phạm vi và giới hạn

Gateway đối chiếu toàn bộ tin đang hiển thị, còn trong cửa sổ ngày đăng và không bị gắn cờ/demo; bỏ giới hạn 200 tin mới nhất. Từ đó chọn tối đa 40 ứng viên tin để bổ sung so khớp ngữ nghĩa, trả tối đa 5 gợi ý đủ liên quan. Ngưỡng ghi nhận tối thiểu hiện là 35%; đây là ngưỡng sản phẩm, chưa được hiệu chuẩn thống kê. Khi CV nêu mục tiêu/vai trò rõ, chỉ gợi ý nhóm đó hoặc nhóm liền kề đã khai báo; không để kỹ năng sở thích chuyển gợi ý sang nghề khác. CV nêu sinh viên/fresher và chưa có thông tin kinh nghiệm phù hợp không được gợi ý tin senior/lead hoặc yêu cầu từ 3 năm chỉ nhờ tên công cụ.

Danh mục hiện là bộ quy tắc hữu hạn cho nhiều nhóm nghề, không phải toàn bộ ESCO hay khả năng hiểu mọi cách diễn đạt. Thuật ngữ ngoài danh mục chỉ đối chiếu nguyên cụm và ghi rõ; không tự suy diễn kỹ năng/chứng chỉ. Yêu cầu học vấn, giấy phép hoặc nội dung chưa mô hình hóa được ghi cần đối chiếu thủ công, không âm thầm coi là đã đáp ứng. Tách phủ định và “đang học” có thể còn hạn chế với câu phức tạp, mâu thuẫn hoặc không rõ ngữ cảnh. Trích đoạn cho phép người dùng kiểm tra và sửa lại thông tin đầu vào.

Nhận xét nội dung không đánh giá thiết kế PDF, không OCR ảnh quét, không xác thực chứng chỉ hay tự liên hệ bên thứ ba. DOCX đọc cả đoạn văn và bảng. Không lưu CV/kết quả vào database, không cache CV, không gọi dịch vụ AI cloud; cache kỹ thuật chỉ chứa tiêu chí của tin tuyển dụng công khai. API CV trả `Cache-Control: private, no-store`.

Nên đánh giá chất lượng bằng bộ CV/JD đã ẩn danh và nhãn của người hiểu tuyển dụng từng nghề trước khi công bố độ chính xác. Các tests hồi quy kiểm tra tính nhất quán, chưa chứng minh độ chính xác thực tế trên mọi ngành.

## Dịch vụ AI do thành viên nhóm quản lý

Gateway luôn áp dụng rubric/bằng chứng cục bộ. AI nội bộ chỉ bổ sung độ tương đồng ngữ nghĩa để phân thứ tự khi mức đáp ứng tiêu chí bằng nhau, không được ghi đè điểm bằng một cosine phần trăm. Hợp đồng bổ sung:

```text
POST /similarities
{ "cv_text": "...", "jobs": [{ "id": 1, "title": "...", "requirements": [], "description": "..." }] }
→ { "engine": "local_embedding", "scores": [{ "id": 1, "similarity": 0.82 }] }
```

Tối đa 40 tin, điểm hữu hạn 0–1, chỉ ID trong danh sách đã gửi. Sai định dạng, AI offline, timeout hoặc AI cũ chưa có endpoint: vẫn dùng đánh giá cục bộ, không tải model vào Gateway. `/match` trên VM AI vẫn giữ để tương thích; Gateway không dùng điểm của phiên bản cũ để bỏ qua rubric mới. Không sửa phần chatbot riêng của thành viên khác.

## Cập nhật Ubuntu

Giữ công việc riêng nếu `git status --short` có thay đổi; không reset hoặc force push. Trên VM1, pull main rồi:

```bash
sudo bash deploy/build-from-installed.sh web
sudo bash deploy/start-cluster.sh web --no-build
```

VM4 AI khi chủ máy sẵn sàng: pull main rồi `sudo bash deploy/start-cluster.sh ai`. Không cần AI để dùng phần nhận xét CV và quan hệ kỹ năng trên Web. Không đổi database, khóa node hoặc cấu hình Telegram.

Kiểm tra bằng các CV tự tạo: cách viết tương đương phải cho cùng tiêu chí; kỹ năng thêm không giảm điểm; đang học không thành đã có chứng chỉ; ứng viên thực tập không đạt 100% vị trí senior chỉ nhờ công cụ; nghề không liên quan không xuất hiện thành gợi ý.

Tham khảo cách tổ chức tên chuẩn/đồng nghĩa của [ESCO](https://esco.ec.europa.eu/en/classification/skill-main) và cách trình bày kinh nghiệm/bằng chứng của [CareerOneStop](https://cloudfront.careeronestop.org/JobSearch/Resumes/ResumeGuide/work-experience.aspx). Dự án chưa nhập toàn bộ dữ liệu ESCO, không tự nhận chuẩn hay chứng nhận từ các nguồn này.
