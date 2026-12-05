# Gửi agent riêng cho từng người và chuyển máy AI

Mỗi người giữ mật khẩu Ubuntu của mình. Người quản trị chỉ gửi **đúng file agent của người nhận**, không cần đăng nhập vào tài khoản của thành viên.

| File | Máy nhận |
| --- | --- |
| `vm1.json` | VM1 Web, giữ tại VM1 |
| `vm2.json` | VM2 Crawler |
| `vm3.json` | VM3 Database |
| `vm4.json` | VM4 AI đang sử dụng |

File agent có khóa gửi số liệu cho một VM; không phải mật khẩu SSH, mật khẩu admin hoặc token Telegram. Giữ file riêng, không đưa lên GitHub, link tải công khai hay nhóm chat chung.

## 1. Người quản trị chuẩn bị file trên VM1

Các lệnh dưới đây dùng repo `~/BTK-Linux`. Nếu đặt ở nơi khác, `cd` tới đúng repo trước.

```bash
cd ~/BTK-Linux
sudo ls runtime/node-configs
```

Cần thấy `vm1.json`, `vm2.json`, `vm3.json`, `vm4.json` từ bước đăng ký máy. Nếu đã có thì giữ nguyên, không đăng ký lại hoặc tạo khóa khác. Nếu thiếu, làm bước đăng ký trong [hướng dẫn giám sát](UBUNTU-MONITORING.md) trên VM1 trước.

Tạo thư mục riêng mà tài khoản của bạn đọc được, rồi xuất ba bản để gửi:

```bash
mkdir -p "$HOME/careerhub-agent-handoff"
chmod 700 "$HOME/careerhub-agent-handoff"

sudo install -m 600 -o "$(id -u)" -g "$(id -g)" \
  runtime/node-configs/vm2.json "$HOME/careerhub-agent-handoff/vm2.json"

sudo install -m 600 -o "$(id -u)" -g "$(id -g)" \
  runtime/node-configs/vm3.json "$HOME/careerhub-agent-handoff/vm3.json"

sudo install -m 600 -o "$(id -u)" -g "$(id -g)" \
  runtime/node-configs/vm4.json "$HOME/careerhub-agent-handoff/vm4.json"
```

Không đổi quyền toàn bộ thư mục `runtime`. Các bản gốc vẫn giữ tại VM1.

## 2. Người quản trị lấy file về Windows của mình

Ví dụ VM1 của bạn có tài khoản `ace`, IP LAN `192.168.126.131`. Trên PowerShell **Windows của bạn**, chạy:

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\Downloads\careerhub-agent-handoff"

scp "ace@192.168.126.131:/home/ace/careerhub-agent-handoff/vm*.json" "$env:USERPROFILE\Downloads\careerhub-agent-handoff"
```

Thay tài khoản/IP LAN nếu máy bạn khác ví dụ. Bạn nhập mật khẩu **của chính bạn trên VM1**. Không cần mật khẩu của VM2/VM3/VM4.

Mở thư mục Downloads → `careerhub-agent-handoff`, gửi riêng:

- `vm2.json` cho người phụ trách Crawler.
- `vm3.json` cho người phụ trách Database.
- `vm4.json` cho người phụ trách máy AI mới.

Dùng kênh trao đổi riêng đã thống nhất với từng người; không gửi cả thư mục cho một thành viên và không gửi `.env` hoặc toàn bộ `runtime`.

## 3. Mỗi thành viên tự cài trên Ubuntu của mình

Để không cần SCP giữa các tài khoản khác nhau, người nhận có thể mở file JSON trên máy mình, sao chép **toàn bộ nội dung** và dán vào Nano trong Ubuntu của chính mình:

```bash
umask 077
nano "$HOME/careerhub-node.json"
```

Lưu bằng Ctrl+O → Enter → Ctrl+X, rồi kiểm tra định dạng:

```bash
chmod 600 "$HOME/careerhub-node.json"
python3 -m json.tool "$HOME/careerhub-node.json" > /dev/null
```

Nếu lệnh kiểm tra báo lỗi, sửa JSON trước. Giữ nguyên `node_id`, `token` và `hub_url` trong file nhận được. Không thay bằng mật khẩu Ubuntu hoặc mật khẩu admin.

Cài agent **trong Ubuntu VM, ngoài Docker**:

```bash
cd ~/BTK-Linux
git pull --ff-only origin main
sudo timedatectl set-ntp true
sudo bash deploy/install-ubuntu-agent.sh "$HOME/careerhub-node.json"
```

Mỗi người nhập mật khẩu `sudo` của mình ngay trên máy mình. Kiểm tra:

```bash
sudo systemctl status careerhub-vm-agent --no-pager
sudo systemctl status careerhub-docker-metrics.timer --no-pager
```

Agent cần `active (running)`, timer Docker cần đang hoạt động. Sau khoảng 15–30 giây, tải lại trang quản trị → **Máy Ubuntu của các thành viên** để xem đúng từng VM.

Riêng người quản trị cài VM1 bằng file tại chỗ:

```bash
cd ~/BTK-Linux
sudo bash deploy/install-ubuntu-agent.sh "$PWD/runtime/node-configs/vm1.json"
```

Nếu chưa có số liệu, chạy trên đúng VM bị lỗi:

```bash
sudo journalctl -u careerhub-vm-agent -n 30 --no-pager
```

Chỉ gửi thông báo lỗi để kiểm tra; không chụp hoặc gửi nội dung JSON có khóa agent.

## 4. Khi máy AI đổi IP hoặc đổi máy

`AI_IP` thuộc cấu hình dịch vụ, còn `hub_url` trong agent trỏ tới **máy Web**. Đổi IP AI không có nghĩa đổi `hub_url` sang AI.

1. Trên máy AI mới, chuẩn bị đúng `deploy/cluster/ai.env.example` thành `.env` nếu chưa có. Điền các IP thật của nhóm, đặc biệt `AI_IP` là IP của chính máy mới. Dùng `sudo bash deploy/start-cluster.sh ai` để build/chạy; kiểm tra `/health` theo IP mới.
2. Trên Web, sửa `AI_IP` trong `.env`, sau đó chạy `sudo bash deploy/start-cluster.sh web --no-build`. Thao tác này cập nhật biến môi trường của Gateway để gọi AI mới, không cần build lại Web.
3. Sửa cùng giá trị `AI_IP` trong `.env` Crawler/Database để cấu hình nhóm thống nhất. Hai vai trò đó không kết nối trực tiếp AI nên không cần restart chỉ vì đổi biến này.
4. Chủ máy AI cũ tự dừng dịch vụ AI cũ. Nếu đã cài agent trên máy cũ, tự dừng agent ở đó trước khi dùng `vm4.json` trên máy mới. Một ID chỉ có một agent đang gửi, tránh số liệu hai máy ghi đè nhau.

Lệnh dừng agent, **chỉ chạy trên máy AI cũ nếu đã cài agent**:

```bash
sudo systemctl disable --now careerhub-vm-agent
sudo systemctl disable --now careerhub-docker-metrics.timer
```

Trên máy AI mới, nhận đúng `vm4.json` và tự cài như bước 3. Chưa có kết nối thật thì thẻ máy sẽ hiện chờ kết nối, không tự có số liệu.
