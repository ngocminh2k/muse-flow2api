# Gọi API Google Flow qua Muse2API

Dùng gateway `127.0.0.1:18610` trên máy chạy Muse2API. Nếu phần mềm ở máy khác, thay địa chỉ bằng URL HTTPS của gateway. Cổng 18701 và FLOW_BRIDGE_TOKEN dành riêng cho bridge nội bộ.

**Quy tắc quan trọng nhất** — mỗi cảnh gửi một POST, lưu ngay `id`, sau đó chỉ GET theo ID. Video không hỗ trợ chống tạo trùng bằng `Idempotency-Key`. Gửi lại POST lúc đang chờ có thể tạo hai video và tính phí hai lần.

## 1. Kết nối và kiểm tra trước khi tạo

Đặt biến môi trường `MUSE2API_KEY` của phần mềm bằng API key của gateway. Mỗi request dùng `Authorization: Bearer <API_KEY>` hoặc `x-api-key: <API_KEY>`. POST dùng `Content-Type: application/json; charset=utf-8`.

Chạy các ví dụ PowerShell trong cùng một phiên. Lệnh này chỉ đọc danh sách model.

```powershell
$api = 'http://127.0.0.1:18610/v1'
$headers = @{ Authorization = "Bearer $env:MUSE2API_KEY" }
$jsonType = 'application/json; charset=utf-8'
(Invoke-RestMethod -Uri "$api/models" -Headers $headers).data.id | Where-Object { $_ -like 'flow-*' }
```

Cần thấy `flow-image` và `flow-video`. Chọn ít nhất một tài khoản trong trang quản trị. Nếu SDK đã thêm `/v1` thì chỉ cấu hình URL gốc một lần.

| Thao tác | Ảnh | Video |
|---|---|---|
| Tạo task | POST /v1/images/tasks → 202 | POST /v1/videos → 200 |
| Xem trạng thái | GET /v1/images/tasks/{id} | GET /v1/videos/{id} |
| Tải kết quả | GET /v1/images/tasks/{id}/content | GET /v1/videos/{id}/content |

## 2. Tạo video từ ảnh PNG

Ví dụ này **có thể tiêu 6 credit**. Đặt ảnh thật tại `ref.png`. Bỏ trường `images` và dòng đọc ảnh khi tạo video chỉ từ văn bản.

```powershell
$png = [Convert]::ToBase64String([IO.File]::ReadAllBytes((Resolve-Path -LiteralPath .\ref.png).Path))
$body = @{
    model = 'flow-video'
    prompt = 'Use the attached image as the first frame. The boat moves downstream, leaving ripples. One continuous tracking shot.'
    images = @("data:image/png;base64,$png")
    duration = 6
    aspect_ratio = '16:9'
    resolution = '360p'
    profile = 'auto'
    timeout = 600
} | ConvertTo-Json -Depth 5
$endpoint = "$api/videos"
$job = Invoke-RestMethod -Method Post -Uri $endpoint -Headers $headers -ContentType $jsonType -Body $body
$job.id
```

JSON tương đương sau khi bỏ ảnh tham chiếu, dùng trực tiếp với client HTTP.

```json
{
  "model": "flow-video",
  "prompt": "A small wooden boat moves downstream, leaving ripples. One continuous tracking shot.",
  "duration": 6,
  "aspect_ratio": "16:9",
  "resolution": "360p",
  "profile": "auto",
  "timeout": 600
}
```

| Trường | Cách gửi |
|---|---|
| model | Ghi rõ `flow-video` hoặc `flow-image`. Bỏ trống trường này sẽ dùng model Muse mặc định. |
| prompt | Chuỗi có nội dung, tối đa 15.000 ký tự. Mô tả chuyển động của chủ thể và máy quay nếu dùng ảnh làm đầu vào. |
| duration | Số nguyên 3–10 giây, mặc định 5. Nhánh Flow bỏ qua `seconds`. |
| aspect_ratio | Video nhận `16:9` hoặc `9:16`. Ảnh nhận thêm `1:1`, `4:3`, `3:4`. Mặc định ngang. Dùng `aspect_ratio` thay cho `ratio`. |
| resolution | Video nhận `360p` hoặc `720p`. Nếu cả resolution và size đều không chỉ định độ phân giải, mặc định **720p**. |
| size | Có thể bỏ. Video nhận `640x360`, `360x640`, `1280x720`, `720x1280`, tỉ lệ hoặc độ phân giải hợp lệ. aspect_ratio và resolution được ưu tiên riêng từng trường. |
| profile | `auto` hoặc bỏ trường để tự chọn. Tên cụ thể phải nằm trong danh sách đã chọn và sẽ khóa task vào tài khoản đó. |
| timeout | Thời gian xử lý tính bằng giây. Ảnh 10–600, video 10–1800. Hàng chờ có thể kéo dài thêm. |
| images | Mảng data URL theo thứ tự hoặc URL HTTPS công khai mà gateway tải được. Dùng đúng MIME của file, ví dụ JPEG dùng `data:image/jpeg;base64,`. Không gửi đường dẫn ổ đĩa, URL blob của trình duyệt hoặc ghép cả `image` và `images`. |
| videos, video_mode | Sửa clip dùng `videos` chứa một video và `video_mode: "edit"`. Nối tiếp dùng `"extend"`. Với ảnh → video, bỏ cả hai trường. |

Tổng cộng tối đa 4 tệp ảnh/video, 40 MiB mỗi tệp, 100 MiB sau giải mã cho cả request. Gateway kiểm tra tệp trước khi nhận task. Flow vẫn có thể từ chối upload sau khi gateway cấp ID.

Bridge dự tính video thông thường theo 1 credit/giây ở 360p và 3 credit/giây ở 720p. Clip 6 giây tương ứng 6 hoặc 18 credit. Giá sửa và nối clip phụ thuộc vào báo giá của Flow.

## 3. Theo dõi task và tải kết quả

Ví dụ phản hồi tạo video rút gọn

```json
{"id":"task_example","task_id":"task_example","object":"video.task","status":"queued","progress":10}
```

Chạy đoạn sau sau khi tạo video hoặc ảnh. Khi mở lại phần mềm, khôi phục `$endpoint` và `$id` đã lưu rồi tiếp tục từ dòng `$uri`.

```powershell
$id = $job.id
$uri = "$endpoint/$id"
$until = (Get-Date).AddMinutes(30)
do {
    $task = Invoke-RestMethod -Uri $uri -Headers $headers -ErrorAction Stop
    if ($task.status -eq 'completed') { break }
    if ($task.status -notin @('queued','processing')) { throw "$id $($task.status) $($task.error)" }
    if ((Get-Date) -ge $until) { throw "Giữ ID $id để tiếp tục GET sau" }
    Start-Sleep -Seconds 5
} while ($true)
Invoke-WebRequest -UseBasicParsing -Uri "$uri/content" -Headers $headers -OutFile "$id.download" -ErrorAction Stop
```

Đổi đuôi tệp theo Content-Type hoặc tên trong Content-Disposition. Video trả MP4. Có thể dùng `url` của video hoặc `data[0].url` của ảnh khi client truy cập được URL đó. Dùng `status` để quyết định khi nào tải. `progress` chỉ là mốc xử lý.

## 4. Tạo ảnh bất đồng bộ

```powershell
$endpoint = "$api/images/tasks"
$imageHeaders = $headers.Clone()
$imageHeaders['Idempotency-Key'] = [guid]::NewGuid().ToString()
$body = @{
    model = 'flow-image'
    prompt = 'A small wooden boat on a misty river at dawn'
    aspect_ratio = '16:9'
    profile = 'auto'
    response_format = 'url'
    timeout = 240
} | ConvertTo-Json
$job = Invoke-RestMethod -Method Post -Uri $endpoint -Headers $imageHeaders -ContentType $jsonType -Body $body
$job.id
```

Tiếp tục bằng bước 3. Lưu khóa cùng nội dung request trước khi POST. Nếu mất phản hồi tạo ảnh, gửi lại cùng khóa và cùng nội dung để nhận lại task. Khóa tối đa 256 ký tự. Dùng khóa mới khi chủ động tạo ảnh mới. Endpoint đồng bộ `POST /v1/images/generations` trả kết quả trực tiếp, thích hợp khi client có thể chờ kết nối lâu.

## 5. Xử lý lỗi và tránh tạo trùng

Phân biệt lỗi HTTP ngay khi POST (`error.message`) với lỗi sau khi đã có ID. GET có thể trả **HTTP 200** kèm `{"status":"failed","error":"Flow bridge: ..."}`. Trường `error` của task thường là chuỗi và có thể thiếu mã HTTP gốc.

| Dấu hiệu | Hành động của phần mềm gọi |
|---|---|
| 400, 422 | Kiểm tra tên trường, kiểu dữ liệu, thời lượng, MIME và số tệp. Sửa request trước khi gửi lại. |
| 401, 409 | Kiểm tra API key hoặc khóa chống trùng của ảnh dùng sai nội dung. |
| 402, not enough credits | Chờ reset credit hoặc chọn cấu hình phù hợp. Không tự hạ chất lượng nếu chưa được người dùng đồng ý. |
| 429, busy | Giảm số task đồng thời. Khi GET lỗi tạm thời, thử lại GET sau 5, 10, 20 rồi 30 giây với cùng ID. |
| 503, resting | Tạm ngừng gửi vào tài khoản này theo số phút báo về. Auto có thể dùng tài khoản khác đủ điều kiện. |
| High demand lúc upload | Bridge cho tài khoản nghỉ cứng 15 phút với cả ảnh và video khi nhận diện được lỗi upload quá tải. Thời gian nghỉ nằm trong RAM. |
| Something went wrong | Khi bridge xác nhận lỗi sau xử lý thử lại, tài khoản nghỉ mặc định 60 phút. |
| Failed to upload | Kiểm tra ảnh thật và thử thủ công một lần. Dừng gửi hàng loạt nếu lỗi lặp. Chỉ riêng thông báo này chưa xác định được nguyên nhân. |
| 502, 504, mất kết nối sau POST video | Nếu có ID, tiếp tục GET. Nếu thiếu ID hoặc chưa rõ đã trừ credit, đối chiếu lịch sử task và Flow trước khi tạo lại. |

Khi chẩn đoán, bắt đầu với một cảnh và một task đang chạy. Ghi mã cảnh, số lần gửi, thời gian, ID, model, duration, resolution, aspect_ratio, profile yêu cầu, profile thực tế, MIME và số byte tệp. Loại API key, base64 và URL có chữ ký khỏi log. Cùng prompt có thể dùng ảnh khác nhau, nên đối chiếu cả mã cảnh và tệp nguồn trước khi kết luận có gửi trùng.
