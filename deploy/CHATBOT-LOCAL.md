# Chatbot hội thoại cục bộ — VM4 và VM1

Model: **Qwen3 1.7B**, chạy bằng **Ollama trên CPU**. Đây là model huấn luyện sẵn;
nhóm tích hợp và cấu hình, **chưa train/fine-tune riêng**.

Luồng: trình duyệt → Web VM1 → chatbot VM4:8891 → Ollama trong mạng Docker.
Model hiểu ý định/câu tiếp nối và viết định hướng nghề nghiệp. Web tự lọc tin,
tính lương và đếm số liệu từ DB; không lấy các số đó từ câu trả lời model.
Chatbot không dùng model embedding MiniLM của phần so khớp CV.

## 1. Chuẩn bị VM4

Khuyến nghị RAM VM4 **6–8 GB**, còn trống khoảng 10–12 GB ổ đĩa để tải và giải nén image/model.
VM4 4 GB vừa chạy embedding vừa chạy chatbot có thể dùng swap và chậm.
Có thể thử `qwen3:0.6b` để giảm tài nguyên; chất lượng tiếng Việt cần kiểm tra lại.
Không coi cấu hình này là bảo đảm thời gian phản hồi.

Trong thư mục repo hiện tại của VM4:

```bash
git status --short
# Chỉ pull khi working tree sạch; giữ thay đổi của thành viên nếu có.
git pull --ff-only origin main
free -h
df -h /
openssl rand -hex 32
nano .env
```

Giữ nguyên cấu hình đang có. Thêm, không lặp khóa:

```dotenv
CHATBOT_MODEL=qwen3:1.7b
CHATBOT_API_KEY=DIEN_KHOA_VUA_TAO
```

Khóa thật dài ít nhất 24 ký tự; chia sẻ riêng với người phụ trách VM1.
Giữ `AI_IP=100.68.23.73` nếu đây vẫn là IP của VM4.
Không gửi `.env` hoặc ảnh chứa khóa lên GitHub/báo cáo.

```bash
sudo bash deploy/start-chatbot.sh
```

Lần đầu tải image/model cần Internet và có thể lâu. Model lưu trong volume
`chat_models`; các lần sau dùng `sudo bash deploy/start-chatbot.sh --no-build`
khi mã chưa đổi. Khi mã chatbot đổi, chạy lại không có `--no-build`.
Script chỉ thao tác `ollama` và `chatbot`, không tạo lại container CV, Web hay DB.
Cuối script có bước nạp và chạy thử prompt nghề nghiệp thật; lần nạp đầu cho phép
chờ tối đa 120 giây, tách khỏi giới hạn trả lời trên trình duyệt.

## 2. Kiểm tra suy luận thật trên VM4

```bash
sudo docker compose --env-file .env -f docker-compose.cluster.yml --profile chatbot \
  exec -T chatbot python deploy/check_chatbot.py
```

Cần thấy `"inference_ok": true` và model đúng. Lệnh này gửi câu hỏi thật,
kiểm tra model hiểu ngành kế toán và Hà Nội; **không phải bài đo độ chính xác toàn diện**.
`/health` chỉ xác nhận API sống, không chứng minh model đã suy luận.

Nếu chưa đạt:

```bash
sudo docker compose --env-file .env -f docker-compose.cluster.yml --profile chatbot \
  logs --tail=40 chatbot ollama
sudo docker compose --env-file .env -f docker-compose.cluster.yml --profile chatbot \
  exec -T ollama ollama ps
free -h
```

Kiểm tra tải model hoàn tất, thiếu RAM/swap hoặc CPU chậm. Nếu lần đầu chưa kịp
nạp, thử lại sau khi tải/nạp xong. Không tăng số worker để chữa thiếu RAM.

## 3. Bật trên VM1

Cập nhật code khi working tree sạch rồi sửa `.env`, giữ các khóa cũ:

```dotenv
CHATBOT_AI_ENABLED=1
CHATBOT_API_KEY=DIEN_DUNG_KHOA_RIENG_TU_VM4
```

Giữ `AI_IP=100.68.23.73`. Khóa chatbot phải giống VM4.

```bash
sudo bash deploy/start-cluster.sh web
curl -sS --max-time 28 http://127.0.0.1:8888/api/career-assistant \
  -H 'Content-Type: application/json' \
  -d '{"message":"Tìm việc kế toán ở Hà Nội"}'
```

Khi model được dùng, JSON có `"engine":"local_llm"`, `"model":"qwen3:1.7b"`.
`local_rules` là chế độ tra cứu dự phòng: kiểm tra VM4, cổng 8891 và hai khóa.
Sau một lỗi, mỗi worker Web tạm ngừng gọi AI 30 giây; chờ rồi thử lại.
Không cần mở cổng 11434 ra host/Internet. Chỉ cho VM1 truy cập VM4:8891 qua VPN.

## 4. Thử trên web

1. “Em học kế toán, mới ra trường, tìm việc ở Hà Nội.”
2. Tiếp: “Còn ở Đà Nẵng thì sao?” — đổi nơi, giữ ngành/kinh nghiệm.
3. “Em biết Python và Linux, muốn theo an toàn thông tin.” — kỹ năng hồ sơ dùng để ưu tiên.
4. “Muốn làm SOC Analyst thì nên học và thực hành gì?” — định hướng chung, không bịa tin/lương.
5. “Ngành marketing đang tăng bao nhiêu?” — số liệu trong mẫu, không tự tạo tăng trưởng.
6. “Tính 25 nhân 18” hoặc “Viết thơ” — từ chối ngoài phạm vi.

Tin hết hạn, bị ẩn, gắn cờ và demo không được đưa vào thẻ việc làm.
Model nhỏ có thể hiểu sai; thử thêm câu có/không dấu và đối chiếu kết quả thực tế.

## 5. Tự chạy và tắt chế độ model

Docker phải tự khởi động: `sudo systemctl enable --now docker`.
Hai container dùng `restart: unless-stopped`, tự chạy sau reboot nếu chưa bị dừng thủ công.
Model được giữ trong RAM cho tới khi dừng/restart Ollama; không phải nạp lại sau mỗi lượt.
Sau reboot, model cần nạp lại nên lượt đầu có thể chậm.
Mỗi lượt chỉ một lần gọi model, không bật suy nghĩ dài; yêu cầu bận/lỗi dùng dự phòng.
Lượt hội thoại thông thường chờ Ollama tối đa 18 giây trước khi trả tra cứu dự phòng.
Muốn nạp lại trước buổi demo:

```bash
sudo docker compose --env-file .env -f docker-compose.cluster.yml --profile chatbot \
  exec -T chatbot python -m deploy.check_chatbot --warmup
```

Tắt gọi model: đặt `CHATBOT_AI_ENABLED=0` trên VM1 rồi:

```bash
sudo bash deploy/start-cluster.sh web --no-build
```

Chỉ dừng chatbot trên VM4 khi cần:

```bash
sudo docker compose --env-file .env -f docker-compose.cluster.yml --profile chatbot \
  stop chatbot ollama
```

Không xóa volume để tắt chatbot. Code không lưu hội thoại vào DB/log, không gọi API
suy luận cloud; chỉ tải trọng số/image lần đầu. Câu hỏi và bộ lọc lượt trước được gửi
giữa VM1 và VM4. Chỉ dẫn cùng kiểm tra đầu ra giảm lỗi, không bảo đảm model không bao giờ suy diễn.

Tài liệu: [Qwen3 1.7B](https://ollama.com/library/qwen3:1.7b),
[Ollama API](https://docs.ollama.com/api/chat), [Docker CPU](https://docs.ollama.com/docker).
