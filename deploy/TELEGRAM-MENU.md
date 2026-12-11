# Bot xem đúng mục, đúng máy

Menu mới:

- **CPU / RAM / Ổ đĩa / Nhiệt độ CPU / Dịch vụ → chọn máy Ubuntu → xem số liệu của máy đó.**
- Trong thẻ máy, có nút chuyển CPU/RAM/ổ đĩa/Docker của cùng máy, Cập nhật máy này, Chọn máy khác và Log máy này.
- **Tiến độ crawl** gọi API nội bộ ngay khi bấm xem hoặc cập nhật; không lấy bản chụp tiến độ của hub. Menu chỉ đọc, không tự khởi chạy crawler hay thay dịch vụ.
- **Log từng máy** chọn máy và mức INFO/WARN/ERROR; nội dung đọc lại từ API.

Nút menu cũ còn nhận diện được sẽ chuyển sang luồng mới. Nút lạ/hết hỗ trợ báo rõ cần `/start`, không âm thầm trả lời chào như thể đã xem CPU/tiến độ. Các lần bấm cập nhật chỉnh cùng tin menu; nếu Telegram không cho sửa tin cũ thì bot mới gửi một tin thay thế.

## Cập nhật trên VM1 (máy chạy hub Telegram)

Giữ lại công việc cá nhân nếu Git có thay đổi trước khi pull. Web/Database cần đang hoạt động.

```bash
cd ~/BTK-Linux
git status --short
git pull --ff-only origin main
sudo bash deploy/install-monitor-hub.sh
sudo systemctl status careerhub-monitor-hub --no-pager
```

Thay đổi này nằm ở hub/bot, không cần build lại Web, AI hay Crawler. Installer chép code mới sang `/opt/careerhub` và restart service; cấu hình token/kênh/cursor log đã có được giữ lại. Chỉ `git pull` rồi restart service sẽ chưa thay code trong `/opt/careerhub` nếu vẫn dùng bản cài trước.

Trong Telegram gửi **`/start`** để nhận menu mới. Thử:

1. CPU → VM1, rồi Cập nhật máy này: luôn ghi tên/ID VM1.
2. Chọn máy khác → VM2: số liệu và tên máy chuyển đúng VM2.
3. RAM/ổ đĩa/Dịch vụ trong thẻ VM2: tiếp tục xem đúng VM2.
4. Tiến độ crawl → Cập nhật: đọc trạng thái mới nhất mà worker đã ghi, kèm giờ worker cập nhật và giờ bot gọi API.
5. Tắt một VM: sau ngưỡng mất tín hiệu thẻ ghi mẫu cuối đã cũ; không gọi số cũ là đang đo.

Có thể dùng `/cpu`, `/ram`, `/disks`, `/services`, `/crawl`, `/nodes`, `/logs` trực tiếp. Thành viên vẫn phải thuộc kênh riêng đã kết nối; chỉ chủ bot được đổi kênh.

## Khi số liệu chưa đổi

Agent Ubuntu thường gửi khoảng 15 giây/lần. Bấm menu đọc Redis qua API ngay, nhưng không ép agent đo lại hay thực hiện lệnh trên VM. Bot ghi giờ đo của agent, giờ Web nhận và giờ API được kiểm tra. Docker có chu kỳ thu riêng; mẫu Docker cũ được báo rõ. Không dùng số CPU/RAM của hub để thay máy chưa kết nối. Nhiệt độ CPU Windows xem riêng trên Web.

Menu máy dùng API riêng `/api/system/nodes`, tránh phải chờ thống kê tuyển dụng trong PostgreSQL. Thống kê đầy đủ và tiến độ crawl vẫn dùng `/api/system/status`, chờ đọc tối đa 15 giây để phù hợp khi Database ở VM khác qua VPN. Cả hai API đều cần khóa admin và không chuyển tiếp khóa qua redirect.

Tiến độ crawler thay đổi theo lúc worker ghi nhận từng nguồn. Nếu API trả trạng thái running nhưng thời gian cập nhật cũ quá 3 phút, bot nhắc có thể nguồn đang đọc lâu hoặc worker gián đoạn; không tự kết luận đã crawl xong. API không truy cập được sẽ báo lỗi, không dùng lời chào hoặc tiến độ cũ làm kết quả mới.

Kiểm tra trên VM1 nếu bot không phản hồi/không đọc được API:

```bash
sudo journalctl -u careerhub-monitor-hub -n 40 --no-pager
sudo -u careerhub-monitor /opt/careerhub/.venv-monitor/bin/python /opt/careerhub/deploy/check-monitor-bot.py
```

Hub dùng `CAREERHUB_API=http://100.104.195.97:8888` và khóa admin nội bộ khớp Web. Không gửi `.env`, token hoặc file Telegram vào nhóm. Chỉ một tiến trình polling cho cùng bot; mã 409 thường liên quan tiến trình trùng hoặc webhook, không phải lỗi số liệu VM. Không cần ghép đôi token lại nếu bot đang kết nối bình thường.

## Bot gửi lặp khi ổ đĩa đầy

Nếu Git/apt báo `No space left on device`, bản mới chưa tải/cài thành công. Bot cũ có thể gửi xong nhưng không lưu được offset Telegram, rồi trả lời lại cùng lệnh ở vòng sau. `OSError menu update failed` đi cùng lỗi hết chỗ là dấu hiệu cần xử lý ổ đĩa trước.

Trên VM1, tạm dừng hub để ngừng gửi lặp (Web và dữ liệu vẫn giữ nguyên):

```bash
sudo systemctl stop careerhub-monitor-hub
df -h / /opt /home
df -i /
sudo apt-get clean
sudo docker system df
sudo du -xhd1 /var /opt /home 2>/dev/null
```

`apt-get clean` chỉ xóa gói cài đặt đã tải trong cache. Nếu cache build Docker chiếm nhiều, có thể bỏ cache build không dùng hơn 7 ngày bằng `sudo docker builder prune --filter 'until=168h'` (đọc xác nhận trước khi đồng ý). Lần build sau có thể cần tải lại thư viện. Không xóa Docker volumes, dữ liệu PostgreSQL, bản sao lưu hoặc nhật ký để lấy chỗ. Giữ log ít nhất 3 ngày theo yêu cầu đồ án. Nếu vẫn thiếu chỗ, tăng dung lượng đĩa ảo và mở rộng phân vùng/filesystem phù hợp sau khi kiểm tra `lsblk -f`; không đoán tên phân vùng.

Sau khi có ít nhất khoảng 1 GiB trống, kiểm tra Git và cài lại hub. Với checkout đang thuộc root như log lỗi `.git/FETCH_HEAD: Permission denied`, dùng sudo cho lần cập nhật này:

```bash
cd ~/BTK-Linux
sudo git status --short
# Nếu có thay đổi cá nhân, giữ lại và xử lý trước khi pull.
sudo git pull --ff-only origin main
sudo bash deploy/install-monitor-hub.sh
sudo systemctl status careerhub-monitor-hub --no-pager
sudo journalctl -u careerhub-monitor-hub -n 30 --no-pager
```

Chỉ chạy installer khi pull thành công. Không xóa các file `telegram-*.json` hoặc ghép đôi bot lại để sửa lỗi hết đĩa. Installer giữ cấu hình token/kênh và trạng thái đã có.

Bản sửa lưu offset của từng lệnh **trước khi** trả lời. Nếu checkpoint không ghi được, bot chưa trả lời và chờ ổ đĩa/quyền ghi được sửa; nếu lỗi lưu sau khi đã trả lời, lệnh đó không bị phát lại. Đổi lại, nếu tiến trình tắt đột ngột ngay sau checkpoint hoặc xử lý bị lỗi, người dùng có thể phải gửi lại lệnh/bấm nút lần nữa. Đây là cách tránh gửi lặp; không cam kết phản hồi đúng một lần trong mọi lỗi mạng/tiến trình. Lỗi hệ thống ghi thêm mã `errno` trong journal, không ghi token.

Sau cập nhật, gửi `/start` một lần: menu mới có **CPU / RAM / Ổ đĩa / Nhiệt độ CPU**, không còn nút “Hub: CPU & RAM”. Nếu vẫn hiện menu cũ, kiểm tra đúng bot và đúng tiến trình `/opt/careerhub` bằng công cụ chẩn đoán ở trên.
