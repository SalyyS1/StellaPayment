## Stella Payment Bot

Discord bot tích hợp PayOS, FastAPI webhook và MongoDB để tạo QR thanh toán, nhận callback và ghi nhận giao dịch.

### Tính năng chính
- Slash commands: `/payment`, `/cancelpayment`, `/status`, `/list`.
- Tạo QR/link PayOS và theo dõi hóa đơn đang chờ.
- Nhận webhook PayOS qua FastAPI (`POST /api/payos`).
- Lưu giao dịch vào MongoDB, phân trang danh sách khách hàng theo tổng chi tiêu.

### Yêu cầu hệ thống
- Python 3.10+
- MongoDB (MongoDB Atlas hoặc self-host)
- Token Discord Bot
- Tài khoản PayOS (Client ID, API Key, Checksum Key)

### Cài đặt
bash
pip install -r requirements.txt


### Cấu hình môi trường (.env)
Tạo file `.env` tại thư mục gốc dự án (hoặc dùng mẫu `.env` kèm theo) với các biến sau:

DISCORD_TOKEN=your_discord_bot_token
MONGO_URI=mongodb+srv://user:pass@cluster/dbname?retryWrites=true&w=majority

PAYOS_CLIENT_ID=your_payos_client_id
PAYOS_API_KEY=your_payos_api_key
PAYOS_CHECKSUM_KEY=your_payos_checksum_key


Tùy chọn (khuyến nghị đưa vào ENV thay vì hardcode):

# Gợi ý nếu muốn cấu hình qua ENV (code hiện đang hardcode)
# GUILD_ID=123456789012345678
# LOG_CHANNEL_ID=123456789012345678
# CUSTOMER_ROLE_ID=123456789012345678


### Chạy ứng dụng
bash
python main.py

Bot sẽ chạy cùng FastAPI trên `0.0.0.0:19131`.

### Cấu hình Webhook PayOS
- URL: `http(s)://<domain_or_ip>:19131/api/payos`
- Phương thức: POST
- Đảm bảo cổng 19131 được mở ra internet hoặc dùng reverse proxy.
- Bot xác minh chữ ký của mọi webhook bằng `PAYOS_CHECKSUM_KEY`. Webhook sai chữ ký, hoặc khi biến này trống hay sai, sẽ bị từ chối (HTTP 400) và giao dịch không được ghi nhận. Lý do được ghi ở console.
- Nếu số tiền nhận được khác với hóa đơn đang chờ, bot không ghi nhận giao dịch mà báo vào kênh log để staff kiểm tra.
- Bot chỉ báo thành công cho PayOS (HTTP 200) sau khi giao dịch đã được lưu vào MongoDB. Nếu chưa lưu được, bot trả về HTTP 503 và báo vào kênh log.
- Mỗi mã đơn chỉ được ghi nhận một lần, kể cả khi PayOS gửi lại webhook. Nếu một đơn nhận thêm một chuyển khoản khác, hoặc không tìm thấy hóa đơn của giao dịch, bot báo vào kênh log và không ghi nhận.
- Hóa đơn đã huỷ hoặc hết hạn mà vẫn được thanh toán thì giao dịch vẫn được ghi nhận, kèm cảnh báo trong kênh log.

### Sử dụng lệnh
- `/payment user amount`: tạo QR cho người dùng chỉ định, gửi embed vào kênh hiện tại. Nếu PayOS không trả lời trong 30 giây hoặc không gửi được QR vào kênh, bot báo lỗi; hóa đơn không gửi được QR sẽ được huỷ trên PayOS.
- `/cancelpayment order_code`: huỷ hóa đơn đang chờ theo mã đơn, trên cả PayOS để QR đã lưu không còn thanh toán được. Nếu PayOS không xác nhận việc huỷ, hóa đơn được giữ nguyên và bot báo lỗi.
- `/status`: xem ping, RAM, uptime.
- `/list`: liệt kê top khách hàng theo tổng chi tiêu.

### Lệnh thống kê & top
- `/top <ngày|tuần|tháng> [limit]`:
  - Hiển thị top 5-10 người donate nhiều nhất trong khoảng thời gian.
  - Có huy hiệu vui: 🥇🥈🥉 cho top 1-3.
- `/history <ngày|tuần|tháng>`:
  - Lịch sử donate của chính bạn (ephemeral), gồm tổng số tiền và đến 20 giao dịch gần nhất.
- `/myrank`:
  - Xem thứ hạng donate của bạn trong tháng hiện tại.
- `/daily`:
  - Tổng donate (server) trong hôm nay.
- `/serverstats <ngày|tuần|tháng>`:
  - Tổng doanh thu và số giao dịch trong kỳ.
- `/compare @user <ngày|tuần|tháng>`:
  - So sánh donate giữa bạn và người khác trong kỳ.

### Lệnh quản trị
- `/resetstats <ngày|tuần|tháng>`: Reset thống kê trong kỳ (xóa giao dịch của kỳ đó).
- `/check @user`: Xem tổng donate và lịch sử gần nhất của một người dùng.
- `/export <tháng> [năm]`: Xuất file CSV lịch sử giao dịch của tháng.

### Bảo mật & riêng tư
- Không lưu thông tin thẻ/tài khoản PayOS. DB lưu giao dịch (mã đơn, `user_id` Discord, `amount`, `timestamp`) trong `payments` và hóa đơn (mã đơn, ID người tạo, người thanh toán, kênh, tin nhắn, số tiền, hạn, trạng thái, mã giao dịch) trong `invoices`.
- Hạn chế chia sẻ token. Nếu lộ, hãy regenerate trên Discord Developer Portal.
- Nội dung chuyển khoản là mã đơn. Dịch vụ `pastes.dev` chỉ còn được đọc cho các hóa đơn tạo trước khi hóa đơn được lưu trong MongoDB.

### Chạy kiểm thử
bash
pip install -r requirements-dev.txt
python -m pytest

Kiểm thử dùng dữ liệu giả, không kết nối Discord, MongoDB hay PayOS.

### Khắc phục sự cố
- Kiểm tra biến môi trường: `echo $Env:DISCORD_TOKEN` (PowerShell)
- Kiểm tra kết nối MongoDB và URI.
- Xem log trong kênh log Discord (ID được cấu hình trong code) và console.

### Tác giả & Đóng góp
- Tác giả bot Discord: `\_karisan\_`
- Người hỗ trợ thêm tính năng: `Saly`

### License
MIT (nếu không có yêu cầu khác).
