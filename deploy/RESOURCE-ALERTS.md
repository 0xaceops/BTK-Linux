# Cảnh báo sớm và khẩn cấp tài nguyên Ubuntu

Hub tự theo dõi từng VM đã đăng ký, gửi vào kênh Telegram riêng đã kết nối. Nếu chưa nối kênh thì gửi riêng chủ bot. Cần bot đã ghép nối, hub đang chạy, VM có agent gửi số liệu và Web đọc được Redis.

| Tài nguyên | WARN — báo sớm | CRITICAL — khẩn cấp |
| --- | --- | --- |
| CPU | ≥85% liên tục 5 phút | ≥95% liên tục 5 phút |
| RAM | ≥85% hoặc khả dụng <1 GiB, liên tục 3 phút | ≥95% hoặc khả dụng <500 MiB, liên tục 2 phút |
| Mỗi phân vùng | Dùng ≥90% hoặc trống <5 GiB, liên tục 2 phút | Dùng ≥98% hoặc trống <2 GiB, liên tục 1 phút |

Ngưỡng dung lượng GiB cho ổ đĩa chỉ áp dụng phân vùng từ **10 GiB**. Phân vùng boot nhỏ vẫn kiểm tra phần trăm sử dụng, tránh báo thiếu vài GiB khi bản thân phân vùng chỉ khoảng 1 GiB. RAM dùng phần **khả dụng** mà agent đo trong Ubuntu. CPU báo phần trăm sử dụng, không phải nhiệt độ CPU.

Mỗi tin ghi tên/ID VM, tài nguyên/đường dẫn ổ, số đo thực tế và hướng kiểm tra. Các mức có thời gian duy trì riêng. CPU từ 85% lên 95% bắt đầu tính thời gian cho mức 95%; không dùng quãng thời gian 85% làm bằng chứng đã quá tải 95%.

## Chống báo liên tục

- Một sự cố chỉ báo một lần ở mỗi mức. Nếu WARN đã gửi rồi tăng lên CRITICAL đủ lâu, gửi thêm một cảnh báo khẩn cấp.
- Nếu ngay từ đầu đã CRITICAL thì chỉ báo CRITICAL; không gửi kèm WARN cho cùng tài nguyên.
- Hạ từ CRITICAL xuống WARN vẫn là cùng sự cố; không gửi thêm WARN. Chỉ sau khi về dưới các ngưỡng rồi tái diễn mới báo lại.
- Không tự gửi tin phục hồi. Bấm menu bot để xem tình trạng hiện tại.
- Chỉ xác nhận đã gửi khi Telegram trả thành công. Mạng lỗi thì giữ sự cố chờ gửi lại.
- Chia đợt tin theo giới hạn Telegram; chỉ các sự cố trong đợt gửi thành công được đánh dấu đã gửi. Tối đa 4 đợt/vòng kiểm tra, ưu tiên CRITICAL.
- Trạng thái mức đã gửi lưu trong `/opt/careerhub/runtime/monitor-state.json`. Không xóa file này để thử lại nếu không muốn mất trạng thái chống trùng.
- Mẫu cũ/offline không được dùng làm bằng chứng CPU/RAM/đĩa đang quá tải. Khi mất mẫu hoặc hub ngừng kiểm tra quá 90 giây, quãng thời gian không quan sát không được cộng vào thời gian vượt ngưỡng. VM mất tín hiệu ít nhất 3 phút có cảnh báo riêng.

Không áp dụng cảnh báo CPU/RAM/đĩa Ubuntu sang máy Windows thử nghiệm hoặc nhiệt độ CPU máy thật. Các thẻ Windows vẫn xem riêng trên Web.

## Cập nhật trên VM1

Giữ lại thay đổi cá nhân nếu Git có kết quả trước khi pull. Web/Database phải đang chạy.

```bash
cd ~/BTK-Linux
git status --short
git pull --ff-only origin main
sudo bash deploy/install-monitor-hub.sh
sudo systemctl status careerhub-monitor-hub --no-pager
```

Đây là bước bật logic cảnh báo mới; không cần nhập lại token/kênh nếu đã kết nối. Installer giữ các file cấu hình và trạng thái cũ. Chỉ `git pull` rồi restart chưa thay code đã cài trong `/opt/careerhub`.

Để trang `/admin/notifications` hiển thị cả chính sách WARN/CRITICAL mới, cập nhật giao diện Web trên VM1:

```bash
sudo bash deploy/build-from-installed.sh web
sudo bash deploy/start-cluster.sh web --no-build
```

Không cần cập nhật/build lại VM2/3/4 nếu agent Ubuntu hiện đang gửi CPU/RAM/ổ đĩa bình thường. Trong bot `/start` → **Chính sách khẩn cấp** để xem ngưỡng mới; CPU/RAM/ổ đĩa → chọn máy để kiểm tra số hiện tại.

## Kiểm tra kết nối khi không nhận được cảnh báo

```bash
sudo -u careerhub-monitor /opt/careerhub/.venv-monitor/bin/python /opt/careerhub/deploy/check-monitor-bot.py
sudo journalctl -u careerhub-monitor-hub -n 40 --no-pager
```

Bot phải được cấu hình, token hợp lệ, không có polling/webhook xung đột và có quyền đăng vào kênh riêng. Cần tình trạng vượt ngưỡng **đủ lâu**, không phải cứ bấm menu là phát cảnh báo. Không tạo tải CPU/RAM hoặc làm đầy ổ đĩa để thử trên cụm đang dùng.

Thông tin gửi tài nguyên và log là hai luồng riêng: menu CPU/RAM xem theo yêu cầu; WARN/CRITICAL tài nguyên tự gửi theo bảng trên; INFO/WARN/ERROR log máy tiếp tục theo cấu hình log đã có. Nếu cả hub, máy Web hoặc mạng của nhóm đều tắt thì không thể bảo đảm gửi được Telegram tại thời điểm đó.
