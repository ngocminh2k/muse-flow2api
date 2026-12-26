# Tài liệu API — MUSE-FLOW2API

Tài liệu tham chiếu đầy đủ để tích hợp **Muse.ai** (`muse-spark`, `muse-image`, `muse-video`) và **Google Flow** (`flow-image`, `flow-video`) chỉ bằng HTTP REST API.

---

## 1. Thông tin kết nối nhanh (TL;DR)

| Hạng mục | Giá trị |
|---|---|
| **Base URL mặc định** | `http://127.0.0.1:18610` (hoặc `http://127.0.0.1:18610/v1` cho OpenAI SDK) |
| **Xác thực** | Header `Authorization: Bearer <MUSE2API_KEY>` **hoặc** `x-api-key: <MUSE2API_KEY>` |
| **Lấy API Key ở đâu** | Biến `MUSE2API_KEY` trong file `.env` (tự sinh khi chạy `setup.bat`) |
| **Endpoint không cần Auth** | `GET /healthz`, `GET /readyz`, `GET /v1/media/{name}`, `GET /v1/media/{name}/thumbnail` |

### Bảng tổng hợp Models

| Model ID | Nguồn | Endpoint | Kiểu trả về | Ghi chú chính |
|---|---|---|---|---|
| `flow-image` | Google Flow | `POST /v1/images/generations`, `POST /v1/images/edits`, `POST /v1/images/tasks` | Sync hoặc Async | Tỉ lệ `16:9`, `9:16`, `1:1`, `4:3`, `3:4`. Hỗ trợ tối đa **4 ảnh hoặc video tham chiếu** (tối đa 40 MiB/tệp, tổng 100 MiB). |
| `flow-video` | Google Flow | `POST /v1/videos` → poll `GET /v1/videos/{id}` | **Async** (task polling) | `3–10` giây (mặc định `5`), `360p`/`720p`, `16:9`/`9:16`. Tiêu thụ Flow credits. Hỗ trợ tối đa **4 ảnh hoặc video tham chiếu** (không nhận audio/PDF) và `video_mode` để sửa / nối dài video. |
| `muse-image` / `muse-image-2.0` | Muse.ai | `POST /v1/images/generations`, `/v1/images/edits`, `/v1/images/tasks` | Sync hoặc Async | Hỗ trợ tới 10 tư liệu tham chiếu. |
| `muse-video` / `muse-video-2.0` | Muse.ai | `POST /v1/videos` → poll `GET /v1/videos/{id}` | **Async** (task polling) | `4–30` giây, 6 tỉ lệ (`21:9`, `16:9`, `4:3`, `1:1`, `3:4`, `9:16`), có âm thanh, hỗ trợ `@Image1`/`@Video1`/`@Audio1` và `video_mode`. |
| `muse-spark` | Muse.ai | `POST /v1/chat/completions`, `/v1/responses`, `/v1/messages` | Sync hoặc SSE Stream | Chấp nhận các bí danh OpenAI/Anthropic (`gpt-4o`, `claude-sonnet-4`, `gemini-2.5-pro`, ...). |

### Tóm tắt các Endpoint chính

| Method | Path | Mục đích |
|---|---|---|
| `GET` | `/healthz` | Kiểm tra server đang sống |
| `GET` | `/readyz` | Trạng thái tài khoản Muse, hàng đợi, Rust worker |
| `GET` | `/v1/models` | Danh sách model và danh sách Flow `profiles` đang bật |
| `POST` | `/v1/images/generations` | Tạo ảnh (`flow-image`, `muse-image`, `muse-image-2.0`) |
| `POST` | `/v1/images/edits` | Sửa ảnh / image-to-image (`flow-image` và `muse-image*`, hỗ trợ multipart và JSON) |
| `POST` | `/v1/images/tasks` | Tạo tác vụ ảnh bất đồng bộ (`flow-image` và `muse-image*`, hỗ trợ `Idempotency-Key`) |
| `GET` | `/v1/images/tasks/{task_id}` | Tra cứu trạng thái tác vụ ảnh |
| `GET` | `/v1/images/tasks/{task_id}/content` | Tải trực tiếp file ảnh thành phẩm |
| `POST` | `/v1/videos` *(bí danh `/v1/videos/generations`)* | Tạo tác vụ video (`flow-video`, `muse-video`, `muse-video-2.0`) |
| `GET` | `/v1/videos/{task_id}` *(bí danh `/v1/videos/generations/{task_id}`)* | Poll trạng thái & lấy URL video |
| `GET` | `/v1/videos/{task_id}/content` | Tải trực tiếp file `video/mp4` |
| `GET` | `/v1/media/{name}` | Tải file ảnh/video đã lưu |
| `GET` | `/v1/media/{name}/thumbnail` | Lấy ảnh thumbnail JPEG của video |
| `POST` | `/v1/chat/completions` | Chat chuẩn OpenAI (hỗ trợ SSE streaming & vision) |
| `POST` | `/v1/responses` | OpenAI Responses API |
| `POST` | `/v1/messages` | Anthropic Messages API (hỗ trợ SSE streaming) |
| `GET` / `PUT` | `/admin/flow/profiles` | Xem / chọn danh sách profile `ego lite` cho Google Flow |
| `GET` / `PUT` | `/admin/flow/settings` | Xem / bật tắt xóa logo Gemini và tự chấp nhận điều khoản tải lên (cả hai mặc định tắt) |
| `POST` | `/mcp` | MCP Server (JSON-RPC 2.0, bật qua `MUSE2API_MCP_ENABLED=1`) |

---

## 2. Kiểm tra hệ thống & Danh sách Model

### `GET /healthz`
Không cần xác thực.
```json
{"status": "ok", "time": 1766600000}
```

### `GET /readyz`
Không cần xác thực. Trả về số tài khoản Muse đang bật/bận/rảnh, số tác vụ trong hàng đợi và trạng thái `rust_worker`.

### `GET /v1/models`
Cần xác thực. Với hai model Google Flow (`flow-image`, `flow-video`), server trả thêm trường `profiles` (danh sách tên profile đang được tick và sẵn sàng) hoặc `profiles_error` nếu bridge chưa chạy.

```json
{
  "object": "list",
  "data": [
    {"id": "muse-spark", "object": "model", "owned_by": "muse", "description": "..."},
    {"id": "muse-image", "object": "model", "owned_by": "muse", "description": "..."},
    {"id": "muse-video", "object": "model", "owned_by": "muse", "description": "..."},
    {"id": "muse-image-2.0", "object": "model", "owned_by": "muse", "description": "..."},
    {"id": "muse-video-2.0", "object": "model", "owned_by": "muse", "description": "..."},
    {
      "id": "flow-image",
      "object": "model",
      "owned_by": "google",
      "profiles": ["flow_01", "flow_02"],
      "description": "Google Flow: one text-to-image via the host bridge (tools/flow_bridge.py)"
    },
    {
      "id": "flow-video",
      "object": "model",
      "owned_by": "google",
      "profiles": ["flow_01", "flow_02"],
      "description": "Google Flow: one text-to-video (spends Flow credits) via the host bridge"
    }
  ]
}
```

---

## 3. Tạo ảnh

### `POST /v1/images/generations`

#### Request Body (JSON)

| Trường | Kiểu | Mặc định | Mô tả |
|---|---|---|---|
| `prompt` | `string` | *(bắt buộc)* | Mô tả ảnh cần tạo (tối đa 15000 ký tự với `flow-image`). |
| `model` | `string` | `"muse-image"` | `"flow-image"`, `"muse-image"`, `"muse-image-2.0"` (hoặc bí danh `dall-e-3`, `gpt-image-1`, `flux`, ...). |
| `size` | `string \| null` | `null` | Tỉ lệ hoặc kích thước. Với `flow-image`: nhận `16:9`, `9:16`, `1:1`, `4:3`, `3:4` (hoặc `1280x720`, `1920x1080`, `720x1280`, `1080x1920`, `1024x1024`, `landscape`, `portrait`, `square`; mặc định `16:9`). |
| `aspect_ratio` | `string \| null` | `null` | Tỉ lệ khung hình (ưu tiên cùng `size`). |
| `response_format` | `string` | `"url"` | `"url"` (trả đường dẫn `/v1/media/...`) hoặc `"b64_json"` (trả base64 trực tiếp). |
| `output_format` | `string \| null` | `null` (`"auto"`) | Chuyển đổi định dạng ảnh đầu ra: `"auto"` (giữ nguyên gốc), `"png"`, `"jpeg"` (bí danh `"jpg"`), `"webp"`. Giúp thống nhất định dạng giữa Muse (`webp`) và Google Flow (`png`). Khi chuyển ảnh có alpha sang `jpeg`, nền trong suốt tự được lấp màu trắng. |
| `output_compression` | `int \| null` | `90` | Chất lượng nén (`1`–`100`) khi `output_format` là `"jpeg"` hoặc `"webp"`. |
| `background` | `string \| null` | `null` (`"auto"`) | `"auto"`, `"transparent"` (tạo ảnh **không nền** — với `flow-image` sử dụng Google Flow **Nano Banana 3** trả về **RGBA PNG độ phân giải gốc** có kênh alpha trong suốt thật; tự đặt `output_format: "png"` nếu bỏ trống và trả `400` nếu chọn `jpeg`), hoặc `"opaque"`. |
| `timeout` | `int \| null` | `240` | Thời gian chờ tối đa (giây, từ `10` đến `600`). |
| `profile` | `string \| null` | `null` (`"auto"`) | **Chỉ dùng cho `flow-image`**. `"auto"` / bỏ trống để tự chọn & tự đổi profile khi hết tín dụng/chưa đăng nhập; hoặc truyền đúng tên một profile đang bật (lấy từ `GET /v1/models`). |
| `async` | `bool` | `false` | Nếu `true`, trả HTTP `202` kèm `task_id` để poll tại `/v1/images/tasks/{id}`. `flow-image` có tối đa `128` tác vụ Flow chưa xong (tính riêng, không chung `max_concurrency` của Muse); vượt quá trả `429`. |
| `images` | `array \| null` | `null` | Danh sách URL công khai hoặc Data URL (`data:image/...;base64,...`, `data:video/...;base64,...`) làm tư liệu tham chiếu (bí danh: `reference_images`, `image_urls`, `character_images`, `videos`). `muse-image*` nhận tối đa 10 tư liệu; `flow-image` nhận tối đa **4 tệp ảnh/video** (`png`/`jpeg`/`webp`/`gif`/`heic`/`heif`/`avif`/`mp4`/`mov`/`m4v`/`3gp`/`avi`/`webm`, 40 MiB/tệp, tổng 100 MiB; trả `400` nếu kèm audio/PDF). |
| `extra` | `string \| null` | `null` | Ghi chú bổ sung cho prompt (chỉ `muse-image*`). |

#### Response (`200 OK` — Sync)

Khi `response_format: "url"`:
```json
{
  "created": 1766600123,
  "data": [
    {
      "revised_prompt": "A cinematic sunrise over Ha Long Bay",
      "url": "http://127.0.0.1:18610/v1/media/e40a41970a4e402bb936334fe300cae6.png",
      "size": "16:9",
      "kind": "image",
      "output_format": "png",
      "bytes": 1335379,
      "profile": "flow_01"
    }
  ]
}
```
*(Trường `profile` chỉ có mặt khi dùng `flow-image`. Nếu `response_format: "b64_json"`, trường `url` được thay bằng `b64_json`.)*

### `POST /v1/images/edits` (Muse & Google Flow)
Chấp nhận cả `multipart/form-data` (trường file `image` / `image[]`, có thể lặp nhiều lần; hỗ trợ thêm `profile`, `output_format`, `output_compression`, `background`) lẫn `application/json`. Trả cùng cấu trúc JSON như `/v1/images/generations`.
- Với `model: "flow-image"`: hỗ trợ cả **ảnh và video tham chiếu** (tối đa **4 tệp**, 40 MiB/tệp, tổng 100 MiB; hỗ trợ `async: true`, không nhận audio/PDF).

```bash
# Tạo ảnh không nền (transparent PNG) bằng Google Flow Nano Banana 3
curl -X POST "http://127.0.0.1:18610/v1/images/generations" \
  -H "Authorization: Bearer $MUSE2API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "flow-image",
    "prompt": "A cute red apple icon",
    "size": "1:1",
    "background": "transparent",
    "output_format": "png"
  }'

# Sửa ảnh qua Google Flow bằng multipart/form-data và ép xuất WebP
curl -X POST "http://127.0.0.1:18610/v1/images/edits" \
  -H "Authorization: Bearer $MUSE2API_KEY" \
  -F "model=flow-image" \
  -F "prompt=Đổi bối cảnh sang bãi biển lúc hoàng hôn, giữ nguyên nhân vật" \
  -F "size=16:9" \
  -F "output_format=webp" \
  -F "output_compression=90" \
  -F "profile=auto" \
  -F "image=@portrait.png"
```

### Tác vụ ảnh bất đồng bộ (Chỉ Muse)
- `POST /v1/images/tasks` (hỗ trợ header `Idempotency-Key` tối đa 256 ký tự) → trả `202 Accepted` với `{"id": "...", "task_id": "...", "object": "image.task", "status": "queued", "progress": 0, "created_at": ...}`.
- `GET /v1/images/tasks/{task_id}` → trả trạng thái (`queued` / `processing` / `completed` / `failed`); khi `completed` có thêm `url` và `data: [...]`.
- `GET /v1/images/tasks/{task_id}/content` → trả trực tiếp binary ảnh.

---

## 4. Tạo video (Async Task Polling)

Cả **`flow-video`** lẫn **`muse-video` / `muse-video-2.0`** đều chạy theo mô hình **tạo task → poll trạng thái → tải MP4**.

### Bước 1: Tạo task — `POST /v1/videos` *(hoặc `POST /v1/videos/generations`)*

#### Request Body (JSON)

| Trường | Kiểu | `flow-video` | `muse-video` / `muse-video-2.0` |
|---|---|---|---|
| `prompt` | `string` *(bắt buộc)* | Flow: tối đa 15000 ký tự | Hỗ trợ thẻ tham chiếu `@Image1`, `@Video1`, `@Audio1` |
| `model` | `string` | `"flow-video"` | `"muse-video"` hoặc `"muse-video-2.0"` |
| `duration` | `int \| null` | Số nguyên **`3` đến `10`** (mặc định `5`) | `4` đến `30` giây |
| `size` | `string \| null` | `16:9`, `9:16`, `360p`, `720p`, `1280x720`, `720x1280`, `640x360`, `360x640` (mặc định `16:9`, `720p`) | `21:9`, `16:9`, `4:3`, `1:1`, `3:4`, `9:16` hoặc `WxH` |
| `aspect_ratio` | `string \| null` | `"16:9"` hoặc `"9:16"` | 1 trong 6 tỉ lệ trên |
| `resolution` | `string \| null` | `"360p"` (`1 cr/s`) hoặc `"720p"` (`3 cr/s`, mặc định `"720p"`). Credit chỉ áp dụng cho `flow-video`, không chặn `flow-image`. | Mặc định 720p |
| `profile` | `string \| null` | `"auto"` / bỏ trống hoặc tên profile đang bật | Bỏ qua |
| `timeout` | `int \| null` | `10–600` giây (mặc định `600`) | `10–600` giây (mặc định `600`) |
| `images` / `videos` / `audios` / `files` | `array \| null` | Hỗ trợ tối đa **4 ảnh hoặc video tham chiếu** qua `images` / `videos` / `files` (`png`/`jpeg`/`webp`/`gif`/`heic`/`heif`/`avif`, `mp4`/`mov`/`m4v`/`webm`/`3gp`/`avi`, 40 MiB/tệp, tổng 100 MiB). Audio/tài liệu trả `400`. | Hỗ trợ tối đa 10 tư liệu (40 MiB/file, tổng 100 MiB) |
| `video_mode` | `string \| null` | Bỏ trống / `"auto"`: tạo video mới theo prompt. `"edit"` (`"restyle"`) hoặc `"extend"` (`"continue"`): xem bên dưới. | `"edit"` hoặc `"extend"` |

#### Sửa và nối dài video với `flow-video` (`video_mode`)

- `"edit"` / `"restyle"`: Flow sửa chính video tham chiếu theo `prompt`; `duration` không có tác dụng.
- `"extend"` / `"continue"`: Flow nối tiếp video tham chiếu thêm `duration` giây. File trả về gồm **video gốc rồi đến phần mới**.
- Trả `400` (chưa tạo task) khi yêu cầu không có **đúng 1 video tham chiếu** (có thể kèm thêm ảnh), hoặc khi `video_mode` là giá trị khác.
- Kết quả luôn là **720p**, kể cả khi yêu cầu `360p`.
- **Giá do Flow báo khi hỏi xác nhận**, không tính theo `1 cr/s` / `3 cr/s`. Ví dụ đo ngày 2026-12-25 ở `360p` (không phải công thức): tạo video 3 giây từ ảnh `3` credit, sửa video 3 giây `12` credit, nối thêm 3 giây `9` credit.
- Với mọi video Flow, nếu giá được hỏi cao hơn số dư vừa đọc, bridge từ chối (không tốn credit), chế độ `auto` chuyển sang profile khác; không còn profile nào thì task `failed` với lỗi `Not enough Flow credits`.

#### Response (`200 OK`)
```json
{
  "id": "a1b2c3d4e5f6",
  "task_id": "a1b2c3d4e5f6",
  "object": "video.task",
  "status": "queued",
  "progress": 10,
  "created_at": 1766600200
}
```

### Bước 2: Poll trạng thái — `GET /v1/videos/{task_id}` *(hoặc `GET /v1/videos/generations/{task_id}`)*

Gọi lặp lại mỗi **3–5 giây** cho tới khi `status` là `"completed"` hoặc `"failed"`.

Response khi hoàn tất:
```json
{
  "id": "a1b2c3d4e5f6",
  "kind": "video",
  "prompt": "Gió thổi nhẹ qua cánh đồng lúa chín lúc hoàng hôn",
  "status": "completed",
  "progress": 100,
  "profile": "flow_01",
  "url": "http://127.0.0.1:18610/v1/media/7f53ad2d0407433592fb036d230c9ee2.mp4",
  "video": {
    "url": "http://127.0.0.1:18610/v1/media/7f53ad2d0407433592fb036d230c9ee2.mp4"
  },
  "result": {
    "url": "http://127.0.0.1:18610/v1/media/7f53ad2d0407433592fb036d230c9ee2.mp4",
    "filename": "7f53ad2d0407433592fb036d230c9ee2.mp4",
    "bytes": 4218900,
    "kind": "video"
  }
}
```

Response khi thất bại:
```json
{
  "id": "a1b2c3d4e5f6",
  "kind": "video",
  "status": "failed",
  "profile": "flow_01",
  "error": "Flow bridge: profile flow_01: Flow did not start a generation: You don't have enough credits..."
}
```

### Bước 3: Tải file MP4
Có 2 cách:
1. Tải trực tiếp theo `task_id` (cần Auth): `GET /v1/videos/{task_id}/content` → `video/mp4`.
2. Tải theo `url` trong kết quả (không cần Auth): `GET /v1/media/{filename}`.

---

## 5. Hội thoại (Chat / Text)

### `POST /v1/chat/completions` (OpenAI Compatible)
- Hỗ trợ `stream: true` (SSE `chat.completion.chunk` kết thúc bằng `data: [DONE]`) và `stream: false`.
- Hỗ trợ tin nhắn đa phương thức (`image_url` trong mảng `content`).
- `model`: `"muse-spark"` hoặc bất kỳ tên model OpenAI/Anthropic quen thuộc nào (`gpt-4o`, `claude-sonnet-4`, `gemini-2.5-pro`, ...).

### `POST /v1/responses` (OpenAI Responses API)
- Nhận `input` (chuỗi hoặc mảng message), `instructions`, `stream`, `model`.

### `POST /v1/messages` (Anthropic Messages API)
- Chấp nhận `x-api-key` hoặc `Authorization: Bearer`.
- Nhận `model`, `system`, `messages`, `max_tokens`, `stream`.

---

## 6. Quản lý Profile Google Flow (Admin API)

### `GET /admin/flow/profiles`
Trả về danh sách trực tiếp tất cả profile từ `ego-browser` cùng trạng thái đã tick chọn và số credit Google Flow mới nhất (tự kiểm tra khi bridge nạp ego và sau mỗi lần tạo video):
```json
{
  "profiles": [
    {
      "id": "prof-1",
      "name": "flow_01",
      "isDefault": false,
      "selected": true,
      "missing": false,
      "credits": 50,
      "credits_limit": 50,
      "credits_reset_at": 1798250000,
      "credits_checked_at": 1798200000,
      "credits_error": null
    },
    {"id": "prof-2", "name": "flow_02", "isDefault": false, "selected": false, "missing": false},
    {"id": "prof-0", "name": "Default", "isDefault": true, "selected": false, "missing": false}
  ]
}
```
*(`isDefault: true` chỉ là profile `ego-browser` dùng gần nhất; vẫn tick chọn làm profile Flow được.)*

### `POST /admin/flow/credits`
Chủ động kiểm tra lại số dư credit hiện tại của các profile Flow đang được chọn trên `ego-browser` và trả về danh sách `profiles` đã cập nhật. *(Credit chỉ chặn `flow-video` theo mức `360p = 1 cr/s`, `720p = 3 cr/s`; không bao giờ chặn `flow-image`.)*

### `GET` / `PUT /admin/flow/settings`
Hai công tắc, **mặc định đều tắt**, bật tại thẻ **Tài khoản Flow** trên `/admin` hoặc qua `PUT` (gửi một hoặc cả hai, chỉ nhận `true` / `false`); lưu vào `data/flow_settings.json`:
```json
{"remove_logo": false, "accept_terms": false}
```
- `remove_logo`: bật thì xóa logo Gemini hiển thị khỏi ảnh/video Flow; tắt thì lưu đúng tệp Flow trả về (trước bước chuyển đổi định dạng nếu bạn yêu cầu).
- `accept_terms`: bật thì bridge tự chấp nhận điều khoản tải lên của Google; tắt thì khi Flow hỏi, job kết thúc với `needs_consent` (`503`) mà không bấm gì. Khi đó hãy mở https://flow.google.com bằng profile đó, thêm tệp và chấp nhận một lần (ảnh và video được hỏi riêng), hoặc bật công tắc. Ở chế độ `auto`, bridge chuyển sang profile tiếp theo.

### `PUT /admin/flow/profiles`
Cập nhật danh sách profile ID được phép dùng cho `flow-image` và `flow-video` (lưu vào `data/flow_profiles.json`):
```json
{
  "selected": ["prof-1", "prof-2"]
}
```

---

## 7. Ví dụ tích hợp sẵn sàng chạy

### Python (`requests`) — Tạo ảnh & video bằng Google Flow

```python
import time
import requests

BASE_URL = "http://127.0.0.1:18610"
API_KEY = "m2a_your_key_here"
HEADERS = {"Authorization": f"Bearer {API_KEY}"}


def generate_flow_image(
    prompt: str,
    size: str = "16:9",
    profile: str = "auto",
    images: list[str] | None = None,
) -> str:
    body = {
        "model": "flow-image",
        "prompt": prompt,
        "size": size,
        "response_format": "url",
        "profile": profile,
    }
    if images:
        body["images"] = images  # tối đa 4 URL công khai hoặc data:image/...;base64,...
    resp = requests.post(
        f"{BASE_URL}/v1/images/generations",
        headers=HEADERS,
        json=body,
        timeout=300,
    )
    resp.raise_for_status()
    return resp.json()["data"][0]["url"]


def generate_flow_video(
    prompt: str,
    duration: int = 5,
    size: str = "16:9",
    resolution: str = "720p",
    profile: str = "auto",
    images: list[str] | None = None,
    output_path: str = "output.mp4",
) -> str:
    # 1. Tạo task
    body = {
        "model": "flow-video",
        "prompt": prompt,
        "duration": duration,
        "size": size,
        "resolution": resolution,
        "profile": profile,
    }
    if images:
        body["images"] = images  # tối đa 4 ảnh/video tham chiếu (URL công khai hoặc data URL)
    create = requests.post(
        f"{BASE_URL}/v1/videos",
        headers=HEADERS,
        json=body,
        timeout=30,
    )
    create.raise_for_status()
    task_id = create.json()["task_id"]

    # 2. Poll cho đến khi xong
    while True:
        poll = requests.get(f"{BASE_URL}/v1/videos/{task_id}", headers=HEADERS, timeout=30)
        poll.raise_for_status()
        data = poll.json()
        if data["status"] == "completed":
            break
        if data["status"] == "failed":
            raise RuntimeError(data.get("error", "Video generation failed"))
        time.sleep(4)

    # 3. Tải file MP4
    video = requests.get(f"{BASE_URL}/v1/videos/{task_id}/content", headers=HEADERS, timeout=120)
    video.raise_for_status()
    with open(output_path, "wb") as f:
        f.write(video.content)
    return output_path
```

### Python (`openai` SDK)

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:18610/v1", api_key="m2a_your_key_here")

# Ảnh qua Google Flow (truyền profile qua extra_body nếu cần)
img = client.images.generate(
    model="flow-image",
    prompt="A neon cyberpunk street in Hanoi during light rain",
    size="16:9",
    extra_body={"profile": "auto"},
)
print(img.data[0].url)

# Chat qua Muse Spark
chat = client.chat.completions.create(
    model="muse-spark",
    messages=[{"role": "user", "content": "Chào bạn"}],
)
print(chat.choices[0].message.content)
```

### JavaScript / TypeScript (`fetch`)

```ts
const BASE_URL = "http://127.0.0.1:18610";
const API_KEY = process.env.MUSE2API_KEY!;
const headers = {
  Authorization: `Bearer ${API_KEY}`,
  "Content-Type": "application/json",
};

// 1. Tạo ảnh Flow (sync)
const imgRes = await fetch(`${BASE_URL}/v1/images/generations`, {
  method: "POST",
  headers,
  body: JSON.stringify({
    model: "flow-image",
    prompt: "Minimalist wooden desk by a rainy window",
    size: "16:9",
  }),
});
const imgData = await imgRes.json();
console.log("Image URL:", imgData.data[0].url);

// 2. Tạo video Flow (async polling)
const createRes = await fetch(`${BASE_URL}/v1/videos`, {
  method: "POST",
  headers,
  body: JSON.stringify({
    model: "flow-video",
    prompt: "Slow drone shot over terraced rice fields at golden hour",
    duration: 5,
    size: "16:9",
    resolution: "720p",
  }),
});
const { task_id } = await createRes.json();

while (true) {
  await new Promise((r) => setTimeout(r, 4000));
  const task = await (await fetch(`${BASE_URL}/v1/videos/${task_id}`, { headers })).json();
  if (task.status === "completed") {
    console.log("Video URL:", task.url);
    break;
  }
  if (task.status === "failed") {
    throw new Error(task.error);
  }
}
```

---

## 8. Mã lỗi HTTP & Lưu ý quan trọng khi tích hợp

| HTTP Status | Ý nghĩa | Cách xử lý |
|---|---|---|
| `400` | Tham số không hợp lệ (ví dụ: sai `size`/`duration`/`resolution`, chưa tick profile Flow nào, gửi quá 4 tệp tham chiếu hoặc kèm audio/PDF cho Flow, `video_mode` của `flow-video` sai hoặc không kèm đúng 1 video, vi phạm chính sách nội dung) | Kiểm tra `error.message` / `detail`; gọi `GET /v1/models` xem danh sách `profiles`. |
| `401` | Sai hoặc thiếu `MUSE2API_KEY` | Kiểm tra header `Authorization: Bearer ...` hoặc `x-api-key`. |
| `402` | Tài khoản Flow hết tín dụng (`not enough credits`) | Tick thêm profile còn tín dụng trong `/admin` hoặc nạp thêm credits. |
| `404` | Không tìm thấy `task_id` hoặc file media | Kiểm tra lại ID / file đã quá hạn `MUSE2API_MEDIA_RETENTION_DAYS`. |
| `409` | Dùng lại `Idempotency-Key` với payload khác (trên `/v1/images/tasks`) | Đổi `Idempotency-Key` mới cho request mới. |
| `429` | Hàng đợi Flow vượt quá `FLOW_MAX_QUEUE` / chờ hết `FLOW_QUEUE_TIMEOUT`, hoặc hàng đợi ảnh Muse đã đầy | Bridge chạy **song song** tới `FLOW_MAX_CONCURRENCY` (mặc định `4`) và tự xếp hàng FIFO tới `FLOW_MAX_QUEUE` (mặc định `128`). Nếu vẫn nhận `429`, giảm nhịp gửi hoặc tăng các biến `FLOW_MAX_*` trong `.env`. |
| `502` | Upstream Muse/Flow trả lỗi hoặc tạo thất bại | Đọc nội dung `error` và retry nếu là lỗi tạm thời. |
| `503` | Flow bridge chưa chạy / thiếu `FLOW_BRIDGE_TOKEN` / profile chưa đăng nhập Google Flow / Flow đòi chấp nhận điều khoản tải lên khi `accept_terms` đang tắt (`needs_consent`) / không có tài khoản Muse khả dụng | Chạy `run.bat` (hoặc `python tools/flow_bridge.py`), kiểm tra `FLOW_BRIDGE_TOKEN` trong `.env` và đăng nhập lại profile trong `ego lite`. |
| `504` | Quá thời gian chờ (`timeout`) | Tăng `timeout` (tối đa `600` giây) và kiểm tra trình duyệt `ego lite`. |

### Những điểm cần nhớ để tích hợp nhanh không bị vấp
1. **Chạy song song, giữ ấm TaskSpace & xếp hàng FIFO**: `tools/flow_bridge.py` chạy **song song nhiều job Flow cùng lúc** (mặc định `FLOW_MAX_CONCURRENCY=4`, tối đa `FLOW_MAX_PER_PROFILE=2` job mỗi profile), **giữ nguyên TaskSpace `ego-browser` đang mở** chừng nào hàng chờ vẫn còn (hoặc trong khoảng `FLOW_SPACE_IDLE_TTL=60` giây) để gửi trực tiếp job kế tiếp vào giao diện Flow mà không mất thời gian đóng/mở lại trình duyệt. Hàng đợi chờ FIFO hỗ trợ tới `FLOW_MAX_QUEUE=128` request; theo dõi trạng thái trực tiếp tại `GET http://127.0.0.1:18701/status`.
2. **Tự động xóa logo Gemini hiển thị (giữ nguyên SynthID)**: Mặc định **tắt**; khi bật `remove_logo` (thẻ **Tài khoản Flow** trên `/admin` hoặc `PUT /admin/flow/settings`), mọi ảnh (`flow-image`, cả RGB lẫn RGBA không nền) và video (`flow-video`) sinh từ Google Flow được tự động xóa sạch logo ngôi sao Gemini hiển thị bằng reverse alpha blending trước khi lưu và trả về (không chạm vào dấu chìm AI SynthID hay ảnh từ Muse).
3. **Đặt HTTP client timeout đủ dài cho `flow-image`**: Khi gọi `POST /v1/images/generations` với `flow-image` ở chế độ **đồng bộ** (không có `async: true`), hãy đặt timeout phía client tối thiểu `180–300` giây (tăng thêm nếu gửi lô lớn để có thời gian chờ trong hàng đợi).
4. **`flow-video` luôn là bất đồng bộ**: `POST /v1/videos` trả ngay `task_id`; bạn có thể gửi nhiều `POST /v1/videos` song song rồi poll từng `GET /v1/videos/{task_id}`.
5. **Kiểm tra nhanh trước khi gọi**: Gọi `GET /v1/models` — nếu mục `flow-image` có `"profiles": [...]` không rỗng và không có `profiles_error`, hệ thống Flow đã sẵn sàng 100%.
