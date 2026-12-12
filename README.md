# A6 CareerHub

Hướng dẫn mới: [Cập nhật nguồn quốc tế, cài bot Ubuntu và kiểm tra/sao lưu dữ liệu cũ](deploy/QUICK-UPDATE.md).

[Nhiệt độ CPU và log vận hành từng máy Ubuntu](deploy/MACHINE-MONITORING.md) · [Gộp dữ liệu/log Windows cũ vào Ubuntu](deploy/RESTORE-HISTORY.md).

[Gửi log INFO/WARN/ERROR về Telegram và mở log từng máy từ Web](deploy/TELEGRAM-MACHINE-LOGS.md).

[Trợ lý việc làm nội bộ ở góc trang, không gọi AI cloud](deploy/LOCAL-CAREER-ASSISTANT.md).

[Phân ngành ATTT/CNTT, phân tích mẫu và so sánh 1/7/30 ngày](deploy/MARKET-ANALYSIS.md).

[Nhiệt độ CPU máy thật Windows: tạo khóa riêng và cài agent cho 4 thành viên](deploy/WINDOWS-HOST-TEMPERATURE.md).

[Menu Telegram: chọn CPU/RAM/ổ đĩa rồi chọn máy, xem tiến độ trực tiếp](deploy/TELEGRAM-MENU.md).

[Cảnh báo tài nguyên tự động: WARN sớm và CRITICAL theo từng VM Ubuntu](deploy/RESOURCE-ALERTS.md).

Hệ thống thu thập tin tuyển dụng, phân tích mẫu thị trường và so khớp CV bằng AI chạy local.

**Quản trị theo từng trang:** `/admin` hiển thị tổng quan; nguồn tuyển dụng, tin tức, giám sát, kiểm duyệt, nhập tin, nhật ký và thông báo có trang riêng. Xem [đường dẫn và cách cập nhật VM1](deploy/ADMIN-PAGES.md).

**Mô hình nhóm 5 người: [phân vai và đường dẫn cài đặt](HUONG-DAN-NHOM-5-NGUOI.md).** VM5 mới phụ trách [sao lưu PostgreSQL tự động](deploy/VM5-BACKUP.md); Web/monitor hub vẫn ở VM1. Bốn vai trò ứng dụng tiếp tục dùng [hướng dẫn gốc](HUONG-DAN-NHOM-4-NGUOI.md).

**Giám sát container Docker trên từng VM:** [cài mới, cập nhật agent và kiểm tra](deploy/DOCKER-MONITORING.md). Xem trạng thái, healthcheck, CPU và RAM theo đúng máy Ubuntu trong quản trị và Telegram.

**Gửi agent riêng, không chia sẻ mật khẩu Ubuntu:** [hướng dẫn bàn giao và chuyển máy AI](deploy/AGENT-HANDOFF.md).

**Nguồn crawl không có dữ liệu:** [cập nhật máy 2, kiểm tra FPT/Hoteljob và đọc kết quả lọc tin](deploy/CRAWLER-SOURCES.md).

**Tin tức và thông báo mới:** trang `/news`, chuông tin mới trên web, RSS chính thức và cập nhật mỗi giờ. [Hướng dẫn triển khai trên máy Web/Crawler](deploy/NEWS.md).

## Một hệ thống chung trên 4–5 Ubuntu Server

Mọi máy clone cùng repo nhưng dùng cấu hình riêng theo vai trò. Web và Crawler kết nối PostgreSQL/Redis chung; AI chạy trên VM riêng. Mô hình chốt hiện tại: **VM1 Web/hub, VM2 Crawler, VM3 Database, VM4 AI, VM5 Backup**. `MONITOR_IP` vẫn bằng `WEB_IP`. VM5 đọc VM3 bằng tài khoản backup riêng, lưu dump trên ổ VM5 và chạy lịch bằng systemd; không dùng profile `monitoring`/`node5` cũ.

| Vai trò | Cấu hình mẫu |
| --- | --- |
| Web / API | [web.env.example](deploy/cluster/web.env.example) |
| Crawler / Scheduler | [crawler.env.example](deploy/cluster/crawler.env.example) |
| PostgreSQL / Redis | [database.env.example](deploy/cluster/database.env.example) |
| AI local | [ai.env.example](deploy/cluster/ai.env.example) |
| VM5 Backup | [backup.json.example](deploy/cluster/backup.json.example) và [hướng dẫn cài](deploy/VM5-BACKUP.md) |
| Monitoring riêng, mô hình tùy chọn cũ | [monitoring.env.example](deploy/cluster/monitoring.env.example) |

**Làm theo [hướng dẫn triển khai Ubuntu](deploy/UBUNTU-CLUSTER.md)** để điền IP, tạo mật khẩu và khởi động từng vai trò. Các địa chỉ trong mẫu chỉ là ví dụ. `.env`, token, khóa agent và dữ liệu database không đưa lên GitHub. Bộ cấu hình chưa được triển khai trên các VM thật của nhóm.

Ví dụ trên máy Web, sau khi clone repo và cài Docker Compose:

```bash
sudo cp deploy/cluster/web.env.example .env
sudo chmod 600 .env
sudo nano .env  # thay IP và các giá trị CHANGE_ME
sudo bash deploy/start-cluster.sh web
```

Khởi động Database → AI → Web → Crawler. Chỉ chạy một Scheduler trong toàn hệ thống. Không chạy tất cả vai trò trên mỗi máy.

Giờ log/lọc ngày/CSV dùng UTC+7; phân tích mẫu tin, xử lý nguồn lỗi và giới hạn đại diện thị trường được mô tả tại [reports/MARKET-DATA-METHOD.md](reports/MARKET-DATA-METHOD.md). Báo cáo JSON/backup được gắn thư mục reports trên host; khi triển khai Ubuntu cần tạo thư mục này cho UID 1000 của container ghi được.

Giám sát nhiều máy ảo Ubuntu (không cố định số máy): xem [deploy/UBUNTU-MONITORING.md](deploy/UBUNTU-MONITORING.md). Số liệu Windows hiện tại được ghi rõ là thử nghiệm, không dùng thay số liệu của các VM trong nhóm.

Flask API on port 8888, PostgreSQL 16, Redis queue/cache, Celery crawler, CPU-only local AI service, optional Telegram bot. The existing `templates/index.html` calls these endpoints directly.

## Start on one Ubuntu server

1. Copy `.env.example` to `.env`. Generate unique long values for `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, and `ADMIN_API_KEY`. Keep `.env` private. Set `TELEGRAM_BOT_TOKEN` only when using the bot.
2. Run `docker compose up -d --build` in this directory. First AI image build and first model load require time and Internet access; inference stays on the local CPU. For an offline deployment, pre-download the configured sentence-transformer model and set `AI_MODEL` to its local path.
3. Open `http://localhost:8888`. The Admin tab asks for `ADMIN_API_KEY`; it is held only in page memory. Check `docker compose logs -f api worker ai` if a service fails.

The API initializes tables. Demo seeding is disabled by default; explicitly set SEED_DEMO=1 for isolated demos only. The demo links come from the supplied prototype and have not been independently verified. Demo jobs are excluded from market statistics. PostgreSQL volume keeps data across restarts. To run without Docker for development: `pip install -r requirements.txt`, `python -m backend.seed`, then `python app.py`. Without `DATABASE_URL`, local development uses SQLite. Without `AI_SERVICE_URL`, matching uses the local CPU engine in the API process; if the model package is unavailable it reports `engine: lexical`.

## Data pipeline and API

- `GET /api/jobs` supports `q`, `province`, `industry`, `sub_industry`, `level`, `source`, `tag`, `page`, `limit`. Public results exclude flagged and inactive jobs. `GET /api/job/<id>` returns a full JD.
- `GET /api/market/trends` uses actual non-demo jobs and daily snapshots. Thirty-day growth stays unknown until two snapshots at least 30 days apart exist. Each accessible source receives a configurable crawl budget; the resulting sample can be uneven across sources, industries and provinces. Redis caches public job searches for 15 seconds; no fixed latency guarantee is claimed.
- `POST /api/match-cv` accepts JSON `{"cv_text":"..."}` or multipart `file` PDF/DOCX (5 MB, PDF at most 20 pages). It reviews CV content and explains weighted coverage of recognized job requirements, returning `score`, `review`, `method_note`, `skills_detected`, `missing_skills`, `matched_jobs`, `jobs_compared`, `engine`. Optional semantic similarity comes from the private AI node; it does not replace requirement coverage. CV contents are processed in memory, with private/no-store responses. Telegram downloads a submitted file to memory and forwards it to the API.
- Admin endpoints require `X-Admin-Key`: `GET/POST /api/sources`, `POST /api/sources/toggle`, `GET /api/logs`, `POST /api/crawl/trigger`, `POST /api/jobs/moderate`, `GET /api/export-logs`. The scheduler triggers a cycle every six hours. Sources are validated as public HTTPS URLs. The crawler fetches public sources without requesting `robots.txt` and imports public Schema.org `JobPosting` JSON-LD. LinkedIn/Facebook pages that require login or block crawling are skipped and logged; adding them does not guarantee ingestion. Jobs above risk score 70 are held for moderation. Each logical source gets an independent configurable budget; duplicate source connections are coalesced. Source-type shares are observed, not forced equal.

The collector uses structured public pages and source-specific anonymous APIs, including FPT Software's current public job API. Arbitrary site layouts still need adapters. The original request also mentions Scrapy/Playwright, full Vietnamese province normalization, verified live cross-site aggregation, and a sub-50 ms search target. Those require source-specific adapters, rights/access review, representative production data, and measurement on the intended five hosts. The code does not present those capabilities as complete.


## Đồng bộ dữ liệu thật và kiểm tra liên kết

Chạy trong container có DATABASE_URL và REDIS_URL:

```sh
python -m backend.sync_live --replace-unverified
python -m backend.sync_live --verify-only
```

Lệnh đầu lưu bản sao toàn bộ dữ liệu cũ vào reports/jobs-before-<UTC>.json trước khi thay thế. Chỉ những tin có nội dung từ nguồn và URL đích cuối trả HTTP 200, có tiêu đề đúng trên trang, không báo hết hạn/lỗi, mới được upsert bằng ON CONFLICT(content_hash) DO UPDATE. Chuyển hướng được theo tối đa 5 bước; mỗi URL đích phải là HTTPS công khai, loại vòng lặp và URL nội bộ. Cuối chu kỳ kiểm tra lại toàn bộ URL; bản ghi bị loại được sao lưu vào reports/rejected-<UTC>.json. Lệnh verify-only giữ bản ghi nhưng ẩn tin lỗi. Báo cáo JSON ghi thời điểm UTC và từng URL. Cần sao chép reports ra host trước khi xóa container chạy lệnh.

Collector dùng API Remotive, Remote OK, các trang chi tiết CareerViet, ITviec và bốn bộ đọc Việt Nam bên dưới. Trang chặn đọc JD, bị 403/429 hoặc không có JD đáng tin cậy bị bỏ qua và ghi audit log. Facebook/TopCV không có bài xác minh sẽ không được thêm. Các mục yêu cầu/quyền lợi chỉ được tách khi có nội dung tương ứng ở nguồn; mục thiếu để trống, không suy diễn mức lương hay kỹ năng.

Mọi logo có fallback /static/logos/default.svg. Seed mock mặc định đã tắt; hai script cũ crawler_live_demo.py và update_post_urls.py chuyển tới cùng lệnh đồng bộ thật. Scheduler cào mỗi sáu giờ và kiểm tra các liên kết đang hiển thị hằng ngày, tự ẩn link không đạt. HTTP 200 được xác nhận tại thời điểm kiểm tra, không bảo đảm nhà tuyển dụng giữ bài mở về sau.


## Chuẩn hóa chi tiết JD, địa điểm và ngày nguồn

Bộ tách JD đọc các khối theo đúng thứ tự HTML, nhận tiêu đề lồng bên trong (ví dụ Quyền lợi ứng viên nằm trong khối Yêu cầu), bỏ tiêu đề khỏi danh sách nội dung và gộp quyền lợi chi tiết với phúc lợi của nguồn. Modal giới hạn 8 ý/mục; nếu không có mục riêng, hiển thị trích đoạn mô tả và ưu tiên câu về nhiệm vụ, kỹ năng, kinh nghiệm, lương. Nội dung đầy đủ vẫn lưu trong DB và có liên kết bài gốc.

province lấy địa phương cấp tỉnh/thành từ địa chỉ, ưu tiên addressLocality của CareerViet; quận/huyện giữ trong address. Bộ lọc không đưa quận/huyện lên danh sách.

published_at lưu datePosted / publication_date / date của nguồn; created_at tiếp tục là thời điểm nhập DB. posted_ago tính số ngày theo lịch UTC+7; thiếu ngày nguồn hiện Chưa rõ ngày đăng. Chạy python -m backend.refresh_sections --active-only để đọc lại JD, địa điểm và ngày nguồn cho tin đang hoạt động (bỏ --active-only để xử lý cả bản ghi ẩn); bản sao trước cập nhật và báo cáo nằm trong reports.


## Kiểm tra nguồn và xử lý lỗi truy cập

```sh
python -m backend.source_audit --repair-known-urls --crawl
```

Lệnh lưu bản sao cấu hình nguồn rồi cập nhật các URL cũ đã biết, tạm dừng nguồn trùng và kiểm tra/cào tối đa 2 tin mỗi nguồn đang hoạt động. Báo cáo reports/source-audit-<UTC>.json ghi URL cuối, HTTP, lỗi TLS, số tin đồng bộ và số bản ghi mới. Không gửi yêu cầu robots.txt. TLS vẫn được xác minh; LinkedIn ngắt handshake, HTTP 403/429, Facebook không có bài công khai và trang không có JobPosting được phân biệt trong audit log. Với Viettel, collector khởi tạo tenant cookie qua tuyến công khai /setdomain do chính website chỉ định để đọc trang tuyển dụng. Không thay tin bị lỗi bằng nội dung tự tạo.


## Nguồn mạng xã hội và nhập nội dung được cung cấp

Ảnh chụp hoặc trang nhóm đang xem trong một tài khoản không có nghĩa worker chưa đăng nhập nhận được cùng nội dung. Link Facebook share có thể trả HTTP 200 và og:description nhưng chỉ là đoạn xem trước. verify_url phân biệt trường hợp này, không xem đó là JD đầy đủ. Không lấy cookie Brave/Chrome, không chuyển sang trình duyệt đã đăng nhập để vượt giới hạn của nguồn.

Trong /admin, mục Nhập bài tuyển dụng từ nội dung được cung cấp nhận nội dung được phép sử dụng, source_id, title, company, source_url và apply_url. apply_url phải là JD công khai của doanh nghiệp được kiểm tra bằng HTTP và nội dung; link mạng xã hội được giữ làm nguồn gốc. Ngày đăng để trống nếu chưa có dữ liệu. Endpoint POST /api/jobs/import yêu cầu quyền quản trị; không tự suy diễn tên công ty, lương, ngày đăng hay nội dung còn thiếu. Đây là luồng nhập được xác thực, không phải tuyên bố đã tự động đọc được toàn bộ feed Facebook.

Arbeitnow dùng API /api/job-board-api; DataAnnotation dùng các trang /job-board/ được chính trang chủ liên kết. Các adapter lưu nội dung thật và dẫn link về nhà cung cấp, không đăng ký tài khoản hay nộp hồ sơ. Vị trí quốc tế tại chỗ được phân biệt với remote; các mức thù lao tối đa của DataAnnotation giữ nguyên cách diễn đạt tại nguồn.


## Web công khai qua Cloudflare trên máy Windows

Cấu hình hiện tại dùng .env riêng, mật khẩu admin và SECRET_KEY ngẫu nhiên. Các mật khẩu demo đã bị vô hiệu hóa; thông tin admin nằm trong runtime/admin-access.txt (không commit/chia sẻ). Chạy PowerShell ./deploy/Start-Public.ps1 để bật; ./deploy/Stop-Public.ps1 để tắt tunnel. URL đang dùng lưu ở runtime/public-url.txt. Quick Tunnel là URL tạm; đổi khi tạo tunnel mới. Máy, Docker và cloudflared phải tiếp tục chạy. Muốn URL cố định, chuyển sang Named Tunnel với domain/tài khoản Cloudflare của chủ dự án.

Đường public đi qua Nginx tại cổng CAREERHUB_WEB_PORT (mặc định 127.0.0.1:8899); chỉ mở các tuyến web/API đã khai báo, bao gồm /admin. API quản trị vẫn yêu cầu phiên đăng nhập; cookie có Secure, HttpOnly và SameSite=Lax. Không dùng --env-file .env.example khi chạy bản public; dùng .env riêng hiện có. CV được chuyển tới AI nội bộ qua API, không lưu tại proxy. Đã có giới hạn tốc độ riêng cho so khớp CV công khai.

## Theo dõi CPU, RAM, ổ đĩa và Telegram trên Windows

Trang /admin có danh sách Máy Ubuntu của các thành viên và mục máy thử nghiệm/hub riêng. CPU/RAM/ổ đĩa Windows chỉ là số liệu thử nghiệm, không phát cảnh báo dung lượng/quá tải vào kênh nhóm. Số đo lấy mỗi 15 giây; quá 90 giây không có mẫu sẽ đánh dấu đã cũ. Container đang chạy không đồng nghĩa đã kiểm tra mọi chức năng; healthcheck được ghi riêng nếu có. API GET /api/system/status yêu cầu quản trị và không cho cache. Container web chỉ đọc snapshot JSON; không được gắn Docker socket hoặc đọc token Telegram.

```powershell
python -m pip install -r deploy/requirements-monitor.txt
.\deploy\Start-Monitor.ps1
.\deploy\Configure-Telegram.ps1
```

Tạo bot riêng bằng /newbot trong https://t.me/BotFather. Script cấu hình hỏi token bằng getpass (ẩn ký tự), in link ghép nối có mã dùng một lần. Mở link trên điện thoại, bấm Start rồi nhấn Enter ở PowerShell. Script kiểm tra đúng tin /start chứa mã này trong cuộc trò chuyện riêng rồi gửi tin xác nhận; chỉ lưu khi gửi thành công. Bot dành riêng cho giám sát không được có webhook hoặc tiến trình getUpdates khác (khác với bot nhận CV). Không dán token vào chat, URL trình duyệt hoặc log. Cấu hình nằm ở runtime/telegram-monitor.json, ngoài mount vào web và ngoài bản build. Muốn tắt thông báo, đổi tên tệp này; muốn ngừng đo, chạy deploy/Stop-Monitor.ps1. Start-Public.ps1 cũng khởi động bộ giám sát nếu chưa chạy.

Cảnh báo tài nguyên Ubuntu gồm WARN sớm và CRITICAL: CPU 85%/95%; RAM 85% hoặc dưới 1 GiB / 95% hoặc dưới 500 MiB; ổ đĩa 90% hoặc dưới 5 GiB / 98% hoặc dưới 2 GiB. Ngưỡng GiB cho ổ đĩa chỉ áp dụng phân vùng từ 10 GiB; các mức cần kéo dài theo [bảng thời gian và cách triển khai](deploy/RESOURCE-ALERTS.md). Một sự cố báo một lần/mức, tăng lên CRITICAL sẽ báo thêm; không nhắc định kỳ hay tự gửi tin phục hồi. Gửi thất bại giữ chờ thử lại, chỉ xác nhận khi Telegram nhận thành công. Không tự gửi tiến độ crawl, báo cáo 6 giờ hay lỗi nguồn thông thường.

Bot /start, /status hoặc /help mở inline menu: CPU & RAM, Ổ đĩa, Tiến độ crawl, Dịch vụ, Chính sách khẩn cấp và website. Mỗi nút lấy số liệu mới; cập nhật ngay trong tin menu, không tạo chuỗi tin khi bấm xem. Snapshot cũ hơn 90 giây được ghi rõ. Polling chạy ở luồng riêng để nút phản hồi trong khi vẫn đo tài nguyên mỗi 15 giây. Không gắn chức năng thay đổi dịch vụ/crawl vào menu cho thành viên.

Chủ bot bấm Kết nối kênh riêng cho nhóm hoặc /channel. Tạo Private Channel trong Telegram, thêm bot làm admin có quyền Post Messages. Khi bot nhận sự kiện được cấp quyền bởi chủ bot, bot gửi tên kênh và nút xác nhận riêng cho chủ bot. Nếu đã thêm từ trước, bấm /channel rồi chuyển tiếp một bài của kênh vào bot để chọn kênh. Trước khi lưu, kiểm tra lại bot có quyền đăng, chủ bot là quản trị kênh và kênh đang riêng tư. Chủ bot xác nhận đúng kênh mới chuyển nơi nhận; token không cần gửi lại. Nơi nhận ở runtime/telegram-channel.json. Cảnh báo khẩn cấp chỉ gửi kênh đã kết nối; nếu chưa có kênh thì gửi riêng chủ bot. Trạng thái lần gửi và sự cố được giữ khi khởi động lại, tránh gửi trùng.

Mời nhóm bằng link mời riêng của kênh. Thành viên dùng /start trong cuộc chat riêng với bot; getChatMember được kiểm tra mỗi lần xem. Người ngoài kênh hoặc thành viên đã rời không nhận được số liệu; chỉ chủ bot được kết nối/đổi kênh. Bot không tự tạo kênh, thêm người hoặc phát link mời công khai. Offset getUpdates và lựa chọn kênh chờ xác nhận lưu trong runtime/telegram-bot-state.json, không chứa token.

Đây là bộ giám sát chạy ngay trên máy: không thể tự gửi khi cả máy tắt, mất điện hoặc mất mạng. Để báo những trường hợp đó cần dịch vụ uptime từ một máy khác. Link Quick Tunnel đổi thì collector tự dùng URL mới trong runtime/public-url.txt. Các tệp snapshot/token/trạng thái đều trong runtime đã loại khỏi Git và Docker build.

## Bổ sung nguồn Việt Nam đa ngành và địa phương

Bảy adapter công khai trong `backend/vietnam_sources.py`:

| Nguồn | Trang danh sách | Phạm vi bổ sung |
| --- | --- | --- |
| JobsGO | https://jobsgo.vn/job/ | Nhiều ngành, liên kết việc làm theo tỉnh/thành |
| CareerLink | https://www.careerlink.vn/vieclam/tim-kiem-viec-lam | Văn phòng, kỹ thuật, sản xuất và các ngành khác |
| Hoteljob | https://www.hoteljob.vn/ | Khách sạn, nhà hàng, khu nghỉ dưỡng |
| Vieclamnhamay | https://vieclamnhamay.vn/ | Nhà máy, khu công nghiệp, kỹ thuật và vận hành |
| 123job | https://123job.vn/viec-lam | Nhiều ngành; có danh mục tỉnh/thành |
| Timviec365 | https://timviec365.vn/viec-lam | Kỹ thuật, sản xuất, văn phòng và các ngành khác |
| Glints Việt Nam | https://glints.com/vn/opportunities/jobs/explore?country=VN | Marketing, kinh doanh, nhân sự và các ngành khác |

Khởi động API tự đăng ký nguồn còn thiếu; giữ nguyên nguồn quản trị viên đã tạm dừng. Muốn đồng bộ ngay trên Windows hoặc Ubuntu:

```sh
docker compose exec -T api python -m backend.add_vietnam_sources --crawl --quota 60
```

Có thể chọn `--hosts jobsgo.vn,careerlink.vn`. Báo cáo trước/sau và số bản ghi mới nằm trong `reports/vietnam-sources-latest.json`; thư mục reports của API được gắn vào host. Lệnh không cần đổi schema. Scheduler hiện có tự dùng adapter tương ứng cho nguồn đang bật.

Mỗi nguồn đọc mặc định tối đa 3 trang danh sách/danh mục: trang chính và các trang địa phương được chính nguồn liên kết, ưu tiên ngoài Hà Nội/TP.HCM và luân phiên qua các chu kỳ. Với 123job, trang danh mục tỉnh/thành cũng nằm trong hạn mức này. Các danh sách được trộn xen kẽ; giới hạn 60 tin/nguồn và 6 tin/doanh nghiệp/nguồn/chu kỳ. Chỉ lưu khi trang chi tiết, tiêu đề, JD công khai và hạn tuyển hợp lệ; giữ ngày gốc, tách mô tả/yêu cầu/quyền lợi. Form đăng nhập để ứng tuyển không làm loại một JD đã hiển thị đầy đủ, nhưng trang chỉ có bản xem trước vẫn bị loại.

Địa phương ưu tiên addressRegion của các nguồn này, quận/huyện giữ trong địa chỉ. Các nhãn tỉnh cũ được giữ theo nguồn, chưa quy đổi về ranh giới hành chính hiện hành. Tin nhiều nơi làm việc lưu đủ địa chỉ nhưng thống kê theo nơi chính; thiếu tỉnh chỉ ghi Chưa xác định, không suy đoán. Chống trùng mới có thêm tỉnh/thành chính, vẫn tương thích khóa cũ cùng địa phương. Nhiều tên miền không đồng nghĩa nhiều đơn vị sở hữu độc lập; Hoteljob và Vieclamnhamay có thể cùng hệ sinh thái. Đây là mẫu tuyển dụng trực tuyến có giới hạn, chưa phải thống kê đại diện toàn thị trường hay tỷ trọng ngành thực tế.

CareerLink có thể trả màn xác minh người dùng dù HTTP 200. Adapter nhận diện màn này thành access_required, dừng đọc và chờ thử lại; không tính là nguồn đồng bộ thành công khi chưa lấy được JD. Kết quả kiểm chứng hiện tại nằm trong reports/vietnam-expansion-summary.json, gồm trạng thái cuối của từng nguồn, số tin công khai, địa phương, ngành và kiểm tra API. Báo cáo lượt 20261126T170327Z bị gián đoạn bởi WSL Docker; không được coi là một lượt hoàn tất.

## Chỉ nhận tin có ngày đăng gốc dưới 30 ngày

Quy tắc chung trong backend/job_freshness.py áp dụng cho tất cả nguồn crawl và nhập thủ công: chỉ nhận ngày đăng gốc từ 0 đến 29 ngày theo lịch Việt Nam UTC+7, loại tin từ 30 ngày trở lên, thiếu ngày hợp lệ hoặc có ngày ở tương lai. Không dùng ngày crawl, ngày cập nhật hay hạn tuyển để thay thế ngày đăng gốc.

Danh sách, chi tiết, bộ lọc địa phương, so khớp CV, số liệu giám sát và phân tích thị trường cùng dùng quy tắc này. Chính sách mẫu mới có chữ ký riêng để không so sánh tăng trưởng với mẫu cũ chưa lọc tuổi tin. Bộ lọc truy vấn có hiệu lực ngay khi qua ngày; tác vụ mỗi giờ và đầu lượt crawl tự ẩn bản ghi không còn hợp lệ. Bản ghi được giữ trong DB để đối chiếu, không xóa vĩnh viễn.

Dọn dữ liệu đã nhập và ghi báo cáo reports/job-age-cleanup-<UTC>.json:

```sh
docker compose exec -T api python -m backend.prune_old_jobs
```

Ngày nguồn trong biểu mẫu nhập thủ công là bắt buộc. Quy tắc này thay thế hướng dẫn cũ cho phép bỏ trống ngày nguồn. Tin vẫn còn hạn tuyển nhưng ngày đăng gốc quá cũ cũng bị loại theo yêu cầu hiện tại.

## Trang nhật ký riêng cho quản trị viên

Mở /admin/logs từ liên kết Nhật ký hệ thống trong trang quản trị. Trang có mức độ INFO/WARN/ERROR, loại cảnh báo, nguồn chính xác, ngày theo UTC+7, tìm nội dung và phân trang. Bộ phân loại đọc nội dung log cũ, giữ nguyên thông báo gốc; đây là phân loại theo quy tắc, không thay đổi mức độ sự kiện đã ghi.

GET /api/admin/logs nhận level, category, source, date hoặc preset (today/3days/7days/all), q, page và limit (1–500). GET /api/admin/logs/export dùng cùng bộ lọc, xuất tối đa 10.000 bản ghi CSV. Các tuyến cũ /api/logs và /api/export-logs vẫn được bảo vệ và dùng chung bộ lọc. Trang yêu cầu phiên admin; API/CSV yêu cầu quyền admin, không cho cache. Nginx xóa X-Admin-Key từ yêu cầu qua proxy, chỉ phiên đăng nhập hợp lệ được dùng từ web. Công khai website vẫn tuân theo trạng thái bật/tắt tunnel hiện tại.

Thông báo loại tin của các adapter Việt Nam ghi rõ mã lý do: JOB_EXPIRED (kèm hạn tuyển và ngày đăng), JOB_TOO_OLD, MISSING_SOURCE_DATE, MISSING_JOBPOSTING hoặc TITLE_MISMATCH. JobsGO Việc Nhanh không có JSON-LD vẫn được đọc ngày trong header riêng của tin để chẩn đoán hết hạn/tuổi tin; không lấy ngày từ phần việc liên quan. Trang còn mô tả không chứng minh tin còn hạn tuyển. Nhật ký cũ giữ nguyên; kiểm tra lại ghi bản ghi mới và tham chiếu ID cũ. Bộ lọc phân biệt Tin hết hạn tuyển, Liên kết lỗi, Ngày đăng / tin quá cũ và Dữ liệu nguồn / cấu trúc.

## Kết quả so khớp CV

Chatbot góc phải có thêm chế độ model hội thoại Qwen3 chạy cục bộ qua Ollama trên VM4,
tách riêng với model embedding CV. Mặc định chưa bật để Web vẫn chạy khi VM4 chưa cài.
Hướng dẫn cài, kiểm tra suy luận thật và bật trên VM1: [CHATBOT-LOCAL.md](deploy/CHATBOT-LOCAL.md).
Nhóm dùng model huấn luyện sẵn, chưa fine-tune; tin/lương/số liệu vẫn do Web lấy từ DB.

Web đánh giá CV bằng bộ quy tắc nội bộ (`local_evidence`), hoạt động cả khi máy AI tắt. Chuẩn hóa tên gọi/viết tắt Việt–Anh theo danh mục, phân biệt kỹ năng đã nêu, đang học và phủ định; chứng chỉ liên quan chỉ hỗ trợ một phần. Danh mục tương đương có giới hạn, không tự hiểu mọi cách diễn đạt. Nhận xét CV gồm nội dung rõ/chưa rõ, bằng chứng thực hành, kinh nghiệm, chứng chỉ và gợi ý bổ sung. Không chấm tuổi, giới tính hoặc ngoại hình.

Điểm mỗi tin là mức đáp ứng có trọng số trên các tiêu chí nhận diện: yêu cầu bắt buộc nặng hơn ưu tiên. Thẻ giải thích tiêu chí, trích đoạn CV/JD và thông tin cần xác nhận; kỹ năng bổ sung không bị trừ điểm. Điểm không phải xác suất trúng tuyển, không xác minh chứng chỉ hay chất lượng thực hành. Yêu cầu ngoài khả năng quy tắc được ghi cần đối chiếu thủ công. Chỉ gợi ý tin đủ liên quan với mục tiêu/ngành; không đủ căn cứ thì không gán điểm tổng. API đối chiếu toàn bộ tin đang hiển thị hợp lệ, không giới hạn 200 tin; `jobs_compared` ghi số thực tế.

Khi container AI trên CPU đã nạp `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, Web có thể gọi `/similarities` qua `AI_SERVICE_URL` cho tối đa 40 ứng viên việc làm. Mô hình có thể tải cache từ Hugging Face; CV không gửi tới dịch vụ suy luận cloud. Độ tương đồng ngữ nghĩa chỉ bổ trợ khi cùng mức đáp ứng tiêu chí, hiển thị riêng và không làm tăng điểm đáp ứng. Nếu AI cũ/chưa chạy hoặc không nạp được mô hình, Web tiếp tục trả đánh giá quy tắc. Giao diện thể hiện phương pháp thực tế qua `engine`.
