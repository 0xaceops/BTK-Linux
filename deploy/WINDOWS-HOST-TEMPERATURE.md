# Nhiệt độ CPU máy thật Windows của 4 thành viên

Mỗi máy thật có một agent Windows và một khóa riêng. Web hiển thị trong **Quản trị → Giám sát → CPU máy thật Windows**. Các thẻ Ubuntu phía dưới vẫn là số CPU/RAM/ổ đĩa của máy ảo.

Ví dụ một PC chạy cả VM1 và VM2: đăng ký một máy thật với `--vms vm1 vm2`, không tạo hai số đo CPU vật lý khác nhau. Agent chỉ đọc CPU Intel/AMD mà LibreHardwareMonitor cung cấp; không dùng nhiệt độ SSD/GPU để thay thế. Chưa có sensor sẽ báo trạng thái, không hiện 0 °C giả.

## 1. Người quản lý cập nhật VM1 Web

Các VM đã được đăng ký agent Ubuntu trong `runtime/monitor-private/nodes.json` trước khi liên kết máy thật. Giữ thay đổi cá nhân nếu `git status --short` có kết quả; xử lý xong trước khi pull.

```bash
cd ~/BTK-Linux
git status --short
git pull --ff-only origin main
sudo bash deploy/build-from-installed.sh web
sudo bash deploy/start-cluster.sh web --no-build
```

Không cần build lại AI/Database/Crawler cho tính năng này. Registry mới dùng cùng thư mục private đã mount vào Gateway; không đổi mật khẩu admin hoặc token Ubuntu.

## 2. Tạo một file riêng cho mỗi máy thật — trên VM1

Ví dụ nhóm có bốn PC, mỗi PC chạy một VM. Đổi tên người sở hữu theo nhóm; nếu ai chạy nhiều VM thì gộp các ID vào một lệnh. ID phải khớp các VM đã đăng ký.

```bash
sudo python3 deploy/register_windows_host.py --id pc1 --name "PC thanh vien 1" --owner "Nguoi 1" --vms vm1 --hub http://100.104.195.97:8888
sudo python3 deploy/register_windows_host.py --id pc2 --name "PC thanh vien 2" --owner "Nguoi 2" --vms vm2 --hub http://100.104.195.97:8888
sudo python3 deploy/register_windows_host.py --id pc3 --name "PC thanh vien 3" --owner "Nguoi 3" --vms vm3 --hub http://100.104.195.97:8888
sudo python3 deploy/register_windows_host.py --id pc4 --name "PC thanh vien 4" --owner "Nguoi 4" --vms vm4 --hub http://100.104.195.97:8888
```

Lệnh in đường dẫn, không in khóa. File nằm trong `runtime/windows-host-configs/pc1.json` … `pc4.json`. Registry chỉ lưu hash khóa, tên chủ máy và VM liên kết. Chạy lại ID cũ bị từ chối; không ghi đè khóa âm thầm.

Gửi **đúng một file của người đó** qua kênh riêng; không đưa lên GitHub hoặc kênh chung, không gửi toàn bộ registry. Người quản lý có thể sao chép file root-owned sang thư mục của chính mình để tải bằng tài khoản SSH của mình:

```bash
sudo install -m 600 -o "$(id -un)" -g "$(id -gn)" runtime/windows-host-configs/pc1.json "$HOME/pc1.json"
```

Lặp lại với file cần bàn giao. Mỗi người tự cài trên Windows của họ; không chia sẻ mật khẩu Windows/Ubuntu.

## 3. Mỗi người chuẩn bị trên Windows thật

1. Lưu file riêng nhận được, ví dụ `C:\Users\ten-ban\Downloads\pc1.json`.
2. Máy **Windows thật** cần kết nối được VM1. Nếu dùng URL Tailscale ở trên, Windows cũng phải có Tailscale và có quyền tới máy Web. Chỉ cài Tailscale trong VM chưa bảo đảm host Windows truy cập được. Kiểm tra PowerShell: `Test-NetConnection 100.104.195.97 -Port 8888`.
3. Nếu dùng HTTPS công khai, người quản lý tạo cấu hình với `--hub https://dia-chi-web-that` thay IP. Hub không kèm `/admin` hoặc đường dẫn khác. Nếu link ngrok đổi, sửa `hub_url` trong file riêng và chạy lại bộ cài; token vẫn giữ nguyên.
4. Tải **LibreHardwareMonitor.zip v0.9.6** từ [release chính thức](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases/tag/v0.9.6). Bản ZIP thường dùng .NET Framework 4.7.2; không chọn bản NET.10 nếu máy chưa có runtime tương ứng.
   Sau khi tải, mở Properties của đúng file ZIP chính thức và chọn **Unblock** nếu có trước khi giải nén, để các DLL không bị đánh dấu chặn khi nạp.
5. Giải nén đủ thư mục vào `C:\Program Files\LibreHardwareMonitor`. File thực thi cần nằm tại `C:\Program Files\LibreHardwareMonitor\LibreHardwareMonitor.exe`.
6. Mở LibreHardwareMonitor bằng **Run as administrator**. Nếu ứng dụng yêu cầu cài driver PawnIO, làm theo bộ cài đi kèm release chính thức. Xác nhận cây CPU có mục **Temperatures**, như CPU Package/Core; chỉ có nhiệt độ GPU/SSD thì chưa có số CPU để gửi. Sau khi đối chiếu được nhiệt độ CPU, có thể đóng giao diện; agent dùng trực tiếp thư viện và driver đã cài.

Agent đọc trực tiếp `LibreHardwareMonitorLib.dll` trong Program Files rồi gửi ra Web; không cần mở web server/cổng giám sát trên Windows. Bản 0.9.6 đã bỏ bộ xuất WMI cũ, nên không dùng script WMI trên Internet cho bản này. Tài khoản cài bộ tác vụ cần là Administrator của chính máy đó.

## 4. Mỗi người cài agent trên Windows

Clone repo nếu chưa có; nếu đã có checkout, giữ công việc riêng trước khi pull:

```powershell
git clone https://github.com/0xaceops/BTK-Linux.git "$env:USERPROFILE\BTK-Linux"
```

Mở **Windows PowerShell 64-bit → Run as administrator**, bằng tài khoản Windows của chính bạn:

```powershell
Set-Location "$env:USERPROFILE\BTK-Linux"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\deploy\windows-host\install.ps1 `
  -ConfigPath "$env:USERPROFILE\Downloads\pc1.json" `
  -LibreHardwareMonitorPath "C:\Program Files\LibreHardwareMonitor\LibreHardwareMonitor.exe"
```

Người 2/3/4 thay `pc1.json` bằng file của mình. Bộ cài lưu code/cấu hình tại `C:\ProgramData\CareerHubHost`, chỉ SYSTEM và Administrators được đọc/sửa. Cấu hình/token không xuất hiện trong tham số của Scheduled Task.

Tác vụ `CareerHub-Windows-Host` chạy dưới SYSTEM khi Windows khởi động, đọc CPU bằng thư viện LibreHardwareMonitor và gửi khoảng 15–30 giây/lần. Mất mạng sẽ thử tiếp. Không cần đăng nhập Windows, mở giao diện LHM hay nhập/lưu mật khẩu tài khoản để tác vụ đo sau khi máy bật. Driver PawnIO phải đã được cài ở bước chuẩn bị, và cảm biến CPU phải được phần cứng/thư viện hỗ trợ.

Chờ 30–60 giây, vào `/admin/monitoring`. Không cần cài thêm Python trên Windows. Khi cập nhật agent sau này, pull repo và chạy lại đúng lệnh cài để thay code mà giữ file riêng.

## 5. Đối chiếu số liệu

Trong PowerShell Administrator:

```powershell
Get-ScheduledTask -TaskName "CareerHub-*" | Select-Object TaskName,State
Get-Content "$env:ProgramData\CareerHubHost\agent.log" -Tail 10

# Xem dữ liệu sẽ gửi, không gửi lên Web và không in token:
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$env:ProgramData\CareerHubHost\agent.ps1" -DryRun

```

Đối chiếu giá trị **cao nhất** trong các cảm biến CPU hợp lệ với thẻ Web, cho phép thay đổi theo thời điểm đọc. Không so CPU Package với một core khác rồi coi là sai. Sensor lấy từ lần agent gọi cập nhật thư viện CPU; thời gian đo và thời gian Web nhận được hiển thị riêng. Trạng thái online dưới 90 giây, cũ từ 90 giây, mất kết nối từ 180 giây. Số cũ vẫn được đánh dấu mẫu cuối, không dùng như nhiệt độ đang đo.

Log chỉ ghi mã HTTP và trạng thái, xoay ở 256 KiB thành một bản `.previous`. Web hiện giữ mẫu gần nhất trong Redis, không có biểu đồ lịch sử nhiệt độ. Dữ liệu chỉ đọc được sau khi đăng nhập admin.

| Kết quả | Xử lý |
| --- | --- |
| `HTTP=202 sensor_status=ok` | Đã nhận mẫu CPU; kiểm tra đúng thẻ máy thật |
| `provider_unavailable` | Kiểm tra đường dẫn DLL và đủ các file release trong Program Files; kiểm tra Scheduled Task SYSTEM và chạy `-DryRun` bằng PowerShell admin |
| `no_cpu_sensor` | Thư viện chưa đọc được CPU Intel/AMD hợp lệ; xem CPU Temperatures trong LHM bằng admin và kiểm tra PawnIO/phần cứng được hỗ trợ |
| `HTTP=0` | Không kết nối được Web/Tailscale/TLS; không có phản hồi HTTP |
| `HTTP=401` | File sai máy, khóa bị đổi hoặc đăng ký bị tắt; nhận lại đúng file riêng |
| `HTTP=404` | Gateway/Nginx chưa cập nhật route hoặc URL hub sai |
| `HTTP=422` | Kiểm tra đồng bộ giờ Windows và dữ liệu cảm biến; không tự sửa thành số giả |
| `HTTP=503` | VM1 chưa kết nối được Redis |

Chỉ chia sẻ log mã trạng thái khi nhờ nhóm hỗ trợ, không gửi nội dung `host.json`.

Có thể thêm `-Verbose` vào lệnh `-DryRun` để xem loại lỗi đọc thư viện (ví dụ `FileLoadException`); agent chỉ in tên loại lỗi, không in token hoặc nội dung file riêng. Nếu có lỗi nạp DLL, kiểm tra đã Unblock ZIP và giải nén đủ các DLL cùng thư mục.

## 6. Đổi khóa hoặc ngừng theo dõi

Nếu file riêng bị lộ, trên VM1 chạy lại lệnh đăng ký đúng ID/VM với `--rotate-key`, rồi gửi file mới cho đúng người để cài lại. Khóa cũ hết hiệu lực ngay; các máy khác không đổi.

```bash
sudo python3 deploy/register_windows_host.py --id pc1 --name "PC thanh vien 1" --owner "Nguoi 1" --vms vm1 --hub http://100.104.195.97:8888 --rotate-key
```

Để tắt nhận dữ liệu của một máy, dùng lệnh riêng sau:

```bash
sudo python3 deploy/register_windows_host.py --id pc1 --disable
```

`--disable` tắt nhận dữ liệu của riêng máy đó. Để gỡ tác vụ trên Windows:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\deploy\windows-host\uninstall.ps1
```

Bộ gỡ giữ file riêng/log ở ProgramData để chủ máy tự xử lý. Mỗi Windows chỉ cài một agent; VM liên kết do người quản lý đặt trong registry, agent không tự thay được.

Nguồn kỹ thuật: [LHM release v0.9.6](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases/tag/v0.9.6), [API Computer của thư viện](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/blob/v0.9.6/LibreHardwareMonitorLib/Hardware/Computer.cs). Phần cứng thực tế vẫn cần kiểm tra trên từng PC; không phải mọi CPU đều cung cấp cảm biến được hỗ trợ.
