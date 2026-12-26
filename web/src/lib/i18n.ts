import type { Lang } from "./types.ts"
import { sanitizeDisplayText } from "./utils.ts"

const LANG_STORE = "muse2api_lang"

export function loadInitialLang(): Lang {
  try {
    const v = localStorage.getItem(LANG_STORE)
    if (v === "vi" || v === "en") return v
  } catch {
    // Ignore storage errors
  }
  return "vi"
}

export function persistLang(lang: Lang): void {
  try {
    localStorage.setItem(LANG_STORE, lang)
  } catch {
    // Ignore storage errors
  }
}

const VI = {
  app_title: "muse2api: Quản trị",
  nav_group_core: "Quản lý",
  nav_group_activity: "Hoạt động",
  nav_group_tools: "Công cụ",
  tab_pool: "Tài khoản",
  tab_proxies: "Proxy",
  tab_tasks: "Tác vụ",
  tab_media: "Media",
  tab_play: "Studio",
  tab_docs: "Tài liệu",
  tab_settings: "Cài đặt",

  engine_rust: "Rust",
  engine_rust_browser: "Rust + Trình duyệt",
  engine_browser: "Trình duyệt",
  engine_idle: "Chờ",
  live_on: "Tự làm mới",
  live_paused: "Tạm dừng",

  auth_placeholder: "Dán API Key",
  auth_card_title: "Đăng nhập quản trị",
  auth_card_hint: "Nhập mật khẩu quản trị đã đặt (cũng hỗ trợ MUSE2API_KEY dự phòng).",
  auth_setup_title: "Đặt mật khẩu quản trị",
  auth_setup_hint: "Dùng để đăng nhập trang quản trị thay cho API Key, tự giữ phiên 30 ngày. Tối thiểu 4 ký tự.",
  auth_pin_label: "Mật khẩu",
  auth_pin_placeholder: "Nhập mật khẩu",
  auth_new_pin_label: "Mật khẩu mới",
  auth_confirm_pin_label: "Nhập lại mật khẩu",
  auth_current_pin_label: "Mật khẩu hiện tại",
  auth_login_btn: "Đăng nhập",
  auth_setup_btn: "Lưu và đăng nhập",
  auth_logout_btn: "Đăng xuất",
  auth_change_pw_title: "Mật khẩu quản trị",
  auth_change_pw_btn: "Cập nhật mật khẩu",
  auth_pw_mismatch: "Mật khẩu nhập lại không khớp",
  auth_pw_too_short: "Tối thiểu 4 ký tự",
  auth_pw_saved: "Đã cập nhật mật khẩu quản trị",
  auth_logged_out: "Đã đăng xuất",
  auth_wrong_secret: "Sai mật khẩu",
  boot_conn_error: "Không thể kết nối máy chủ muse2api",
  btn_retry: "Thử lại",
  auth_saved: "Đã đăng nhập",
  auth_verify_failed: "Không thể xác minh đăng nhập",

  stat_total: "Tổng",
  stat_ok: "Khả dụng",
  stat_bad: "Lỗi",
  stat_disabled: "Đã tắt",
  stat_media: "Media",
  stat_proxies: "Tổng proxy",
  stat_wg: "WireGuard",
  stat_bound: "Tài khoản gắn",
  stat_done: "Xong",
  stat_running: "Đang chạy",
  stat_queued: "Đang chờ",
  stat_failed: "Lỗi",

  auto_keepalive: "Tự gia hạn 15p",
  auto_keepalive_hint: "Tự gia hạn ngầm mỗi 15 phút (VM 48h và One-Tap) kết hợp xoay vòng đều (LRU). Nút Thử sẽ mở muse.ai thật để xác minh phiên.",

  btn_login_muse: "Đăng nhập Muse",
  btn_auto_import: "Tự động nhập",
  btn_import_cookie: "Nhập Cookie",
  btn_invites: "Mã mời",
  btn_keepalive_all: "Gia hạn tất cả",
  btn_keepalive_busy: "Đang gia hạn...",
  btn_add_proxy: "Thêm proxy",
  btn_test_all: "Kiểm tra tất cả",
  btn_auto_assign: "Tự gán proxy",
  btn_auto_assign_hint: "Phân bổ đều tài khoản chưa có proxy, tối đa {n} tài khoản mỗi proxy",
  label_max_acc_per_proxy: "Tối đa acc/proxy",
  btn_refresh: "Làm mới",
  btn_reset: "Đặt lại",
  btn_clear_all: "Xóa tất cả",
  btn_save: "Lưu",
  btn_cancel: "Hủy",
  btn_close: "Đóng",
  btn_copy: "Sao chép",
  btn_delete: "Xóa",
  btn_test: "Thử",
  btn_keepalive: "Gia hạn",
  btn_quota: "Hạn mức",
  btn_open_browser: "Mở trình duyệt",
  btn_proxy: "Proxy",
  btn_rename: "Đổi tên",
  btn_update_cookie: "Cập nhật Cookie",
  btn_reset_vm: "Reset VM",
  btn_clear_cooldown: "Gỡ tạm nghỉ",
  btn_select_all: "Chọn tất cả",
  btn_deselect_all: "Bỏ chọn",
  btn_show: "Hiện",
  btn_hide: "Ẩn",
  btn_rotate: "Tạo mới",
  btn_relogin: "Đăng nhập lại",

  search_accounts: "Tìm nhãn, ID, proxy, ghi chú...",
  search_tasks: "Tìm ID tác vụ, prompt...",
  filter_all: "Tất cả",
  filter_status_all: "Trạng thái: Tất cả",
  filter_kind_all: "Loại: Tất cả",
  status_ok: "Khả dụng",
  status_bad: "Lỗi",
  status_cooldown: "Tạm nghỉ",
  status_disabled: "Đã tắt",
  status_untested: "Chưa kiểm tra",
  status_missing_core: "Thiếu cookie",
  status_succeeded: "Hoàn thành",
  status_processing: "Đang xử lý",
  status_queued: "Đang chờ",
  status_failed: "Thất bại",
  status_running: "Đang chạy",
  status_stopped: "Chưa chạy",
  badge_muse_ok: "Muse OK",
  badge_auto_disabled: "Tự loại bỏ",
  kind_video: "Video",
  kind_image: "Ảnh",

  col_account: "Tài khoản",
  col_status: "Trạng thái",
  col_expiry: "Hết hạn",
  col_quota: "Hạn mức",
  col_enabled: "Bật",
  col_cookie: "Cookie",
  col_note: "Ghi chú",
  col_actions: "Thao tác",
  col_name: "Tên",
  col_type: "Loại",
  col_address: "Địa chỉ",
  col_egress: "Đầu ra",
  col_bound: "Tài khoản gắn",
  col_task: "Tác vụ",
  col_prompt: "Prompt",
  col_duration: "Thời gian",
  col_created: "Tạo lúc",
  col_result: "Kết quả",

  proxy_default: "Mạng mặc định",
  proxy_untested: "Chưa kiểm tra",
  proxy_reachable: "Đã thông",
  proxy_failed: "Lỗi proxy",
  proxy_unconfirmed: "Chưa xác nhận",

  expiry_unknown: "Chưa rõ",
  expiry_expired: "Hết hạn",
  expiry_days_left: "Còn {n} ngày",
  expiry_hours_left: "Còn {n} giờ",
  expiry_session: "Phiên {n}d",
  expiry_onetap: "One-Tap",
  exp_warn_expired: "{dead} tài khoản đã hết hạn ({names}).",
  exp_warn_soon: "{names} sắp hết hạn dưới 12 giờ.",

  quota_unchecked: "Chưa kiểm tra",
  quota_used: "Đã dùng {pct}%",
  quota_reset: "Reset {t}",
  quota_video_24h: "Video 24h: {n}",

  ago_never: "Chưa dùng",
  ago_s: "{n}s trước",
  ago_m: "{n}p trước",
  ago_h: "{n}h trước",
  ago_d: "{n}d trước",

  empty_accounts: "Chưa có tài khoản nào.",
  empty_filtered: "Không có kết quả khớp bộ lọc.",
  empty_proxies: "Chưa có proxy nào.",
  empty_tasks: "Chưa có tác vụ nào.",
  empty_media: "Chưa có tệp media nào.",

  pager_total: "Tổng {total}",
  pager_filtered: "{shown} / {total}",
  per_page: "{n} / trang",

  // Import Cookie dialog
  dlg_cookie_title: "Nhập Cookie",
  dlg_cookie_hint: "Cookie bắt buộc: hatch_sess. hatch_vml là tùy chọn, thiếu không chặn nhập. Nhập nhiều dòng theo dạng: nhãn | chuỗi cookie.",
  label_cookie_text: "Chuỗi Cookie",
  placeholder_cookie: "hatch_sess=...; hatch_vml=...\nhoặc nhiều dòng:\nacc-01 | hatch_sess=...",
  label_account_label: "Nhãn tài khoản (tùy chọn)",
  placeholder_label: "muse-main",
  btn_import: "Nhập",
  toast_cookie_empty: "Vui lòng dán chuỗi Cookie",
  toast_imported_count: "Đã nhập {n} tài khoản",

  // Guided Login dialog
  dlg_guided_title: "Đăng nhập Muse trực tuyến",
  dlg_guided_hint: "Mở trình duyệt tạm truyền hình trực tiếp để bạn tự đăng nhập và lưu Cookie tự động.",
  label_target_account: "Tài khoản đích",
  opt_new_account: "Thêm tài khoản mới",
  label_login_proxy: "Proxy đăng nhập",
  opt_proxy_default: "Mạng mặc định",
  opt_proxy_account: "Dùng proxy đã lưu của tài khoản",
  opt_proxy_custom: "Chỉ định proxy",
  opt_manual_input: "Nhập thủ công",
  label_pool_pick: "Chọn từ Pool Proxy",
  label_proxy_server: "Địa chỉ Proxy",
  label_proxy_user: "Tên đăng nhập",
  label_proxy_pass: "Mật khẩu",
  label_proxy_auth_more: "Thông tin xác thực (tùy chọn)",
  label_save_proxy_after: "Lưu proxy này vào tài khoản sau khi đăng nhập",
  label_login_url: "Liên kết màn hình đăng nhập",
  btn_open_screen: "Mở màn hình",
  btn_start_guided: "Bắt đầu đăng nhập",
  btn_starting: "Đang khởi động...",
  btn_cancel_session: "Hủy phiên",
  toast_guided_started: "Đã mở phiên đăng nhập",
  toast_guided_ok: "Đăng nhập thành công",
  toast_guided_cancelled: "Đã hủy đăng nhập",
  toast_browser_opened: "Đã mở trình duyệt cho {name}",
  toast_browser_popup_blocked: "Trình duyệt chặn mở tab mới, hãy cho phép popup cho trang này",

  // Account Proxy dialog
  dlg_proxy_title: "Proxy tài khoản",
  dlg_proxy_hint: "Proxy áp dụng cho trình duyệt, kiểm tra phiên và gia hạn. Nếu lỗi sẽ báo ngay, không tự chuyển sang mạng trực tiếp. Để trống mật khẩu khi địa chỉ và tên đăng nhập không đổi sẽ giữ mật khẩu cũ.",
  label_conn_mode: "Kết nối",
  btn_test_conn: "Kiểm tra kết nối",
  btn_remove_proxy: "Gỡ proxy",
  proxy_testing: "Đang kiểm tra kết nối và phiên Muse...",
  toast_proxy_saved: "Đã lưu proxy",
  toast_proxy_removed: "Đã gỡ proxy",

  // Auto Import dialog
  dlg_ai_title: "Tự động nhập hàng loạt",
  dlg_ai_hint: "Mỗi dòng: email|pass|2fa (cột 4 tùy chọn là proxy http://, socks5://, socks5h://). Mật khẩu và khóa 2FA chỉ lưu trong RAM, tự tạm dừng khi gặp xác minh bot.",
  label_ai_list: "Danh sách tài khoản",
  btn_paste: "Dán",
  btn_demo: "Mẫu",
  btn_validate: "Kiểm tra",
  btn_clear: "Xóa trắng",
  opt_ai_upsert: "Cập nhật nếu trùng nhãn",
  opt_ai_http: "Kiểm tra HTTP",
  opt_ai_browser: "Kiểm tra trình duyệt & hạn mức",
  label_ai_strategy: "Gán proxy",
  opt_ai_pool: "Tự lấy từ Pool (ưu tiên dòng)",
  opt_ai_default: "Chỉ proxy trong dòng / mặc định",
  label_ai_timeout: "Chờ tối đa (s)",
  opt_ai_share: "Dùng chung proxy (tối đa {n} acc)",
  btn_ai_start: "Bắt đầu nhập",
  btn_ai_stop: "Dừng",
  btn_ai_resume: "Tiếp tục",
  btn_ai_skip: "Bỏ qua",
  btn_ai_shot: "Ảnh lỗi",
  col_ai_checks: "Kiểm tra",
  ai_pool_empty: "Pool Proxy đang trống.",
  ai_pool_slots: "Còn {free}/{total} slot (trống 1:1: {idle}/{enabled})",
  ai_validate_ok: "Hợp lệ {ok} dòng, lỗi {err} dòng",
  ai_new: "Mới",
  ai_update: "Cập nhật",
  ai_none: "Không",

  // Invites dialog
  dlg_invite_title: "Mã mời (Invite)",
  btn_fetch_missing: "Lấy tài khoản thiếu",
  btn_force_all: "Làm mới tất cả",
  btn_copy_avail: "Sao chép mã khả dụng",
  btn_export_txt: "TXT",
  btn_export_csv: "CSV",
  opt_only_avail: "Chỉ mã còn lượt",
  col_code: "Mã mời",
  col_remaining: "Còn lại",
  col_redeemed: "Đã nhập mã",
  invite_avail: "Còn lượt",
  invite_exhausted: "Hết lượt",
  invite_unread: "Chưa đọc",
  invite_fetch: "Lấy mã",
  invite_summary: "{total} tài khoản, {avail} khả dụng, tổng còn {rem} lượt",
  yes: "Có",
  no: "Không",

  // Add Proxy dialog
  dlg_add_proxy_title: "Thêm proxy",
  wg_hint: "Tự chuẩn hóa IPv4 và DNS 1.1.1.1, không cho phép trùng PrivateKey. Cổng mở ra máy chủ: 127.0.0.1:{start} đến {end}.",
  url_hint: "Mỗi dòng 1 proxy theo dạng: tên | http://user:pass@host:port (tên tùy chọn).",
  btn_pick_conf: "Chọn tệp .conf",
  wg_files_ready: "{n} tệp đã chọn",
  label_wg_text: "Nội dung .conf",
  label_node_name: "Tên node (tùy chọn)",
  btn_start_wg: "Nhập và bật tunnel",
  btn_checking_ip: "Đang kiểm tra IP...",
  label_proxy_urls: "Danh sách liên kết",
  label_proxy_name: "Tên proxy (tùy chọn)",
  btn_import_proxy: "Nhập proxy",
  wg_ready: "wireproxy sẵn sàng",
  wg_missing: "chưa có wireproxy",

  // Tasks & Live Queue
  dur_queue: "Chờ",
  dur_gen: "Tạo",
  dur_total: "Tổng",
  view_result: "Mở",
  queue_live_title: "Hàng chờ API trực tiếp",
  queue_live_badge: "{active} đang chạy · {queued} đang chờ",
  queue_live_idle: "Hiện không có yêu cầu API nào đang chạy hoặc xếp hàng.",
  queue_flow_title: "Google Flow Bridge",
  queue_muse_title: "Muse Engine",
  queue_offline: "Ngoại tuyến",
  queue_online: "Sẵn sàng",
  queue_slots: "Đang chạy",
  queue_waiting: "Xếp hàng",
  queue_warm_spaces: "Space giữ ấm",
  queue_reused: "Tái sử dụng",
  queue_cooldown: "Nghỉ {s}s",
  queue_muse_idle_acc: "Tài khoản rảnh",
  queue_col_pos: "#",
  queue_col_model: "Model",
  queue_col_worker: "Profile / Tài khoản",
  filter_source_all: "Tất cả nguồn",
  source_flow: "Google Flow",
  source_muse: "Muse",
  confirm_clear_tasks: "Xóa toàn bộ lịch sử tác vụ? Tệp media đã tạo vẫn được giữ nguyên.",
  confirm_reset_vm: "Reset VM cho \"{name}\"? Thao tác này xóa sạch lịch sử chat và tệp trong workspace Muse rồi cấp VM mới qua HTTP bằng proxy hiện tại.",
  confirm_delete_account: "Xóa tài khoản \"{name}\"? Thao tác này không thể hoàn tác.",
  confirm_delete_proxy: "Xóa proxy \"{name}\"?",
  confirm_delete_proxy_bound: "Proxy \"{name}\" đang gắn {n} tài khoản. Gỡ liên kết và xóa?",
  confirm_delete_media: "Xóa tệp \"{name}\"?",
  confirm_delete_media_many: "Xóa vĩnh viễn {n} tệp đã chọn?",
  confirm_rotate_key: "Tạo API Key mới? Key cũ sẽ ngừng hoạt động ngay lập tức.",
  confirm_force_invites: "Yêu cầu lại mã mời từ muse.ai cho toàn bộ tài khoản?",
  confirm_upgrade: "Cập nhật và khởi động lại từ {repo} / {ref}?",

  // Playground / Studio
  play_image: "Ảnh 2K",
  play_video: "Video AI",
  label_prompt: "Mô tả (Prompt)",
  label_ratio: "Tỷ lệ khung hình",
  label_duration: "Thời lượng",
  label_refs: "Tệp tham chiếu",
  label_video_mode: "Chế độ video",
  studio_mode_auto: "Tự động",
  studio_mode_edit: "Chỉnh sửa",
  studio_mode_extend: "Nối tiếp",
  studio_mode_need_video: "Gắn ít nhất 1 video mẫu (@Video1) để kích hoạt Chỉnh sửa / Nối tiếp.",
  studio_drop_title: "Kéo thả hoặc chọn tệp tham chiếu",
  studio_drop_sub: "Tối đa {n} tệp (Ảnh, Video, Audio, PDF), tối đa 40 MB/tệp, tổng 100 MB",
  studio_drop_sub_flow: "Google Flow: tối đa {n} ảnh/video tham chiếu, tối đa 40 MB/tệp, tổng 100 MB",
  studio_add_url: "Thêm URL",
  studio_url_placeholder: "https://... (ảnh, video, audio hoặc PDF)",
  studio_url_placeholder_flow: "https://... (URL ảnh hoặc video)",
  studio_url_add_btn: "Thêm",
  studio_url_invalid: "URL phải bắt đầu bằng http:// hoặc https://",
  studio_ref_kind_image: "Ảnh",
  studio_ref_kind_video: "Video",
  studio_ref_kind_audio: "Âm thanh",
  studio_ref_kind_doc: "PDF",
  studio_dur_range: "{s}s (4 đến 30s)",
  studio_clear_refs: "Xóa hết",
  studio_advanced: "Tùy chọn API nâng cao",
  studio_label_model: "Model",
  studio_label_resolution: "Độ phân giải",
  studio_res_auto: "Mặc định",
  studio_label_response_format: "Kiểu dữ liệu trả về",
  studio_label_output_format: "Định dạng ảnh",
  studio_label_background: "Nền ảnh",
  studio_bg_auto: "Tự động",
  studio_bg_transparent: "Không nền (PNG)",
  studio_bg_opaque: "Có nền",
  studio_label_timeout: "Giới hạn chờ (giây)",
  studio_timeout_placeholder: "Mặc định máy chủ (10 đến 600)",
  studio_label_extra: "Chỉ dẫn bổ sung (extra)",
  studio_label_profile: "Hồ sơ Flow",
  flow_accounts_title: "Tài khoản Flow",
  flow_accounts_hint: "Chỉ hồ sơ ego-browser được tích mới dùng cho Google Flow. Chế độ tự động thử theo thứ tự trong danh sách.",
  flow_accounts_none: "Chưa chọn hồ sơ nào: yêu cầu Flow sẽ bị từ chối.",
  flow_accounts_missing: "Không còn trong ego-browser, bị bỏ qua",
  flow_accounts_unavailable: "Không lấy được danh sách hồ sơ từ ego-browser",
  flow_accounts_refresh: "Làm mới",
  flow_accounts_check_credits: "Kiểm tra credit",
  flow_remove_logo_label: "Xóa logo Gemini",
  flow_remove_logo_desc: "Bật: xóa logo Gemini hiển thị khỏi tệp Flow. Tắt: lưu đúng tệp Flow trả về.",
  flow_accept_terms_label: "Chấp nhận điều khoản tải lên của Google",
  flow_accept_terms_desc: "Bật: bridge tự bấm đồng ý thay bạn. Tắt: không bấm gì, yêu cầu báo cần bạn chấp nhận.",
  flow_credits_checked: "Đã cập nhật credit Google Flow",
  studio_flow_video_cost: "Ước tính: {cost} credit ({rate} cr/giây ở {res})",
  studio_extra_placeholder: "Ví dụ: phong cách điện ảnh, không phụ đề...",
  studio_stage_title: "Sân khấu xem trước",
  studio_stage_ready: "Sẵn sàng",
  studio_stage_empty_title: "Thành phẩm sẽ hiển thị tại đây",
  studio_stage_empty_sub: "Nhập mô tả bên trái, có thể đính kèm ảnh, video, âm thanh hoặc PDF rồi bấm tạo.",
  studio_btn_use_video: "Làm Video",
  studio_btn_edit_image: "Sửa ảnh",
  studio_btn_edit_video: "Sửa video",
  studio_btn_extend_video: "Nối tiếp",
  studio_btn_download: "Tải xuống",
  studio_btn_copy_url: "Sao chép link",
  studio_recent_title: "Thư viện gần đây",
  studio_recent_empty: "Chưa có tệp nào. Bấm tạo ảnh hoặc video đầu tiên ở phía trên.",
  studio_toast_attached: "Đã gắn ảnh mẫu sang chế độ Video AI",
  studio_toast_attached_edit_img: "Đã gắn ảnh mẫu sang chế độ sửa Ảnh 2K",
  studio_toast_attached_video_edit: "Đã gắn video mẫu (@Video1) ở chế độ Chỉnh sửa",
  studio_toast_attached_video_extend: "Đã gắn video mẫu (@Video1) ở chế độ Nối tiếp",
  studio_toast_ref_type: "Chỉ hỗ trợ Ảnh, Video (MP4/WebM/MOV), Âm thanh (MP3/WAV/M4A/OGG/FLAC) hoặc PDF",
  studio_toast_flow_image_only: "Google Flow chỉ hỗ trợ ảnh hoặc video tham chiếu (PNG/JPG/WebP/GIF/HEIC/AVIF, MP4/MOV/WebM/3GP)",
  studio_toast_flow_refs_trimmed: "Google Flow chỉ nhận tối đa {n} ảnh/video tham chiếu; các tệp khác đã được lược bỏ",
  studio_toast_ref_limit: "Tối đa {n} tệp tham chiếu mỗi lượt",
  studio_toast_ref_size: "Mỗi tệp tham chiếu tối đa 40 MB",
  studio_toast_ref_total: "Tổng dung lượng tệp tham chiếu tối đa 100 MB",
  studio_toast_flow_ref_size: "Mỗi ảnh/video tham chiếu cho Google Flow tối đa 40 MB",
  studio_toast_flow_ref_total: "Tổng dung lượng ảnh/video tham chiếu cho Google Flow tối đa 100 MB",
  btn_gen_image: "Tạo ảnh ngay",
  btn_gen_video: "Tạo video ngay",
  btn_generating: "Đang tạo...",
  play_default_img: "Chú chó Shiba đội mũ phi hành gia, ánh đèn neon",
  play_default_vid: "Chú mèo cam bước đi trên bãi cỏ dưới ánh nắng",
  play_ok: "Hoàn tất",
  play_fail: "Thất bại",
  play_waiting: "Đang xử lý ({s}s)...",

  // Docs
  docs_quick: "Kết nối nhanh",
  docs_models: "Model hỗ trợ",
  docs_examples: "Ví dụ gọi API",
  docs_compat: "Tương thích ứng dụng",
  docs_admin_api: "Admin API",
  docs_model_hint: "Các tên model phổ biến (gpt-4o, claude-sonnet-4, dall-e-3) tự ánh xạ sang năng lực tương ứng của Muse.",
  docs_auth_header: "Header xác thực",
  docs_tool_calls_hint: "muse.ai từ chối xuất JSON giả lập tool_calls nên Agent tự hành sẽ không dùng được. API tự bỏ qua trường tools và trả lời hội thoại bình thường.",
  docs_supported: "Hỗ trợ",
  docs_unsupported: "Không hỗ trợ",

  // Settings
  settings_conn: "Thông tin kết nối",
  settings_queue: "Hàng đợi & Thời gian chờ",
  label_base_url: "BASE URL",
  label_api_key: "API Key",
  label_queue_timeout: "Thời gian chờ hàng đợi (giây)",
  queue_timeout_hint: "Thời gian xếp hàng không trừ vào thời gian tạo ảnh/video. Nhập 0 để không giới hạn.",
  queue_budget: "Giới hạn thực thi: video {v}s, ảnh {i}s",
  toast_queue_saved: "Đã lưu cấu hình hàng đợi",
  toast_key_rotated: "Đã tạo API Key mới",

  // Public Tunnel
  tunnel_title: "Truy cập từ xa (Cloudflare Tunnel)",
  tunnel_hint: "Mở địa chỉ HTTPS công khai cho Muse2API mà không cần mở port modem hay cài Nginx. Tự động tải cloudflared trong lần bật đầu tiên.",
  tunnel_status_stopped: "Đang tắt",
  tunnel_status_downloading: "Đang tải cloudflared...",
  tunnel_status_downloading_pct: "Đang tải cloudflared ({pct}%)",
  tunnel_status_starting: "Đang kết nối...",
  tunnel_status_waiting_dns: "Đang chờ phát DNS...",
  tunnel_status_running: "Đang hoạt động",
  tunnel_status_error: "Lỗi kết nối",
  tunnel_btn_start: "Bật Tunnel",
  tunnel_btn_stop: "Tắt Tunnel",
  tunnel_mode_quick: "Link nhanh miễn phí",
  tunnel_mode_domain: "Domain riêng (Cloudflare)",
  tunnel_quick_desc: "Không cần tài khoản Cloudflare. Bấm Bật để nhận link HTTPS gọi API từ xa (link đổi mới mỗi lần bật lại; link mới có thể mất 1 đến vài phút để Cloudflare phát DNS).",
  tunnel_waiting_dns_note: "Đã kết nối tới Cloudflare. Link miễn phí đang chờ Cloudflare phát DNS, hệ thống tự kiểm tra mỗi 3 giây và sẽ chuyển xanh ngay khi truy cập được.",
  tunnel_cf_step1_title: "Bước 1: Kết nối tài khoản Cloudflare",
  tunnel_cf_step1_desc: "Bấm nút bên dưới để mở trang xác nhận chính chủ của Cloudflare, chọn tên miền của bạn rồi bấm Authorize (không cần bật Zero Trust, không cần copy Token hay sửa DNS thủ công).",
  tunnel_cf_login_btn: "Đăng nhập Cloudflare",
  tunnel_cf_relogin_btn: "Đổi domain",
  tunnel_cf_logout_btn: "Đăng xuất",
  tunnel_cf_connected: "Đã kết nối Cloudflare",
  tunnel_cf_waiting_title: "Đang chờ bạn bấm Authorize trên trang Cloudflare...",
  tunnel_cf_open_link: "Mở trang xác nhận Cloudflare",
  tunnel_cf_step2_title: "Bước 2: Nhập tên miền muốn gắn",
  tunnel_hostname_placeholder: "muse.tenmien.com",
  tunnel_hostname_desc: "Hệ thống tự động tạo tunnel, tự gắn bản ghi DNS CNAME trên Cloudflare và trỏ về {target}. Lên sóng chỉ sau khoảng 2 giây.",
  tunnel_live_api_label: "Địa chỉ API công khai (OpenAI / Anthropic BASE URL)",
  tunnel_live_admin_label: "Địa chỉ quản trị từ xa",
  tunnel_allow_admin_label: "Cho phép truy cập trang quản trị (/admin) qua Tunnel",
  tunnel_allow_admin_off: "An toàn: chỉ API (/v1/*) hoạt động qua Tunnel, trang /admin bị chặn từ Internet.",
  tunnel_allow_admin_on: "Trang /admin có thể mở từ Internet (bảo vệ bằng mật khẩu quản trị và API Key).",
  tunnel_allow_admin_no_pw: "Khuyến nghị đặt mật khẩu quản trị ở khung bên dưới trước khi mở /admin từ xa.",
  tunnel_auto_start_label: "Tự động bật Tunnel khi mở lại Muse2API",
  tunnel_auto_start_desc: "Tự kết nối lại ngay khi ứng dụng hoặc máy chủ khởi động.",
  tunnel_logs_toggle: "Nhật ký cloudflared",
  tunnel_bin_ready: "cloudflared sẵn sàng",
  tunnel_bin_auto: "Sẽ tự tải cloudflared khi bật",
  tunnel_sidebar_on: "Tunnel: Đang bật",
  tunnel_sidebar_dns: "Tunnel: Chờ DNS...",
  toast_tunnel_starting: "Đang bật Cloudflare Tunnel...",
  toast_tunnel_stopped: "Đã tắt Tunnel",
  toast_tunnel_saved: "Đã lưu cấu hình Tunnel",
  toast_tunnel_cf_login_started: "Đã tạo link đăng nhập Cloudflare, hãy bấm Mở trang xác nhận",
  toast_tunnel_cf_logged_out: "Đã ngắt kết nối tài khoản Cloudflare",
  toast_tunnel_cf_required: "Hãy đăng nhập Cloudflare ở Bước 1 trước khi bật",
  toast_tunnel_hostname_required: "Vui lòng nhập tên miền muốn gắn (ví dụ muse.tenmien.com)",

  // Updates
  upd_available: "Có bản cập nhật",
  upd_latest: "Mới nhất",
  upd_same_ver: "Cùng phiên bản, khác commit",
  upd_unconfirmed: "Chưa xác nhận",
  upd_dialog_title: "Phiên bản & Cập nhật",
  upd_installed: "Đã cài",
  upd_remote: "Từ xa",
  upd_source: "Nguồn",
  upd_managed_note: "Bản triển khai bằng Docker image: hãy build lại image để cập nhật.",
  upd_highlights: "Thay đổi nổi bật",
  upd_commits: "Commit gần đây",
  upd_btn_check: "Kiểm tra lại",
  upd_btn_upgrade: "Cập nhật và khởi động lại",
  upd_btn_details: "Chi tiết",
  upd_btn_github: "GitHub",
  upd_upgrading: "Đang cập nhật...",
  upd_downloading: "Đang tải bản cập nhật...",
  upd_installing: "Đang cài đặt và khởi động lại...",

  // Misc
  toast_copied: "Đã sao chép",
  toast_copy_fail: "Sao chép thất bại",
  toast_deleted: "Đã xóa",
  toast_updated: "Đã cập nhật",
  toast_enabled: "Đã bật",
  toast_disabled: "Đã tắt",
  toast_cooldown_cleared: "Đã gỡ tạm nghỉ video",
  toast_resetting_vm: "Đang reset VM cho {name}...",
  toast_reset_vm_ok: "Đã cấp VM mới ({id})",
  toast_testing_account: "Đang kiểm tra phiên trên muse.ai...",
  toast_keepalive_one: "Đang gia hạn phiên...",
  toast_keepalive_all_start: "Đang gia hạn tất cả tài khoản...",
  toast_keepalive_busy: "Tác vụ gia hạn đang chạy",
  toast_keepalive_done: "Đã gia hạn {ok} tài khoản, bỏ qua {skip}",
  toast_proxy_test_all: "Đang kiểm tra tất cả proxy...",
  toast_proxy_test_done: "Khả dụng {ok}/{total}",
  toast_proxy_test_done_quarantine: "Khả dụng {ok}/{total}, tự loại bỏ {bad} proxy kém chất lượng",
  toast_proxy_auto_disabled: "Proxy không đạt kiểm tra IP và đã tự tắt: {err}",
  toast_proxy_add_ok: "Đã thêm và đạt kiểm tra IP ({ok}/{total})",
  toast_proxy_add_quarantine: "Đạt kiểm tra {ok}/{total}, tự loại bỏ {bad} proxy kém chất lượng",
  toast_auto_assign_done: "Đã gán {assigned} tài khoản, còn {rem} chưa gán",
  toast_proxy_limit_saved: "Đã lưu giới hạn tối đa {n} tài khoản mỗi proxy",
  dlg_rename_title: "Đổi tên",
  dlg_update_cookie_title: "Cập nhật Cookie",
  label_new_name: "Tên mới",
  confirm_title: "Xác nhận",
  preview_title: "Xem trước",
} as const

export type TextKey = keyof typeof VI

const EN: Record<TextKey, string> = {
  app_title: "muse2api: Admin",
  nav_group_core: "Manage",
  nav_group_activity: "Activity",
  nav_group_tools: "Tools",
  tab_pool: "Accounts",
  tab_proxies: "Proxies",
  tab_tasks: "Tasks",
  tab_media: "Media",
  tab_play: "Studio",
  tab_docs: "Docs",
  tab_settings: "Settings",

  engine_rust: "Rust",
  engine_rust_browser: "Rust + Browser",
  engine_browser: "Browser",
  engine_idle: "Idle",
  live_on: "Live",
  live_paused: "Paused",

  auth_placeholder: "Paste API Key",
  auth_card_title: "Admin Sign In",
  auth_card_hint: "Enter your admin password (MUSE2API_KEY also works as fallback).",
  auth_setup_title: "Set Admin Password",
  auth_setup_hint: "Used to sign in instead of the API Key. Keeps you signed in for 30 days. Minimum 4 characters.",
  auth_pin_label: "Password",
  auth_pin_placeholder: "Enter password",
  auth_new_pin_label: "New password",
  auth_confirm_pin_label: "Confirm password",
  auth_current_pin_label: "Current password",
  auth_login_btn: "Sign in",
  auth_setup_btn: "Save and sign in",
  auth_logout_btn: "Sign out",
  auth_change_pw_title: "Admin Password",
  auth_change_pw_btn: "Update password",
  auth_pw_mismatch: "Passwords do not match",
  auth_pw_too_short: "Minimum 4 characters",
  auth_pw_saved: "Admin password updated",
  auth_logged_out: "Signed out",
  auth_wrong_secret: "Invalid password",
  boot_conn_error: "Cannot reach muse2api server",
  btn_retry: "Retry",
  auth_saved: "Signed in",
  auth_verify_failed: "Unable to verify sign in",

  stat_total: "Total",
  stat_ok: "Available",
  stat_bad: "Errors",
  stat_disabled: "Disabled",
  stat_media: "Media",
  stat_proxies: "Total proxies",
  stat_wg: "WireGuard",
  stat_bound: "Bound accounts",
  stat_done: "Succeeded",
  stat_running: "Processing",
  stat_queued: "Queued",
  stat_failed: "Failed",

  auto_keepalive: "Auto 15m",
  auto_keepalive_hint: "Silent 2-layer keep-alive runs every 15m (48h VM + One-Tap) with LRU rotation. Test opens muse.ai directly to verify session.",

  btn_login_muse: "Login Muse",
  btn_auto_import: "Auto Import",
  btn_import_cookie: "Import Cookie",
  btn_invites: "Invites",
  btn_keepalive_all: "Keep Alive All",
  btn_keepalive_busy: "Running...",
  btn_add_proxy: "Add Proxy",
  btn_test_all: "Test All",
  btn_auto_assign: "Auto Assign",
  btn_auto_assign_hint: "Distribute unassigned accounts evenly, up to {n} accounts per proxy",
  label_max_acc_per_proxy: "Max acc/proxy",
  btn_refresh: "Refresh",
  btn_reset: "Reset",
  btn_clear_all: "Clear All",
  btn_save: "Save",
  btn_cancel: "Cancel",
  btn_close: "Close",
  btn_copy: "Copy",
  btn_delete: "Delete",
  btn_test: "Test",
  btn_keepalive: "Keep Alive",
  btn_quota: "Quota",
  btn_open_browser: "Open Browser",
  btn_proxy: "Proxy",
  btn_rename: "Rename",
  btn_update_cookie: "Update Cookie",
  btn_reset_vm: "Reset VM",
  btn_clear_cooldown: "Clear Cooldown",
  btn_select_all: "Select All",
  btn_deselect_all: "Deselect",
  btn_show: "Show",
  btn_hide: "Hide",
  btn_rotate: "Rotate",
  btn_relogin: "Re-login",

  search_accounts: "Search label, ID, proxy, note...",
  search_tasks: "Search task ID, prompt...",
  filter_all: "All",
  filter_status_all: "Status: All",
  filter_kind_all: "Type: All",
  status_ok: "Available",
  status_bad: "Error",
  status_cooldown: "Cooldown",
  status_disabled: "Disabled",
  status_untested: "Untested",
  status_missing_core: "Missing cookie",
  status_succeeded: "Succeeded",
  status_processing: "Processing",
  status_queued: "Queued",
  status_failed: "Failed",
  status_running: "Running",
  status_stopped: "Stopped",
  badge_muse_ok: "Muse OK",
  badge_auto_disabled: "Auto-disabled",
  kind_video: "Video",
  kind_image: "Image",

  col_account: "Account",
  col_status: "Status",
  col_expiry: "Expiry",
  col_quota: "Quota",
  col_enabled: "On",
  col_cookie: "Cookies",
  col_note: "Note",
  col_actions: "Actions",
  col_name: "Name",
  col_type: "Type",
  col_address: "Address",
  col_egress: "Egress",
  col_bound: "Bound",
  col_task: "Task",
  col_prompt: "Prompt",
  col_duration: "Duration",
  col_created: "Created",
  col_result: "Result",

  proxy_default: "Default network",
  proxy_untested: "Untested",
  proxy_reachable: "Reachable",
  proxy_failed: "Proxy failed",
  proxy_unconfirmed: "Unconfirmed",

  expiry_unknown: "Unknown",
  expiry_expired: "Expired",
  expiry_days_left: "{n}d left",
  expiry_hours_left: "{n}h left",
  expiry_session: "Sess {n}d",
  expiry_onetap: "One-Tap",
  exp_warn_expired: "{dead} expired ({names}).",
  exp_warn_soon: "{names} expiring within 12h.",

  quota_unchecked: "Unchecked",
  quota_used: "{pct}% used",
  quota_reset: "Resets {t}",
  quota_video_24h: "24h video: {n}",

  ago_never: "Never",
  ago_s: "{n}s ago",
  ago_m: "{n}m ago",
  ago_h: "{n}h ago",
  ago_d: "{n}d ago",

  empty_accounts: "No accounts yet.",
  empty_filtered: "No matching records.",
  empty_proxies: "No proxies yet.",
  empty_tasks: "No tasks yet.",
  empty_media: "No media files yet.",

  pager_total: "{total} total",
  pager_filtered: "{shown} / {total}",
  per_page: "{n} / page",

  dlg_cookie_title: "Import Cookies",
  dlg_cookie_hint: "Required cookies: hatch_sess. hatch_vml is optional and does not block import. Batch format: one line per account as label | cookie.",
  label_cookie_text: "Cookie string",
  placeholder_cookie: "hatch_sess=...; hatch_vml=...\nor batch:\nacc-01 | hatch_sess=...",
  label_account_label: "Account label (optional)",
  placeholder_label: "muse-main",
  btn_import: "Import",
  toast_cookie_empty: "Paste a cookie string first",
  toast_imported_count: "Imported {n} accounts",

  dlg_guided_title: "Guided Muse Login",
  dlg_guided_hint: "Starts a streamed browser session so you sign in directly and cookies are saved automatically.",
  label_target_account: "Target account",
  opt_new_account: "Add new account",
  label_login_proxy: "Login proxy",
  opt_proxy_default: "Default network",
  opt_proxy_account: "Use account saved proxy",
  opt_proxy_custom: "Custom proxy",
  opt_manual_input: "Manual input",
  label_pool_pick: "Pick from Proxy Pool",
  label_proxy_server: "Proxy URL",
  label_proxy_user: "Username",
  label_proxy_pass: "Password",
  label_proxy_auth_more: "Credentials (optional)",
  label_save_proxy_after: "Save proxy to account on success",
  label_login_url: "Login session URL",
  btn_open_screen: "Open screen",
  btn_start_guided: "Start login",
  btn_starting: "Starting...",
  btn_cancel_session: "Cancel session",
  toast_guided_started: "Guided login started",
  toast_guided_ok: "Login succeeded",
  toast_guided_cancelled: "Login cancelled",
  toast_browser_opened: "Opened browser for {name}",
  toast_browser_popup_blocked: "Browser blocked the new tab, allow popups for this site",

  dlg_proxy_title: "Account Proxy",
  dlg_proxy_hint: "Applies to browser, session checks, and keep-alive. Failures report errors without falling back to direct network. Leave password blank to keep saved password when host and user are unchanged.",
  label_conn_mode: "Connection",
  btn_test_conn: "Test connection",
  btn_remove_proxy: "Remove proxy",
  proxy_testing: "Testing egress and Muse session...",
  toast_proxy_saved: "Proxy saved",
  toast_proxy_removed: "Proxy removed",

  dlg_ai_title: "Batch Auto Import",
  dlg_ai_hint: "One line per account: email|pass|2fa (optional 4th column proxy: http://, socks5://, socks5h://). Credentials stay in RAM only; pauses automatically for human checks.",
  label_ai_list: "Account list",
  btn_paste: "Paste",
  btn_demo: "Demo",
  btn_validate: "Validate",
  btn_clear: "Clear",
  opt_ai_upsert: "Update matching label",
  opt_ai_http: "HTTP test",
  opt_ai_browser: "Browser & quota test",
  label_ai_strategy: "Proxy strategy",
  opt_ai_pool: "Auto from pool (inline first)",
  opt_ai_default: "Inline proxy or default",
  label_ai_timeout: "Timeout (s)",
  opt_ai_share: "Allow shared proxy (max {n} acc)",
  btn_ai_start: "Start import",
  btn_ai_stop: "Stop",
  btn_ai_resume: "Resume",
  btn_ai_skip: "Skip",
  btn_ai_shot: "Screenshot",
  col_ai_checks: "Checks",
  ai_pool_empty: "Proxy pool is empty.",
  ai_pool_slots: "{free}/{total} slots free (1:1 idle: {idle}/{enabled})",
  ai_validate_ok: "{ok} valid, {err} errors",
  ai_new: "New",
  ai_update: "Update",
  ai_none: "None",

  dlg_invite_title: "Invite Codes",
  btn_fetch_missing: "Fetch missing",
  btn_force_all: "Refresh all",
  btn_copy_avail: "Copy available",
  btn_export_txt: "TXT",
  btn_export_csv: "CSV",
  opt_only_avail: "Available only",
  col_code: "Code",
  col_remaining: "Left",
  col_redeemed: "Redeemed",
  invite_avail: "Available",
  invite_exhausted: "Exhausted",
  invite_unread: "Unread",
  invite_fetch: "Fetch",
  invite_summary: "{total} accounts, {avail} available, {rem} uses left",
  yes: "Yes",
  no: "No",

  dlg_add_proxy_title: "Add Proxy",
  wg_hint: "Normalized to IPv4 with 1.1.1.1 DNS; duplicate PrivateKeys are rejected. Exposed on host: 127.0.0.1:{start} to {end}.",
  url_hint: "One proxy per line: name | http://user:pass@host:port (name optional).",
  btn_pick_conf: "Choose .conf files",
  wg_files_ready: "{n} files selected",
  label_wg_text: "WireGuard .conf",
  label_node_name: "Node name (optional)",
  btn_start_wg: "Import & start",
  btn_checking_ip: "Checking IP...",
  label_proxy_urls: "Proxy URLs",
  label_proxy_name: "Proxy name (optional)",
  btn_import_proxy: "Import",
  wg_ready: "wireproxy ready",
  wg_missing: "wireproxy missing",

  dur_queue: "Queue",
  dur_gen: "Generate",
  dur_total: "Total",
  view_result: "Open",
  queue_live_title: "Live API Queue",
  queue_live_badge: "{active} running · {queued} queued",
  queue_live_idle: "No incoming API requests are currently running or queued.",
  queue_flow_title: "Google Flow Bridge",
  queue_muse_title: "Muse Engine",
  queue_offline: "Offline",
  queue_online: "Online",
  queue_slots: "Running",
  queue_waiting: "Queued",
  queue_warm_spaces: "Warm Spaces",
  queue_reused: "Reused",
  queue_cooldown: "Cooldown {s}s",
  queue_muse_idle_acc: "Idle Accounts",
  queue_col_pos: "#",
  queue_col_model: "Model",
  queue_col_worker: "Profile / Account",
  filter_source_all: "All Sources",
  source_flow: "Google Flow",
  source_muse: "Muse",
  confirm_clear_tasks: "Clear all task logs? Generated media files are kept.",
  confirm_reset_vm: "Reset VM for \"{name}\"? This clears all chats and files in its Muse workspace and leases a fresh VM over HTTP using the current proxy.",
  confirm_delete_account: "Delete account \"{name}\"? This cannot be undone.",
  confirm_delete_proxy: "Delete proxy \"{name}\"?",
  confirm_delete_proxy_bound: "Proxy \"{name}\" is bound to {n} accounts. Unbind and delete?",
  confirm_delete_media: "Delete file \"{name}\"?",
  confirm_delete_media_many: "Permanently delete {n} selected files?",
  confirm_rotate_key: "Generate a new API Key? The previous key stops working immediately.",
  confirm_force_invites: "Force refresh invite codes from muse.ai for all accounts?",
  confirm_upgrade: "Update and restart from {repo} / {ref}?",

  play_image: "Image 2K",
  play_video: "AI Video",
  label_prompt: "Prompt",
  label_ratio: "Aspect ratio",
  label_duration: "Duration",
  label_refs: "Reference media",
  label_video_mode: "Video mode",
  studio_mode_auto: "Auto",
  studio_mode_edit: "Edit",
  studio_mode_extend: "Extend",
  studio_mode_need_video: "Attach at least 1 reference video (@Video1) to enable Edit / Extend.",
  studio_drop_title: "Drop or choose reference media",
  studio_drop_sub: "Up to {n} files (Image, Video, Audio, PDF), max 40 MB each, 100 MB total",
  studio_drop_sub_flow: "Google Flow: up to {n} reference images or videos, max 40 MB each, 100 MB total",
  studio_add_url: "Add URL",
  studio_url_placeholder: "https://... (image, video, audio, or PDF)",
  studio_url_placeholder_flow: "https://... (image or video URLs)",
  studio_url_add_btn: "Add",
  studio_url_invalid: "URL must start with http:// or https://",
  studio_ref_kind_image: "Image",
  studio_ref_kind_video: "Video",
  studio_ref_kind_audio: "Audio",
  studio_ref_kind_doc: "PDF",
  studio_dur_range: "{s}s (4 to 30s)",
  studio_clear_refs: "Clear",
  studio_advanced: "Advanced API options",
  studio_label_model: "Model",
  studio_label_resolution: "Resolution",
  studio_res_auto: "Default",
  studio_label_response_format: "Response format",
  studio_label_output_format: "Output format",
  studio_label_background: "Background",
  studio_bg_auto: "Auto",
  studio_bg_transparent: "Transparent (PNG)",
  studio_bg_opaque: "Opaque",
  studio_label_timeout: "Timeout (seconds)",
  studio_timeout_placeholder: "Server default (10 to 600)",
  studio_label_extra: "Extra instructions",
  studio_label_profile: "Flow profile",
  flow_accounts_title: "Flow accounts",
  flow_accounts_hint: "Only ticked ego-browser profiles are used for Google Flow. Auto tries them in listed order.",
  flow_accounts_none: "No profile is selected: Flow requests are refused.",
  flow_accounts_missing: "No longer in ego-browser, skipped",
  flow_accounts_unavailable: "Cannot get the profile list from ego-browser",
  flow_accounts_refresh: "Refresh",
  flow_accounts_check_credits: "Check credits",
  flow_remove_logo_label: "Remove the Gemini logo",
  flow_remove_logo_desc: "On: the visible Gemini logo is removed from Flow files. Off: files are saved as Flow delivered them.",
  flow_accept_terms_label: "Accept Google's upload terms",
  flow_accept_terms_desc: "On: the bridge agrees to them for you. Off: nothing is clicked and the job says you need to accept.",
  flow_credits_checked: "Google Flow credits updated",
  studio_flow_video_cost: "Estimated: {cost} credits ({rate} cr/s at {res})",
  studio_extra_placeholder: "For example: cinematic lighting, no subtitles...",
  studio_stage_title: "Preview stage",
  studio_stage_ready: "Ready",
  studio_stage_empty_title: "Your output appears here",
  studio_stage_empty_sub: "Describe a scene on the left, optionally attach images, videos, audio, or PDFs, and generate.",
  studio_btn_use_video: "Animate to video",
  studio_btn_edit_image: "Edit image",
  studio_btn_edit_video: "Edit video",
  studio_btn_extend_video: "Extend",
  studio_btn_download: "Download",
  studio_btn_copy_url: "Copy link",
  studio_recent_title: "Recent creations",
  studio_recent_empty: "No media yet. Create your first image or video above.",
  studio_toast_attached: "Image attached to AI Video mode",
  studio_toast_attached_edit_img: "Image attached to Image 2K edit mode",
  studio_toast_attached_video_edit: "Video attached (@Video1) in Edit mode",
  studio_toast_attached_video_extend: "Video attached (@Video1) in Extend mode",
  studio_toast_ref_type: "Only Image, Video (MP4/WebM/MOV), Audio (MP3/WAV/M4A/OGG/FLAC), or PDF files are supported",
  studio_toast_flow_image_only: "Google Flow only supports reference images or videos (PNG/JPG/WebP/GIF/HEIC/AVIF, MP4/MOV/WebM/3GP)",
  studio_toast_flow_refs_trimmed: "Google Flow supports up to {n} reference images or videos only; other attachments were removed",
  studio_toast_ref_limit: "Maximum {n} reference files per request",
  studio_toast_ref_size: "Each reference file must be under 40 MB",
  studio_toast_ref_total: "Total reference files must be under 100 MB",
  studio_toast_flow_ref_size: "Each Google Flow reference file must be under 40 MB",
  studio_toast_flow_ref_total: "Total Google Flow reference files must be under 100 MB",
  btn_gen_image: "Generate image",
  btn_gen_video: "Generate video",
  btn_generating: "Generating...",
  play_default_img: "A Shiba Inu wearing a space helmet, cyberpunk neon lights",
  play_default_vid: "An orange kitten walking across sunny grass",
  play_ok: "Completed",
  play_fail: "Failed",
  play_waiting: "Processing ({s}s)...",

  docs_quick: "Quick Start",
  docs_models: "Models",
  docs_examples: "Examples",
  docs_compat: "Compatibility",
  docs_admin_api: "Admin API",
  docs_model_hint: "Common aliases (gpt-4o, claude-sonnet-4, dall-e-3) map automatically to Muse capabilities.",
  docs_auth_header: "Auth header",
  docs_tool_calls_hint: "muse.ai refuses synthetic tool_calls JSON, so autonomous tool agents are unsupported. Requests containing tools are answered as normal chat.",
  docs_supported: "Supported",
  docs_unsupported: "Unsupported",

  settings_conn: "Connection",
  settings_queue: "Queue & Timeouts",
  label_base_url: "BASE URL",
  label_api_key: "API Key",
  label_queue_timeout: "Queue timeout (seconds)",
  queue_timeout_hint: "Queue wait does not consume image/video execution timeouts. Set 0 for unlimited.",
  queue_budget: "Execution budget: video {v}s, image {i}s",
  toast_queue_saved: "Queue settings saved",
  toast_key_rotated: "New API Key active",

  tunnel_title: "Public Tunnel (Cloudflare)",
  tunnel_hint: "Expose Muse2API over a public HTTPS URL with zero port forwarding or Nginx setup. Automatically downloads cloudflared on first start.",
  tunnel_status_stopped: "Stopped",
  tunnel_status_downloading: "Downloading cloudflared...",
  tunnel_status_downloading_pct: "Downloading cloudflared ({pct}%)",
  tunnel_status_starting: "Connecting...",
  tunnel_status_waiting_dns: "Waiting for DNS...",
  tunnel_status_running: "Active",
  tunnel_status_error: "Error",
  tunnel_btn_start: "Start Tunnel",
  tunnel_btn_stop: "Stop Tunnel",
  tunnel_mode_quick: "Free Quick Link",
  tunnel_mode_domain: "Custom Domain (Cloudflare)",
  tunnel_quick_desc: "No Cloudflare account needed. Click Start to get a free HTTPS URL for remote API calls (URL changes on restart; new links may take 1 to a few minutes for Cloudflare DNS propagation).",
  tunnel_waiting_dns_note: "Connected to Cloudflare edge. Waiting for Cloudflare to publish DNS for this quick link; checking every 3s and switching to Active once reachable.",
  tunnel_cf_step1_title: "Step 1: Connect Cloudflare account",
  tunnel_cf_step1_desc: "Click below to open Cloudflare's authorization page, pick your domain, and click Authorize (no Zero Trust setup, no token copying, no manual DNS editing).",
  tunnel_cf_login_btn: "Sign in to Cloudflare",
  tunnel_cf_relogin_btn: "Switch domain",
  tunnel_cf_logout_btn: "Sign out",
  tunnel_cf_connected: "Cloudflare connected",
  tunnel_cf_waiting_title: "Waiting for you to click Authorize on Cloudflare...",
  tunnel_cf_open_link: "Open Cloudflare Authorization",
  tunnel_cf_step2_title: "Step 2: Enter your domain name",
  tunnel_hostname_placeholder: "muse.example.com",
  tunnel_hostname_desc: "Automatically creates the tunnel, configures the Cloudflare DNS CNAME record, and routes to {target}. Goes live in ~2 seconds.",
  tunnel_live_api_label: "Public API URL (OpenAI / Anthropic BASE URL)",
  tunnel_live_admin_label: "Remote Admin URL",
  tunnel_allow_admin_label: "Allow remote /admin access through Tunnel",
  tunnel_allow_admin_off: "Protected: only API (/v1/*) is exposed through the tunnel; /admin is blocked from the Internet.",
  tunnel_allow_admin_on: "/admin is reachable remotely (protected by your Admin password and API Key).",
  tunnel_allow_admin_no_pw: "Tip: set an Admin password below before enabling remote /admin access.",
  tunnel_auto_start_label: "Auto-start Tunnel on launch",
  tunnel_auto_start_desc: "Reconnect automatically whenever Muse2API starts.",
  tunnel_logs_toggle: "cloudflared logs",
  tunnel_bin_ready: "cloudflared ready",
  tunnel_bin_auto: "Downloads cloudflared automatically on start",
  tunnel_sidebar_on: "Tunnel: Active",
  tunnel_sidebar_dns: "Tunnel: Waiting DNS...",
  toast_tunnel_starting: "Starting Cloudflare Tunnel...",
  toast_tunnel_stopped: "Tunnel stopped",
  toast_tunnel_saved: "Tunnel settings saved",
  toast_tunnel_cf_login_started: "Cloudflare login link ready, click Open Cloudflare Authorization",
  toast_tunnel_cf_logged_out: "Disconnected Cloudflare account",
  toast_tunnel_cf_required: "Sign in to Cloudflare in Step 1 before starting",
  toast_tunnel_hostname_required: "Enter a domain name first (e.g. muse.example.com)",

  upd_available: "Update available",
  upd_latest: "Up to date",
  upd_same_ver: "Same version, different commit",
  upd_unconfirmed: "Unconfirmed",
  upd_dialog_title: "Version & Updates",
  upd_installed: "Installed",
  upd_remote: "Remote",
  upd_source: "Source",
  upd_managed_note: "Managed Docker deployment: rebuild and switch container image to update.",
  upd_highlights: "Highlights",
  upd_commits: "Recent commits",
  upd_btn_check: "Check now",
  upd_btn_upgrade: "Update and restart",
  upd_btn_details: "Details",
  upd_btn_github: "GitHub",
  upd_upgrading: "Updating...",
  upd_downloading: "Downloading update...",
  upd_installing: "Installing and restarting...",

  toast_copied: "Copied",
  toast_copy_fail: "Copy failed",
  toast_deleted: "Deleted",
  toast_updated: "Updated",
  toast_enabled: "Enabled",
  toast_disabled: "Disabled",
  toast_cooldown_cleared: "Video cooldown cleared",
  toast_resetting_vm: "Resetting VM for {name}...",
  toast_reset_vm_ok: "Fresh VM ready ({id})",
  toast_testing_account: "Testing session on muse.ai...",
  toast_keepalive_one: "Refreshing session...",
  toast_keepalive_all_start: "Running keep-alive for all accounts...",
  toast_keepalive_busy: "Keep-alive already running",
  toast_keepalive_done: "Refreshed {ok}, skipped {skip}",
  toast_proxy_test_all: "Testing all proxies...",
  toast_proxy_test_done: "{ok}/{total} reachable",
  toast_proxy_test_done_quarantine: "{ok}/{total} healthy, auto-disabled {bad} bad proxies",
  toast_proxy_auto_disabled: "Proxy failed IP check and was auto-disabled: {err}",
  toast_proxy_add_ok: "Added and verified IP quality ({ok}/{total})",
  toast_proxy_add_quarantine: "{ok}/{total} passed IP check, auto-disabled {bad} bad proxies",
  toast_auto_assign_done: "Assigned {assigned}, remaining {rem}",
  toast_proxy_limit_saved: "Saved limit: max {n} accounts per proxy",
  dlg_rename_title: "Rename",
  dlg_update_cookie_title: "Update Cookie",
  label_new_name: "New name",
  confirm_title: "Confirm",
  preview_title: "Preview",
}

const DICTS: Record<Lang, Record<TextKey, string>> = { vi: VI, en: EN }

export function translate(
  lang: Lang,
  key: TextKey,
  vars?: Record<string, string | number>
): string {
  let out = DICTS[lang]?.[key] ?? VI[key] ?? key
  if (vars) {
    for (const [k, v] of Object.entries(vars)) {
      out = out.replaceAll(`{${k}}`, String(v))
    }
  }
  return out
}

export function fmtAgo(ts: number | null | undefined, lang: Lang): string {
  if (!ts) return translate(lang, "ago_never")
  const s = Math.max(0, Math.floor(Date.now() / 1000 - ts))
  if (s < 60) return translate(lang, "ago_s", { n: s })
  if (s < 3600) return translate(lang, "ago_m", { n: Math.floor(s / 60) })
  if (s < 86400) return translate(lang, "ago_h", { n: Math.floor(s / 3600) })
  return translate(lang, "ago_d", { n: Math.floor(s / 86400) })
}

// Escaped Chinese below matches muse.ai page text and messages already stored in existing databases.
const HAN_RE = /[\u3400-\u9fff]/

function stripWidgetMarkup(raw: string): string {
  return raw
    .replace(/\[\[hatch_widget:[^\]]*\]\]/g, "")
    .replace(/\[\[hatch_widge.*$/g, "")
    .replace(/\s+/g, " ")
    .trim()
}

function formatVmTag(stateRaw: string | undefined, lang: Lang): string {
  const st = (stateRaw || "").trim().toUpperCase()
  if (!st || st === "RUNNING") return ""
  if (
    st === "UNKNOWN" ||
    st === "IDLE" ||
    st === "STOPPED" ||
    st === "SUSPENDED" ||
    st === "PAUSED" ||
    st === "STANDBY" ||
    stateRaw === "\u5f85\u673a"
  ) {
    return lang === "vi" ? " (VM chờ)" : " (VM standby)"
  }
  if (st === "DISABLED" || stateRaw === "\u5df2\u7981\u7528") {
    return lang === "vi" ? " (VM đang tắt)" : " (VM disabled)"
  }
  return ` (VM: ${st})`
}

function summarizeModelText(raw: string, lang: Lang): string {
  const txt = stripWidgetMarkup(raw)
  if (!txt) return ""
  const low = txt.toLowerCase()
  if (/\u8fd1\s*7\s*\u5929|7\s*\u5929|last\s*7\s*days?|7[\s-]*days?|weekly/i.test(txt) && /\u989d\u5ea6|\u9650\u989d|\u4e0a\u9650|\u8017\u5c3d|\u7528\u5b8c|\u7528\u5c3d|quota|limit/i.test(txt)) {
    return lang === "vi" ? "Hết hạn mức video 7 ngày" : "7-day video limit reached"
  }
  if (/\u6eda\u52a8\s*24\s*\u5c0f\u65f6|24\s*\u5c0f\u65f6|24h|rolling\s*24|daily/i.test(txt) && /\u989d\u5ea6|\u9650\u989d|\u4e0a\u9650|\u8017\u5c3d|\u7528\u5b8c|\u7528\u5c3d|quota|limit/i.test(txt)) {
    return lang === "vi" ? "Hết hạn mức video 24h" : "24h video limit reached"
  }
  if (/\u89c6\u9891\u989d\u5ea6\u5df2\u8fbe\u4e0a\u9650|\u89c6\u9891\u989d\u5ea6\u5df2\u8017\u5c3d|\u989d\u5ea6\u5df2\u7528\u5b8c|\u989d\u5ea6\u5df2\u8017\u5c3d|\u5df2\u8fbe\u4e0a\u9650|quota\s*(?:is\s*)?(?:exhausted|reached)|limit\s*reached|video\s*quota\s*reached/i.test(txt)) {
    return lang === "vi" ? "Hết hạn mức video" : "Video quota reached"
  }
  if (/\u7b49\u5f85\u751f\u6210\u8d85\u65f6|\u751f\u6210\u8d85\u65f6|timed\s*out|timeout/i.test(low) || /\u7b49\u5f85\u751f\u6210\u8d85\u65f6|\u751f\u6210\u8d85\u65f6/.test(txt)) {
    return lang === "vi" ? "Quá thời gian tạo" : "Generation timed out"
  }
  if (/\u5730\u533a\u4e0d\u53ef\u7528|\u56fd\u5bb6.*\u4e0d\u652f\u6301|\u5730\u533a.*\u4e0d\u652f\u6301|region.*(?:unavailable|not\s*supported)|country.*not\s*available/i.test(txt)) {
    return lang === "vi" ? "IP/khu vực không được hỗ trợ" : "Region or IP not supported by Muse"
  }
  if (/\u8fdd\u89c4|\u653f\u7b56|policy|safety|\u4e0d\u5141\u8bb8|not\s*allowed|content\s*policy/i.test(txt)) {
    return lang === "vi" ? "Nội dung bị Muse từ chối theo chính sách" : "Prompt rejected by Muse content policy"
  }
  if (/\u8fc7\u8f7d|503|\u6682\u65f6\u4e0d\u53ef\u7528|service\s*unavailable|overloaded/i.test(txt)) {
    return lang === "vi" ? "Máy chủ Muse quá tải (503)" : "Muse media service overloaded (503)"
  }
  if (/(?:\u6b63\u5728|\u5df2\u6536\u5230|\u6536\u5230|\u5df2\u5f00\u59cb|\u5df2\u6309|\u6211\u6765\u6309|\u5168\u65b0\u6587\u751f\u89c6\u9891|\u76f4\u63a5\u751f\u6210\u4e2d)[^\u3002]{0,60}(?:\u751f\u6210|\u5236\u4f5c|\u6e32\u67d3|\u89c6\u9891|brief|\u9996\u5e27)|acknowledged\s+without\s+returning\s+media/i.test(txt)) {
    return lang === "vi"
      ? "Muse chỉ phản hồi xác nhận, chưa trả file"
      : "Muse acknowledged without returning media"
  }
  if (/returned\s+text\s+only\s+without\s+media/i.test(low)) {
    return lang === "vi" ? "Muse chỉ trả về chữ, không có file" : "Muse returned text only without media"
  }
  if (HAN_RE.test(txt)) {
    return lang === "vi" ? "Muse chỉ trả về chữ, không có file" : "Muse returned text only without media"
  }
  return txt.length > 120 ? `${txt.slice(0, 120)}...` : txt
}

function translateQuotaField(trimmed: string, lang: Lang): string | null {
  if (/^(?:Free\s*plan|\u514d\u8cbb\u8a08\u5283|\u514d\u8d39\u8ba1\u5212|\u514d\u8cbb\u65b9\u6848)$/i.test(trimmed)) {
    return lang === "vi" ? "Gói miễn phí" : "Free plan"
  }
  if (/^(?:Pro\s*plan|\u5c08\u696d\u8a08\u5283|\u4e13\u4e1a\u8ba1\u5212|\u5c08\u696d\u65b9\u6848)$/i.test(trimmed)) {
    return lang === "vi" ? "Gói Pro" : "Pro plan"
  }
  if (/^(?:Plus\s*plan|\u9032\u968e\u8a08\u5283|\u8fdb\u9636\u8ba1\u5212)$/i.test(trimmed)) {
    return lang === "vi" ? "Gói Plus" : "Plus plan"
  }
  const md = trimmed.match(/^(\d{1,2})\s*\u6708\s*(\d{1,2})\s*\u65e5$/)
  if (md) {
    const month = Number(md[1])
    const day = Number(md[2])
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    if (lang === "vi") return `${String(day).padStart(2, "0")}/${String(month).padStart(2, "0")}`
    const mName = months[month - 1]
    return mName ? `${mName} ${day}` : `${month}/${day}`
  }
  const extraZh = trimmed.match(/^(?:\u5269\u9918|\u5269\u4f59)\s*([0-9.,]+)\s*(\u5104|\u4ebf|\u842c|\u4e07)?\s*(?:\u500b)?(?:\u6191\u8b49|\u4ee4\u724c|\u7b26\u5143|\u79ef\u5206|\u6b21)?$/)
  if (extraZh) {
    const rawNum = Number(extraZh[1].replace(/,/g, ""))
    const unit = extraZh[2] || ""
    if (!Number.isNaN(rawNum)) {
      if (unit === "\u5104" || unit === "\u4ebf") {
        const billions = rawNum / 10
        const bText = Number.isInteger(billions) ? String(billions) : billions.toFixed(1).replace(/\.0$/, "")
        return lang === "vi" ? `Còn ${bText} tỷ token` : `${bText}B tokens left`
      }
      if (unit === "\u842c" || unit === "\u4e07") {
        const k = rawNum * 10
        return lang === "vi" ? `Còn ${k}K token` : `${k}K tokens left`
      }
      return lang === "vi" ? `Còn ${extraZh[1]} token` : `${extraZh[1]} tokens left`
    }
  }
  const extraEn = trimmed.match(/^([0-9.,]+[KMBT]?)\s+tokens?\s+left$/i)
  if (extraEn && lang === "vi") {
    return `Còn ${extraEn[1]} token`
  }
  return null
}

// Legacy Chinese exact matches kept so existing SQLite databases with old rows still render cleanly in VI/EN.
const SERVER_LEGACY_ZH_EXACT_VI: Record<string, string> = {
  "\u4ee3\u7406\u5df2\u4fee\u6539\uff0c\u8bf7\u91cd\u65b0\u6d4b\u8bd5": "Proxy đã thay đổi, cần kiểm tra lại",
  "\u4ee3\u7406\u914d\u7f6e\u5df2\u4fdd\u5b58\uff0c\u8d26\u53f7\u6d4f\u89c8\u5668\u72b6\u6001\u5f85\u6d4b\u8bd5": "Đã lưu proxy, cần kiểm tra trình duyệt",
  "\u4ee3\u7406\u5df2\u4ece\u4ee3\u7406\u6c60\u79fb\u9664": "Proxy đã bị gỡ khỏi pool",
  "\u8d26\u53f7\u4e0d\u5b58\u5728": "Tài khoản không tồn tại",
  "\u8be5\u8d26\u53f7\u6ca1\u6709 cookie": "Tài khoản chưa có Cookie",
  "\u8d26\u53f7\u65e0\u6709\u6548 cookie": "Tài khoản chưa có Cookie hợp lệ",
  "\u8d26\u53f7\u6b63\u5728\u6267\u884c\u4efb\u52a1\u6216\u68c0\u6d4b\uff0c\u8bf7\u7a0d\u540e\u518d\u8bd5": "Tài khoản đang chạy tác vụ, thử lại sau",
  "\u8d26\u53f7\u6b63\u5728\u6267\u884c\u4efb\u52a1\u6216\u68c0\u6d4b\uff0c\u8bf7\u7a0d\u540e\u518d\u4fee\u6539\u4ee3\u7406": "Tài khoản đang chạy tác vụ, thử lại sau",
  "\u4ee3\u7406\u6c60\u6761\u76ee\u4e0d\u5b58\u5728": "Không tìm thấy proxy trong pool",
  "\u4ee3\u7406\u6761\u76ee\u4e0d\u5b58\u5728": "Không tìm thấy proxy",
  "\u4f1a\u8bdd\u6709\u6548": "Phiên hợp lệ",
  "\u4f1a\u8bdd\u6709\u6548\uff1b\u989d\u5ea6\u8bfb\u53d6\u5931\u8d25": "Phiên hợp lệ, chưa đọc được hạn mức",
  "\u4f1a\u8bdd\u6709\u6548\uff0c\u53ef\u6b63\u5e38\u751f\u6210": "Phiên hợp lệ",
  "\u5df2\u66f4\u65b0 cookie": "Đã cập nhật Cookie",
  "\u5df2\u624b\u52a8\u89e3\u9664\u89c6\u9891\u51b7\u5374": "Đã gỡ tạm nghỉ video",
  "\u8fd17\u5929\u89c6\u9891\u989d\u5ea6\u5df2\u8fbe\u4e0a\u9650": "Hết hạn mức video 7 ngày",
  "24h\u89c6\u9891\u989d\u5ea6\u5df2\u8fbe\u4e0a\u9650": "Hết hạn mức video 24h",
  "\u89c6\u9891\u989d\u5ea6\u5df2\u8fbe\u4e0a\u9650": "Hết hạn mức video",
  "\u751f\u6210\u8d85\u65f6": "Quá thời gian tạo",
  "Muse \u4f1a\u8bdd\u8ba4\u8bc1\u5931\u8d25": "Xác thực phiên Muse thất bại",
  "Muse \u4f1a\u8bdd\u68c0\u67e5\u901a\u8fc7\uff08\u672a\u914d\u7f6e\u4ee3\u7406\uff09": "Phiên Muse hợp lệ (mạng mặc định)",
  "\u4ee3\u7406\u51fa\u53e3\u4e0e Muse \u4f1a\u8bdd\u68c0\u67e5\u901a\u8fc7\uff1b\u751f\u6210\u80fd\u529b\u8bf7\u4f7f\u7528\u8d26\u53f7\u6d4b\u8bd5\u548c\u5b9e\u9645\u4efb\u52a1\u9a8c\u8bc1": "Proxy và phiên Muse hợp lệ",
  "\u4ee3\u7406\u53ef\u8fde\u63a5\uff0c\u4f46 Muse \u4f1a\u8bdd\u8ba4\u8bc1\u5931\u8d25\uff0c\u8bf7\u91cd\u65b0\u5bfc\u5165 Cookie": "Proxy thông nhưng phiên Muse lỗi, hãy nhập lại Cookie",
  "\u4ee3\u7406\u51fa\u53e3\u68c0\u6d4b\u5931\u8d25\uff0c\u8bf7\u68c0\u67e5\u4ee3\u7406\u5730\u5740\u3001\u8ba4\u8bc1\u548c\u7f51\u7edc": "Kiểm tra đầu ra proxy thất bại",
  "\u4ee3\u7406\u51fa\u53e3\u68c0\u6d4b\u672a\u6210\u529f\uff0c\u8bf7\u68c0\u67e5\u4ee3\u7406\u8fde\u63a5\u6216\u8ba4\u8bc1": "Kiểm tra đầu ra proxy thất bại, kiểm tra kết nối hoặc xác thực",
  "\u8d26\u53f7\u4ee3\u7406\u6d4f\u89c8\u5668\u8fde\u63a5\u5931\u8d25\uff0c\u8bf7\u68c0\u67e5\u8282\u70b9\u6216\u8ba4\u8bc1\uff1b\u672a\u56de\u9000\u76f4\u8fde": "Trình duyệt không kết nối được qua proxy, kiểm tra node hoặc xác thực",
  "\u8d26\u53f7\u4ee3\u7406\u8ba4\u8bc1\u5931\u8d25 (HTTP 407)\uff0c\u8bf7\u68c0\u67e5\u4ee3\u7406\u7528\u6237\u540d\u548c\u5bc6\u7801": "Sai tài khoản/mật khẩu proxy (HTTP 407)",
  "\u8d26\u53f7\u4ee3\u7406\u8ba4\u8bc1\u5931\u8d25 (HTTP 407)\uff0c\u672a\u5b8c\u6210 VM \u5524\u9192": "Sai tài khoản/mật khẩu proxy (HTTP 407), chưa đánh thức được VM",
  "\u8d26\u53f7\u4ee3\u7406\u8ba4\u8bc1\u5931\u8d25 (HTTP 407)\uff0c\u672a\u5b8c\u6210 VM \u72b6\u6001\u786e\u8ba4": "Sai tài khoản/mật khẩu proxy (HTTP 407), chưa kiểm tra được VM",
  "\u8d26\u53f7\u4ee3\u7406\u8ba4\u8bc1\u5931\u8d25 (HTTP 407)\uff0cOne-Tap \u514d\u5bc6\u7eed\u7b7e\u4e2d\u6b62": "Sai tài khoản/mật khẩu proxy (HTTP 407), dừng gia hạn One-Tap",
  "\u4f1a\u8bdd\u8ba4\u8bc1\u5931\u8d25 (/api/session HTTP 401)\uff0c\u8bf7\u5728\u5b98\u7f51\u786e\u8ba4\u767b\u5f55\u540e\u91cd\u65b0\u5bfc\u5165 cookie": "Phiên đã hết hạn (HTTP 401), cần đăng nhập lại hoặc cập nhật Cookie",
  "\u4f1a\u8bdd\u8ba4\u8bc1\u5931\u8d25 (/api/hatch/invite HTTP 401)\uff0c\u8bf7\u5728\u5b98\u7f51\u786e\u8ba4\u767b\u5f55\u540e\u91cd\u65b0\u5bfc\u5165 cookie": "Phiên đã hết hạn (HTTP 401), cần đăng nhập lại hoặc cập nhật Cookie",
  "\u4f1a\u8bdd\u8ba4\u8bc1\u5931\u8d25 (HTTP 401)\uff0c\u8bf7\u5728\u5b98\u7f51\u786e\u8ba4\u767b\u5f55\u540e\u91cd\u65b0\u5bfc\u5165 cookie": "Phiên đã hết hạn (HTTP 401), cần đăng nhập lại hoặc cập nhật Cookie",
  "\u7b49\u5f85\u751f\u6210\u8d85\u65f6\uff0c\u672a\u51fa\u73b0\u65b0\u7684\u751f\u6210\u7ed3\u679c": "Hết thời gian chờ nhưng chưa có file kết quả",
  "\u6392\u961f\u65f6\u9650\u5df2\u5230\uff0c\u5c1a\u672a\u5f00\u59cb\u751f\u6210\uff1b\u8bf7\u7a0d\u540e\u91cd\u8bd5\u6216\u8c03\u6574\u72ec\u7acb\u6392\u961f\u65f6\u9650": "Hết thời gian chờ hàng đợi, chưa bắt đầu tạo",
  "\u751f\u6210\u65f6\u9650\u5df2\u5230\uff08\u4e0d\u542b\u6392\u961f\u65f6\u95f4\uff09\uff0c\u5df2\u505c\u6b62\u7b49\u5f85": "Hết thời gian tạo, đã dừng chờ",
  "\u751f\u6210\u51c6\u5907\u8d85\u65f6\uff08\u4e0d\u542b\u6392\u961f\u65f6\u95f4\uff09\uff0c\u5c1a\u672a\u53d1\u9001\u672c\u6b21\u63d0\u793a\u8bcd": "Quá thời gian chuẩn bị, chưa gửi được prompt",
  "\u7b49\u5f85\u7a7a\u95f2\u8d26\u53f7\u8d85\u65f6\uff0c\u5f53\u524d\u6240\u6709\u8d26\u53f7\u5747\u5904\u4e8e\u7e41\u5fd9\u4e2d": "Tất cả tài khoản đều đang bận, quá thời gian chờ",
  "\u6240\u6709\u53ef\u7528\u8d26\u53f7\u5747\u5df2\u5c1d\u8bd5\uff0c\u65e0\u66f4\u591a\u5907\u7528\u8d26\u53f7": "Đã thử tất cả tài khoản khả dụng, không còn tài khoản dự phòng",
  "\u6ca1\u6709\u53ef\u7528\u8d26\u53f7": "Chưa có tài khoản khả dụng",
  "\u6ca1\u6709\u53ef\u7528\u8d26\u53f7\uff0c\u8bf7\u5148\u5728\u7ba1\u7406\u9875\u9762\u5bfc\u5165 cookie": "Chưa có tài khoản khả dụng, hãy đăng nhập hoặc nhập Cookie",
  "\u6ca1\u6709\u53ef\u7528\u7684\u751f\u6210\u8d26\u53f7\uff0c\u8bf7\u68c0\u67e5\u8d26\u53f7\u6c60": "Không có tài khoản khả dụng, kiểm tra danh sách tài khoản",
  "\u6682\u65e0\u672a\u51b7\u5374\u7684\u53ef\u7528\u89c6\u9891\u8d26\u53f7\uff0c\u8bf7\u7a0d\u540e\u518d\u8bd5\u6216\u5bfc\u5165\u65b0\u8d26\u53f7": "Tất cả tài khoản video đều đang tạm nghỉ, thử lại sau hoặc thêm tài khoản",
  "\u670d\u52a1\u91cd\u542f\u4e2d\u65ad\u4e86\u4efb\u52a1\uff0c\u8bf7\u91cd\u65b0\u63d0\u4ea4": "Tác vụ bị ngắt do máy chủ khởi động lại, hãy gửi lại",
  "\u53e6\u4e00\u8def\u5e76\u884c\u751f\u6210\u5df2\u5148\u51fa\u7247\uff0c\u672c\u8def\u5df2\u53d6\u6d88": "Đã hủy vì luồng song song khác hoàn tất trước",
  "\u5ba2\u6237\u7aef\u5df2\u65ad\u5f00\u8fde\u63a5\uff0c\u7ec8\u6b62\u751f\u6210\u4efb\u52a1": "Kết nối phía gọi đã đóng, đã dừng tác vụ",
  "Muse \u672a\u5efa\u7acb\u751f\u6210\u4f1a\u8bdd (history 404)": "Muse chưa tạo được phiên sinh media (404)",
  "Muse \u672a\u5efa\u7acb\u89c6\u9891\u4efb\u52a1\u7ebf\u7a0b\uff0c\u9875\u9762\u5728\u63d0\u4ea4\u7ed3\u675f\u540e\u6301\u7eed\u65e0\u54cd\u5e94\uff08\u5df2\u63d0\u524d\u505c\u6b62\u7b49\u5f85\uff09": "Muse không khởi tạo được luồng tạo video, đã dừng sớm",
  "\u9875\u9762\u7f51\u5173\u8fde\u63a5\u8d85\u65f6 (Connecting...)\uff0c\u6b63\u5728\u81ea\u52a8\u5207\u6362\u8d26\u53f7": "Quá thời gian kết nối cổng Muse, đang tự chuyển tài khoản",
  "muse.ai \u9875\u9762\u52a0\u8f7d\u8d85\u65f6\uff08\u672a\u51fa\u73b0\u804a\u5929\u8f93\u5165\u6846\uff09\uff0c\u8bf7\u68c0\u67e5\u670d\u52a1\u5668\u7f51\u7edc\u540e\u91cd\u8bd5\uff1b\u672a\u786e\u8ba4\u4f1a\u8bdd\u5931\u6548": "Trang Muse tải quá thời gian chờ, chưa xác nhận lỗi phiên",
  "\u989d\u5ea6\u9762\u677f\u672a\u8bfb\u5230\u6709\u6548\u6570\u636e\uff1b\u65e7\u7f13\u5b58\u672a\u8986\u76d6": "Không đọc được hạn mức từ Muse, giữ nguyên dữ liệu cũ",
  "\u989d\u5ea6\u9762\u677f\u672a\u8bfb\u5230\u6709\u6548\u7528\u91cf\uff1b\u65e7\u7f13\u5b58\u672a\u8986\u76d6": "Không đọc được hạn mức từ Muse, giữ nguyên dữ liệu cũ",
  "\u7b49\u5f85\u52a9\u624b\u56de\u590d\u8d85\u65f6": "Quá thời gian chờ Muse phản hồi",
  "\u6b63\u5728\u542f\u52a8\u4e34\u65f6\u6d4f\u89c8\u5668…": "Đang khởi động trình duyệt tạm...",
  "\u7b49\u5f85\u7528\u6237\u5728\u6d4f\u89c8\u5668\u753b\u9762\u4e2d\u5b8c\u6210 Muse \u767b\u5f55…": "Chờ đăng nhập Muse trên màn hình...",
  "\u6b63\u5728\u4fdd\u5b58\u8d26\u53f7\u51ed\u8bc1\u5230\u8d26\u53f7\u6c60…": "Đang lưu Cookie...",
  "\u5df2\u5bfc\u5165\u5e76\u901a\u8fc7\u68c0\u6d4b": "Đã nhập và đạt kiểm tra",
  "\u5df2\u66f4\u65b0\u5e76\u901a\u8fc7\u68c0\u6d4b": "Đã cập nhật và đạt kiểm tra",
  "\u5df2\u5bfc\u5165\uff0c\u90e8\u5206\u68c0\u6d4b\u672a\u901a\u8fc7": "Đã nhập, một số kiểm tra chưa đạt",
  "\u5df2\u66f4\u65b0\uff0c\u90e8\u5206\u68c0\u6d4b\u672a\u901a\u8fc7": "Đã cập nhật, một số kiểm tra chưa đạt",
  "\u4ee3\u7406\u6c60\u65e0\u7a7a\u95f2\u4ee3\u7406\uff0c\u5df2\u505c\u6b62\u8be5\u884c\uff08\u672a\u56de\u9000\u76f4\u8fde\uff09": "Hết slot proxy trống, đã dừng dòng này",
  "\u6b64\u5b9e\u4f8b\u901a\u8fc7\u955c\u50cf\u90e8\u7f72\uff0c\u8bf7\u4ece\u914d\u7f6e\u7684\u4ed3\u5e93\u5206\u652f\u6784\u5efa\u5e76\u66f4\u65b0\u5bb9\u5668": "Bản triển khai Docker, hãy build lại image để cập nhật",
  "\u4ecd\u6709\u4efb\u52a1\u6392\u961f\u6216\u8fd0\u884c\uff0c\u8bf7\u7b49\u5f85\u4efb\u52a1\u5b8c\u6210\u540e\u66f4\u65b0": "Đang có tác vụ chạy, chờ hoàn tất trước khi cập nhật",
  "\u8fdc\u7aef\u63d0\u4ea4\u8bfb\u53d6\u5931\u8d25": "Không đọc được commit từ xa",
  "\u8fdc\u7aef\u7248\u672c\u6587\u4ef6\u8bfb\u53d6\u5931\u8d25": "Không đọc được phiên bản từ xa",
  "\u672a\u89e3\u6790\u5230\u4efb\u4f55 cookie\uff0c\u8bf7\u68c0\u67e5\u683c\u5f0f": "Không phân tích được cookie, kiểm tra lại định dạng",
  "\u672a\u89e3\u6790\u5230 cookie": "Không phân tích được cookie",
  "\u5df2\u6709\u81ea\u52a8\u5bfc\u5165\u4efb\u52a1\u6b63\u5728\u8fd0\u884c\uff0c\u8bf7\u7b49\u5f85\u5b8c\u6210\u6216\u5148\u505c\u6b62": "Đang có tác vụ tự động nhập chạy",
  "One-Tap \u514d\u5bc6\u5361\u7247\u4e0d\u53ef\u7528\u6216\u5df2\u5931\u6548\uff0c\u8bf7\u5728\u5b98\u7f51\u91cd\u65b0\u767b\u5f55\u4e00\u6b21": "One-Tap đã hết hiệu lực, hãy đăng nhập lại Muse",
  "One-Tap \u514d\u5bc6\u7eed\u7b7e\u9700\u4e8c\u6b21\u9a8c\u8bc1 (2FA)": "Gia hạn One-Tap yêu cầu xác minh 2FA",
  "\u8d26\u53f7\u9700\u5728\u5b98\u7f51\u786e\u8ba4\u91cd\u65b0\u6fc0\u6d3b (reactivation_required)": "Tài khoản cần xác nhận kích hoạt lại trên muse.ai",
  "One-Tap \u514d\u5bc6\u7eed\u7b7e\u672a\u4e0b\u53d1\u65b0 hatch_sess": "Gia hạn One-Tap không cấp được phiên mới",
  "\u8d26\u53f7\u7f3a\u5c11 __Host-hatch_one_tap \u514d\u5bc6\u51ed\u636e\uff0c\u65e0\u6cd5\u81ea\u52a8\u514d\u5bc6\u7eed\u7b7e": "Thiếu cookie One-Tap, không thể tự gia hạn 30 ngày",
}

const SERVER_LEGACY_ZH_EXACT_EN: Record<string, string> = {
  "\u4ee3\u7406\u5df2\u4fee\u6539\uff0c\u8bf7\u91cd\u65b0\u6d4b\u8bd5": "Proxy changed, retest required",
  "\u4ee3\u7406\u914d\u7f6e\u5df2\u4fdd\u5b58\uff0c\u8d26\u53f7\u6d4f\u89c8\u5668\u72b6\u6001\u5f85\u6d4b\u8bd5": "Proxy saved, browser check pending",
  "\u4ee3\u7406\u5df2\u4ece\u4ee3\u7406\u6c60\u79fb\u9664": "Proxy removed from pool",
  "\u8d26\u53f7\u4e0d\u5b58\u5728": "Account not found",
  "\u8be5\u8d26\u53f7\u6ca1\u6709 cookie": "Account has no cookies",
  "\u8d26\u53f7\u65e0\u6709\u6548 cookie": "Account has no valid cookies",
  "\u8d26\u53f7\u6b63\u5728\u6267\u884c\u4efb\u52a1\u6216\u68c0\u6d4b\uff0c\u8bf7\u7a0d\u540e\u518d\u8bd5": "Account is busy, retry later",
  "\u8d26\u53f7\u6b63\u5728\u6267\u884c\u4efb\u52a1\u6216\u68c0\u6d4b\uff0c\u8bf7\u7a0d\u540e\u518d\u4fee\u6539\u4ee3\u7406": "Account is busy, retry later",
  "\u4ee3\u7406\u6c60\u6761\u76ee\u4e0d\u5b58\u5728": "Pool proxy not found",
  "\u4ee3\u7406\u6761\u76ee\u4e0d\u5b58\u5728": "Proxy not found",
  "\u4f1a\u8bdd\u6709\u6548": "Session valid",
  "\u4f1a\u8bdd\u6709\u6548\uff1b\u989d\u5ea6\u8bfb\u53d6\u5931\u8d25": "Session valid, quota read failed",
  "\u4f1a\u8bdd\u6709\u6548\uff0c\u53ef\u6b63\u5e38\u751f\u6210": "Session valid",
  "\u5df2\u66f4\u65b0 cookie": "Cookies updated",
  "\u5df2\u624b\u52a8\u89e3\u9664\u89c6\u9891\u51b7\u5374": "Video cooldown cleared",
  "\u8fd17\u5929\u89c6\u9891\u989d\u5ea6\u5df2\u8fbe\u4e0a\u9650": "7-day video limit reached",
  "24h\u89c6\u9891\u989d\u5ea6\u5df2\u8fbe\u4e0a\u9650": "24h video limit reached",
  "\u89c6\u9891\u989d\u5ea6\u5df2\u8fbe\u4e0a\u9650": "Video quota reached",
  "\u751f\u6210\u8d85\u65f6": "Generation timed out",
  "Muse \u4f1a\u8bdd\u8ba4\u8bc1\u5931\u8d25": "Muse session authentication failed",
  "Muse \u4f1a\u8bdd\u68c0\u67e5\u901a\u8fc7\uff08\u672a\u914d\u7f6e\u4ee3\u7406\uff09": "Muse session valid (default network)",
  "\u4ee3\u7406\u51fa\u53e3\u4e0e Muse \u4f1a\u8bdd\u68c0\u67e5\u901a\u8fc7\uff1b\u751f\u6210\u80fd\u529b\u8bf7\u4f7f\u7528\u8d26\u53f7\u6d4b\u8bd5\u548c\u5b9e\u9645\u4efb\u52a1\u9a8c\u8bc1": "Proxy egress and Muse session verified",
  "\u4ee3\u7406\u53ef\u8fde\u63a5\uff0c\u4f46 Muse \u4f1a\u8bdd\u8ba4\u8bc1\u5931\u8d25\uff0c\u8bf7\u91cd\u65b0\u5bfc\u5165 Cookie": "Proxy reachable, Muse session failed",
  "\u4ee3\u7406\u51fa\u53e3\u68c0\u6d4b\u5931\u8d25\uff0c\u8bf7\u68c0\u67e5\u4ee3\u7406\u5730\u5740\u3001\u8ba4\u8bc1\u548c\u7f51\u7edc": "Proxy egress check failed",
  "\u4ee3\u7406\u51fa\u53e3\u68c0\u6d4b\u672a\u6210\u529f\uff0c\u8bf7\u68c0\u67e5\u4ee3\u7406\u8fde\u63a5\u6216\u8ba4\u8bc1": "Proxy egress check failed, verify proxy and credentials",
  "\u8d26\u53f7\u4ee3\u7406\u6d4f\u89c8\u5668\u8fde\u63a5\u5931\u8d25\uff0c\u8bf7\u68c0\u67e5\u8282\u70b9\u6216\u8ba4\u8bc1\uff1b\u672a\u56de\u9000\u76f4\u8fde": "Browser proxy connection failed, check node or auth",
  "\u8d26\u53f7\u4ee3\u7406\u8ba4\u8bc1\u5931\u8d25 (HTTP 407)\uff0c\u8bf7\u68c0\u67e5\u4ee3\u7406\u7528\u6237\u540d\u548c\u5bc6\u7801": "Proxy auth failed (HTTP 407), check username/password",
  "\u8d26\u53f7\u4ee3\u7406\u8ba4\u8bc1\u5931\u8d25 (HTTP 407)\uff0c\u672a\u5b8c\u6210 VM \u5524\u9192": "Proxy auth failed (HTTP 407) during VM wake",
  "\u8d26\u53f7\u4ee3\u7406\u8ba4\u8bc1\u5931\u8d25 (HTTP 407)\uff0c\u672a\u5b8c\u6210 VM \u72b6\u6001\u786e\u8ba4": "Proxy auth failed (HTTP 407) during VM check",
  "\u8d26\u53f7\u4ee3\u7406\u8ba4\u8bc1\u5931\u8d25 (HTTP 407)\uff0cOne-Tap \u514d\u5bc6\u7eed\u7b7e\u4e2d\u6b62": "Proxy auth failed (HTTP 407), One-Tap renewal stopped",
  "\u4f1a\u8bdd\u8ba4\u8bc1\u5931\u8d25 (/api/session HTTP 401)\uff0c\u8bf7\u5728\u5b98\u7f51\u786e\u8ba4\u767b\u5f55\u540e\u91cd\u65b0\u5bfc\u5165 cookie": "Session expired (HTTP 401), sign in again or update cookies",
  "\u4f1a\u8bdd\u8ba4\u8bc1\u5931\u8d25 (/api/hatch/invite HTTP 401)\uff0c\u8bf7\u5728\u5b98\u7f51\u786e\u8ba4\u767b\u5f55\u540e\u91cd\u65b0\u5bfc\u5165 cookie": "Session expired (HTTP 401), sign in again or update cookies",
  "\u4f1a\u8bdd\u8ba4\u8bc1\u5931\u8d25 (HTTP 401)\uff0c\u8bf7\u5728\u5b98\u7f51\u786e\u8ba4\u767b\u5f55\u540e\u91cd\u65b0\u5bfc\u5165 cookie": "Session expired (HTTP 401), sign in again or update cookies",
  "\u7b49\u5f85\u751f\u6210\u8d85\u65f6\uff0c\u672a\u51fa\u73b0\u65b0\u7684\u751f\u6210\u7ed3\u679c": "Generation timed out with no output media",
  "\u6392\u961f\u65f6\u9650\u5df2\u5230\uff0c\u5c1a\u672a\u5f00\u59cb\u751f\u6210\uff1b\u8bf7\u7a0d\u540e\u91cd\u8bd5\u6216\u8c03\u6574\u72ec\u7acb\u6392\u961f\u65f6\u9650": "Queue timeout reached before generation started",
  "\u751f\u6210\u65f6\u9650\u5df2\u5230\uff08\u4e0d\u542b\u6392\u961f\u65f6\u95f4\uff09\uff0c\u5df2\u505c\u6b62\u7b49\u5f85": "Generation time limit reached",
  "\u751f\u6210\u51c6\u5907\u8d85\u65f6\uff08\u4e0d\u542b\u6392\u961f\u65f6\u95f4\uff09\uff0c\u5c1a\u672a\u53d1\u9001\u672c\u6b21\u63d0\u793a\u8bcd": "Preparation timed out before sending prompt",
  "\u7b49\u5f85\u7a7a\u95f2\u8d26\u53f7\u8d85\u65f6\uff0c\u5f53\u524d\u6240\u6709\u8d26\u53f7\u5747\u5904\u4e8e\u7e41\u5fd9\u4e2d": "All accounts are busy, wait timed out",
  "\u6240\u6709\u53ef\u7528\u8d26\u53f7\u5747\u5df2\u5c1d\u8bd5\uff0c\u65e0\u66f4\u591a\u5907\u7528\u8d26\u53f7": "All available accounts tried, no fallback left",
  "\u6ca1\u6709\u53ef\u7528\u8d26\u53f7": "No available accounts",
  "\u6ca1\u6709\u53ef\u7528\u8d26\u53f7\uff0c\u8bf7\u5148\u5728\u7ba1\u7406\u9875\u9762\u5bfc\u5165 cookie": "No available accounts, import cookies first",
  "\u6ca1\u6709\u53ef\u7528\u7684\u751f\u6210\u8d26\u53f7\uff0c\u8bf7\u68c0\u67e5\u8d26\u53f7\u6c60": "No accounts available for generation",
  "\u6682\u65e0\u672a\u51b7\u5374\u7684\u53ef\u7528\u89c6\u9891\u8d26\u53f7\uff0c\u8bf7\u7a0d\u540e\u518d\u8bd5\u6216\u5bfc\u5165\u65b0\u8d26\u53f7": "All video accounts are cooling down, retry later or add accounts",
  "\u670d\u52a1\u91cd\u542f\u4e2d\u65ad\u4e86\u4efb\u52a1\uff0c\u8bf7\u91cd\u65b0\u63d0\u4ea4": "Interrupted by server restart, please resubmit",
  "\u53e6\u4e00\u8def\u5e76\u884c\u751f\u6210\u5df2\u5148\u51fa\u7247\uff0c\u672c\u8def\u5df2\u53d6\u6d88": "Cancelled because parallel attempt finished first",
  "\u5ba2\u6237\u7aef\u5df2\u65ad\u5f00\u8fde\u63a5\uff0c\u7ec8\u6b62\u751f\u6210\u4efb\u52a1": "Client disconnected, task stopped",
  "Muse \u672a\u5efa\u7acb\u751f\u6210\u4f1a\u8bdd (history 404)": "Muse did not create generation session (404)",
  "Muse \u672a\u5efa\u7acb\u89c6\u9891\u4efb\u52a1\u7ebf\u7a0b\uff0c\u9875\u9762\u5728\u63d0\u4ea4\u7ed3\u675f\u540e\u6301\u7eed\u65e0\u54cd\u5e94\uff08\u5df2\u63d0\u524d\u505c\u6b62\u7b49\u5f85\uff09": "Muse did not start video thread, aborted early",
  "\u9875\u9762\u7f51\u5173\u8fde\u63a5\u8d85\u65f6 (Connecting...)\uff0c\u6b63\u5728\u81ea\u52a8\u5207\u6362\u8d26\u53f7": "Muse gateway timed out, switching account",
  "muse.ai \u9875\u9762\u52a0\u8f7d\u8d85\u65f6\uff08\u672a\u51fa\u73b0\u804a\u5929\u8f93\u5165\u6846\uff09\uff0c\u8bf7\u68c0\u67e5\u670d\u52a1\u5668\u7f51\u7edc\u540e\u91cd\u8bd5\uff1b\u672a\u786e\u8ba4\u4f1a\u8bdd\u5931\u6548": "Muse page load timed out, session not confirmed invalid",
  "\u989d\u5ea6\u9762\u677f\u672a\u8bfb\u5230\u6709\u6548\u6570\u636e\uff1b\u65e7\u7f13\u5b58\u672a\u8986\u76d6": "Could not read quota from Muse, kept previous cache",
  "\u989d\u5ea6\u9762\u677f\u672a\u8bfb\u5230\u6709\u6548\u7528\u91cf\uff1b\u65e7\u7f13\u5b58\u672a\u8986\u76d6": "Could not read quota from Muse, kept previous cache",
  "\u7b49\u5f85\u52a9\u624b\u56de\u590d\u8d85\u65f6": "Timed out waiting for Muse reply",
  "\u6b63\u5728\u542f\u52a8\u4e34\u65f6\u6d4f\u89c8\u5668…": "Starting temporary browser...",
  "\u7b49\u5f85\u7528\u6237\u5728\u6d4f\u89c8\u5668\u753b\u9762\u4e2d\u5b8c\u6210 Muse \u767b\u5f55…": "Waiting for Muse login...",
  "\u6b63\u5728\u4fdd\u5b58\u8d26\u53f7\u51ed\u8bc1\u5230\u8d26\u53f7\u6c60…": "Saving cookies...",
  "\u5df2\u5bfc\u5165\u5e76\u901a\u8fc7\u68c0\u6d4b": "Imported and verified",
  "\u5df2\u66f4\u65b0\u5e76\u901a\u8fc7\u68c0\u6d4b": "Updated and verified",
  "\u5df2\u5bfc\u5165\uff0c\u90e8\u5206\u68c0\u6d4b\u672a\u901a\u8fc7": "Imported with warnings",
  "\u5df2\u66f4\u65b0\uff0c\u90e8\u5206\u68c0\u6d4b\u672a\u901a\u8fc7": "Updated with warnings",
  "\u4ee3\u7406\u6c60\u65e0\u7a7a\u95f2\u4ee3\u7406\uff0c\u5df2\u505c\u6b62\u8be5\u884c\uff08\u672a\u56de\u9000\u76f4\u8fde\uff09": "No free proxy slots, stopped",
  "\u6b64\u5b9e\u4f8b\u901a\u8fc7\u955c\u50cf\u90e8\u7f72\uff0c\u8bf7\u4ece\u914d\u7f6e\u7684\u4ed3\u5e93\u5206\u652f\u6784\u5efa\u5e76\u66f4\u65b0\u5bb9\u5668": "Managed image deployment, rebuild container to update",
  "\u4ecd\u6709\u4efb\u52a1\u6392\u961f\u6216\u8fd0\u884c\uff0c\u8bf7\u7b49\u5f85\u4efb\u52a1\u5b8c\u6210\u540e\u66f4\u65b0": "Tasks are still running, wait before updating",
  "\u8fdc\u7aef\u63d0\u4ea4\u8bfb\u53d6\u5931\u8d25": "Failed to fetch remote commits",
  "\u8fdc\u7aef\u7248\u672c\u6587\u4ef6\u8bfb\u53d6\u5931\u8d25": "Failed to fetch remote version",
  "\u672a\u89e3\u6790\u5230\u4efb\u4f55 cookie\uff0c\u8bf7\u68c0\u67e5\u683c\u5f0f": "No cookies parsed, check format",
  "\u672a\u89e3\u6790\u5230 cookie": "No cookies parsed",
  "\u5df2\u6709\u81ea\u52a8\u5bfc\u5165\u4efb\u52a1\u6b63\u5728\u8fd0\u884c\uff0c\u8bf7\u7b49\u5f85\u5b8c\u6210\u6216\u5148\u505c\u6b62": "An auto-import job is already running",
  "One-Tap \u514d\u5bc6\u5361\u7247\u4e0d\u53ef\u7528\u6216\u5df2\u5931\u6548\uff0c\u8bf7\u5728\u5b98\u7f51\u91cd\u65b0\u767b\u5f55\u4e00\u6b21": "One-Tap credential expired, sign in on muse.ai",
  "One-Tap \u514d\u5bc6\u7eed\u7b7e\u9700\u4e8c\u6b21\u9a8c\u8bc1 (2FA)": "One-Tap renewal requires 2FA",
  "\u8d26\u53f7\u9700\u5728\u5b98\u7f51\u786e\u8ba4\u91cd\u65b0\u6fc0\u6d3b (reactivation_required)": "Account requires reactivation on muse.ai",
  "One-Tap \u514d\u5bc6\u7eed\u7b7e\u672a\u4e0b\u53d1\u65b0 hatch_sess": "One-Tap renewal returned no new session",
  "\u8d26\u53f7\u7f3a\u5c11 __Host-hatch_one_tap \u514d\u5bc6\u51ed\u636e\uff0c\u65e0\u6cd5\u81ea\u52a8\u514d\u5bc6\u7eed\u7b7e": "Missing One-Tap cookie for 30-day auto renewal",
}

const WRAPPER_PREFIXES: Array<[RegExp, Record<Lang, string>, boolean?]> = [
  [/^(?:Keep-alive unconfirmed \(status kept\)|\u4fdd\u6d3b\u672a\u786e\u8ba4\uff08\u4fdd\u7559\u8d26\u53f7\u72b6\u6001\uff09):\s*(.+)$/, { vi: "Gia hạn chưa xác nhận (giữ trạng thái cũ)", en: "Keep-alive unconfirmed (status kept)" }],
  [/^(?:Check unconfirmed \(status kept\)|\u6d4b\u8bd5\u672a\u786e\u8ba4\uff08\u4fdd\u7559\u8d26\u53f7\u72b6\u6001\uff09):\s*(.+)$/, { vi: "Kiểm tra chưa xác nhận (giữ trạng thái cũ)", en: "Check unconfirmed (status kept)" }],
  [/^(?:Keep-alive auth failed|\u4fdd\u6d3b\u8ba4\u8bc1\u5931\u8d25):\s*(.+)$/, { vi: "Xác thực gia hạn lỗi", en: "Keep-alive auth failed" }],
  [/^(?:Quota check failed|\u989d\u5ea6\u67e5\u8be2\u5931\u8d25):\s*(.+)$/, { vi: "Lỗi kiểm tra hạn mức", en: "Quota check failed" }],
  [/^(?:Proxy error|\u4ee3\u7406\u5f02\u5e38):\s*(.+)$/, { vi: "Lỗi proxy", en: "Proxy error" }],
  [/^(?:Task error|\u4efb\u52a1\u5f02\u5e38):\s*(.+)$/, { vi: "Lỗi tác vụ", en: "Task error" }, true],
  [/^(?:Quota limited|\u989d\u5ea6\u53d7\u9650):\s*(.+)$/, { vi: "Giới hạn hạn mức", en: "Quota limited" }],
  [/^(?:Timed out during overload|\u8fc7\u8f7d\u671f\u95f4\u4efb\u52a1\u8d85\u65f6):\s*(.+)$/, { vi: "Quá thời gian khi Muse quá tải", en: "Timed out during overload" }],
  [/^(?:Generation failed|\u751f\u6210\u5931\u8d25):\s*(.+)$/, { vi: "Tạo thất bại", en: "Generation failed" }],
  [/^(?:Guided login failed|\u5f15\u5bfc\u767b\u5f55\u5931\u8d25):\s*(.+)$/, { vi: "Đăng nhập thất bại", en: "Guided login failed" }],
]

const SERVER_LEGACY_ZH_PATTERNS_VI: Array<[RegExp, string]> = [
  [/^\u7f3a\u5c11\u6838\u5fc3 cookie\uff1a(.*?)\uff0c\u8be5\u8d26\u53f7\u53ef\u80fd\u65e0\u6cd5\u751f\u6210$/, "Thiếu cookie cốt lõi: $1"],
  [/^\u5df2\u6dfb\u52a0\u8d26\u53f7:\s*(.*)$/, "Đã thêm: $1"],
  [/^\u5df2\u66f4\u65b0\u8d26\u53f7:\s*(.*)$/, "Đã cập nhật: $1"],
  [/^\u8d26\u53f7\u4ee3\u7406\u8bf7\u6c42(?:\s+\S+)?\s*\u5931\u8d25\s*\(([^)]+)\).*$/, "Lỗi kết nối qua proxy ($1), kiểm tra node hoặc xác thực"],
  [/^\u7ecf\u8d26\u53f7\u4ee3\u7406\u5524\u9192\u6216\u786e\u8ba4 VM \u5931\u8d25\s*\(([^)]+)\).*$/, "Không đánh thức được VM qua proxy ($1)"],
  [/^(\S+)\s+\u7f51\u7edc\u8bf7\u6c42\u5931\u8d25\s*\(([^)]+)\).*$/, "Lỗi mạng khi gọi $1 ($2)"],
  [/^\u989d\u5ea6\u63a5\u53e3\u672a\u8fd4\u56de\u6709\u6548\u7528\u91cf\s*\((HTTP \d+)\)$/, "API hạn mức không trả dữ liệu hợp lệ ($1)"],
  [/^([^\uff1b;]+)[\uff1b;]\u989d\u5ea6\u7f13\u5b58\u672a\u66f4\u65b0$/, "Chưa cập nhật được hạn mức ($1), giữ dữ liệu cũ"],
  [/^(\/api\/\S+)\s+HTTP\s+(\d+)[\uff1a:]\s*.*$/, "Muse trả về $2 tại $1, chưa kết luận lỗi Cookie"],
  [/^(\/api\/\S+)\s+HTTP\s+200\s+\u672a\u8fd4\u56de\s+assigned\s+\u4f1a\u8bdd\uff08status=([^\uff09]+)\uff09.*$/, "Muse chưa cấp workspace (status=$2), đã giữ Cookie mới"],
  [/^(\/api\/\S+)\s+HTTP\s+200\s+\u8fd4\u56de\u975e\s*JSON.*$/, "Muse trả phản hồi không hợp lệ tại $1, chưa xác nhận phiên"],
  [/^Noise\s*(?:\u5bf9\u8bdd)?\u8f6e\u8be2\u65ad\u8fde(?:\s*\(([^)]+)\))?(?::\s*(.*))?$/, "Mất kết nối phiên tới máy chủ Muse"],
  [/^Noise\s*(?:\u5bf9\u8bdd)?\u91cd\u8fde\u5931\u8d25:\s*(.*)$/, "Không kết nối lại được tới máy chủ Muse"],
  [/^\u4f1a\u8bdd\u5df2\u88ab muse\.ai \u767b\u51fa.*$/, "Phiên đã bị Muse đăng xuất, cần đăng nhập lại"],
  [/^\u5168\u90e8\u89c6\u9891\u8d26\u53f7\u5747\u5728\u989d\u5ea6\u51b7\u5374\u4e2d.*\u9884\u8ba1\u6700\u65e9\s*([^\s\uff0c,]+)\s*\u6062\u590d.*$/, "Tất cả tài khoản video đang tạm nghỉ, sớm nhất hồi lúc $1"],
  [/^\u5f53\u524d\u53ef\u7528\u8d26\u53f7\u7684 24 \u5c0f\u65f6\u89c6\u9891\u989d\u5ea6\u5747\u5728\u51b7\u5374\u4e2d\uff0c\u6700\u65e9\u7ea6\s*(\d+)\s*\u5206\u949f\u540e\uff08([^\uff09]+)\uff09\u81ea\u52a8\u6062\u590d$/, "Tất cả tài khoản video đang tạm nghỉ, sớm nhất hồi sau $1 phút ($2)"],
  [/^\u6307\u5b9a\u8d26\u53f7\s*(.*?)\s*\u4e0d\u5b58\u5728\u6216\u5df2\u7981\u7528$/, "Tài khoản $1 không tồn tại hoặc đang tắt"],
  [/^\u68c0\u6d4b\u5230\u4eba\u5de5\u9a8c\u8bc1\uff08(.+)\uff09\uff0c\u8bf7\u6253\u5f00\u753b\u9762\u624b\u52a8\u5b8c\u6210$/, "Cần xác minh tay ($1)"],
  [/^\u9875\u9762\u63d0\u793a\u9519\u8bef\uff08(.+)\uff09\uff0c\u5df2\u6682\u505c\u907f\u514d\u91cd\u590d\u63d0\u4ea4$/, "Lỗi trang ($1), đã tạm dừng"],
  [/^\u4ee3\u7406\s*(.*?)\s*\u5df2\u8fbe\u4e0a\u9650\uff08(\d+)\/(\d+)\s*\u4e2a\u8d26\u53f7\uff09\uff0c\u5df2\u963b\u6b62\u7ed1\u5b9a$/, "Proxy $1 đạt giới hạn ($2/$3)"],
  [/^One-Tap\s+\u514d\u5bc6\u7eed\u7b7e\u88ab\u62d2\s*\((HTTP \d+)\)$/, "Gia hạn One-Tap bị từ chối ($1)"],
  [/^One-Tap\s+\u514d\u5bc6\u7eed\u7b7e\u4e0d\u53ef\u7528\s*\(([^)]+)\)$/, "Gia hạn One-Tap không khả dụng ($1)"],
]

const SERVER_LEGACY_ZH_PATTERNS_EN: Array<[RegExp, string]> = [
  [/^\u7f3a\u5c11\u6838\u5fc3 cookie\uff1a(.*?)\uff0c\u8be5\u8d26\u53f7\u53ef\u80fd\u65e0\u6cd5\u751f\u6210$/, "Missing required cookie: $1"],
  [/^\u5df2\u6dfb\u52a0\u8d26\u53f7:\s*(.*)$/, "Added: $1"],
  [/^\u5df2\u66f4\u65b0\u8d26\u53f7:\s*(.*)$/, "Updated: $1"],
  [/^\u8d26\u53f7\u4ee3\u7406\u8bf7\u6c42(?:\s+\S+)?\s*\u5931\u8d25\s*\(([^)]+)\).*$/, "Proxy request failed ($1), check proxy or auth"],
  [/^\u7ecf\u8d26\u53f7\u4ee3\u7406\u5524\u9192\u6216\u786e\u8ba4 VM \u5931\u8d25\s*\(([^)]+)\).*$/, "Failed to wake/check VM via proxy ($1)"],
  [/^(\S+)\s+\u7f51\u7edc\u8bf7\u6c42\u5931\u8d25\s*\(([^)]+)\).*$/, "Network request to $1 failed ($2)"],
  [/^\u989d\u5ea6\u63a5\u53e3\u672a\u8fd4\u56de\u6709\u6548\u7528\u91cf\s*\((HTTP \d+)\)$/, "Quota API returned no valid usage ($1)"],
  [/^([^\uff1b;]+)[\uff1b;]\u989d\u5ea6\u7f13\u5b58\u672a\u66f4\u65b0$/, "Quota cache not updated ($1)"],
  [/^(\/api\/\S+)\s+HTTP\s+(\d+)[\uff1a:]\s*.*$/, "Muse returned $2 on $1, cookie not confirmed invalid"],
  [/^(\/api\/\S+)\s+HTTP\s+200\s+\u672a\u8fd4\u56de\s+assigned\s+\u4f1a\u8bdd\uff08status=([^\uff09]+)\uff09.*$/, "Workspace not assigned yet (status=$2), rotated cookie saved"],
  [/^(\/api\/\S+)\s+HTTP\s+200\s+\u8fd4\u56de\u975e\s*JSON.*$/, "Invalid non-JSON response on $1, session unconfirmed"],
  [/^Noise\s*(?:\u5bf9\u8bdd)?\u8f6e\u8be2\u65ad\u8fde(?:\s*\(([^)]+)\))?(?::\s*(.*))?$/, "Lost connection to Muse VM session"],
  [/^Noise\s*(?:\u5bf9\u8bdd)?\u91cd\u8fde\u5931\u8d25:\s*(.*)$/, "Failed to reconnect to Muse VM session"],
  [/^\u4f1a\u8bdd\u5df2\u88ab muse\.ai \u767b\u51fa.*$/, "Signed out by Muse, please sign in again"],
  [/^\u5168\u90e8\u89c6\u9891\u8d26\u53f7\u5747\u5728\u989d\u5ea6\u51b7\u5374\u4e2d.*\u9884\u8ba1\u6700\u65e9\s*([^\s\uff0c,]+)\s*\u6062\u590d.*$/, "All video accounts cooling down, earliest recovery at $1"],
  [/^\u5f53\u524d\u53ef\u7528\u8d26\u53f7\u7684 24 \u5c0f\u65f6\u89c6\u9891\u989d\u5ea6\u5747\u5728\u51b7\u5374\u4e2d\uff0c\u6700\u65e9\u7ea6\s*(\d+)\s*\u5206\u949f\u540e\uff08([^\uff09]+)\uff09\u81ea\u52a8\u6062\u590d$/, "All video accounts cooling down, earliest recovery in ~$1m ($2)"],
  [/^\u6307\u5b9a\u8d26\u53f7\s*(.*?)\s*\u4e0d\u5b58\u5728\u6216\u5df2\u7981\u7528$/, "Account $1 not found or disabled"],
  [/^\u68c0\u6d4b\u5230\u4eba\u5de5\u9a8c\u8bc1\uff08(.+)\uff09\uff0c\u8bf7\u6253\u5f00\u753b\u9762\u624b\u52a8\u5b8c\u6210$/, "Human verification required ($1)"],
  [/^\u9875\u9762\u63d0\u793a\u9519\u8bef\uff08(.+)\uff09\uff0c\u5df2\u6682\u505c\u907f\u514d\u91cd\u590d\u63d0\u4ea4$/, "Page error ($1), paused"],
  [/^\u4ee3\u7406\s*(.*?)\s*\u5df2\u8fbe\u4e0a\u9650\uff08(\d+)\/(\d+)\s*\u4e2a\u8d26\u53f7\uff09\uff0c\u5df2\u963b\u6b62\u7ed1\u5b9a$/, "Proxy $1 at capacity ($2/$3)"],
  [/^One-Tap\s+\u514d\u5bc6\u7eed\u7b7e\u88ab\u62d2\s*\((HTTP \d+)\)$/, "One-Tap renewal rejected ($1)"],
  [/^One-Tap\s+\u514d\u5bc6\u7eed\u7b7e\u4e0d\u53ef\u7528\s*\(([^)]+)\)$/, "One-Tap renewal unavailable ($1)"],
]

// Canonical English backend messages -> Vietnamese UI translations.
const SERVER_EN_EXACT_VI: Record<string, string> = {
  "Invalid password": "Sai mật khẩu",
  "Invalid API key": "API Key không đúng",
  "Invalid or missing API key (provide x-api-key or Authorization: Bearer)": "Thiếu hoặc sai API Key",
  "Current password is incorrect": "Mật khẩu hiện tại không đúng",
  "Password must be at least 4 characters": "Mật khẩu tối thiểu 4 ký tự",
  "Admin password already configured": "Mật khẩu quản trị đã được thiết lập",
  "Too many failed attempts, try again later": "Thử sai quá nhiều lần, vui lòng thử lại sau",
  "Cross-origin request blocked": "Yêu cầu khác nguồn bị chặn",
  "Custom domain contains invalid characters": "Tên miền chứa ký tự không hợp lệ",
  "Invalid domain name, use a hostname like api.example.com": "Tên miền không hợp lệ, hãy nhập dạng như api.tenmien.com",
  "Sign in to Cloudflare first before starting Custom Domain mode": "Hãy đăng nhập Cloudflare trước khi bật chế độ Domain riêng",
  "Enter a domain name such as api.yourdomain.com": "Vui lòng nhập tên miền (ví dụ api.tenmien.com)",
  "Domain does not belong to the Cloudflare zone you authorized, sign in again and select the matching domain": "Tên miền không thuộc domain bạn đã chọn khi đăng nhập Cloudflare, hãy đăng nhập lại và chọn đúng domain",
  "Cloudflare authorization expired or invalid, please sign in to Cloudflare again": "Phiên xác thực Cloudflare đã hết hạn hoặc không hợp lệ, vui lòng đăng nhập lại",
  "A conflicting DNS record already exists on Cloudflare for this hostname": "Tên miền này đang có bản ghi DNS xung đột trên Cloudflare",
  "Cloudflare login timed out, please try again": "Quá thời gian chờ đăng nhập Cloudflare, vui lòng thử lại",
  "Timed out waiting for Cloudflare Tunnel connection": "Quá thời gian chờ kết nối tới Cloudflare Tunnel",
  "Failed to create Cloudflare Quick Tunnel, check network connection": "Không tạo được Cloudflare Quick Tunnel, hãy kiểm tra kết nối mạng",
  "Tunnel mode must be 'quick' or 'domain'": "Chế độ tunnel không hợp lệ",
  "Remote admin access is disabled while tunnel API-only mode is active.": "Truy cập quản trị từ xa đang tắt ở chế độ chỉ mở API qua Tunnel.",
  "ws handshake timed out": "Quá thời gian bắt tay kết nối tới máy chủ Muse",
  "chat/stream retries exhausted": "Thử kết nối luồng Muse nhiều lần đều thất bại",
  "Proxy changed, retest required": "Proxy đã thay đổi, cần kiểm tra lại",
  "Proxy saved, browser check pending": "Đã lưu proxy, cần kiểm tra trình duyệt",
  "Proxy removed from pool": "Proxy đã bị gỡ khỏi pool",
  "Selected pool proxy failed IP quality check or is disabled": "Proxy đã chọn không đạt kiểm tra chất lượng IP hoặc đang bị tắt",
  "Proxy IP blocked by Muse region check": "IP proxy bị Muse chặn theo khu vực",
  "Could not determine proxy country": "Không xác định được quốc gia của IP proxy",
  "muse.ai unreachable through proxy": "Không kết nối được tới muse.ai qua proxy này",
  "Account requires Meta age verification, reset aborted to protect workspace": "Tài khoản bị Meta yêu cầu xác minh độ tuổi, đã hủy reset để bảo vệ workspace",
  "Invalid age-verification response before reset": "Phản hồi kiểm tra độ tuổi không hợp lệ, đã hủy reset",
  "Confidential VM cannot be reset via HTTP, use Open Browser": "Confidential VM không thể reset qua HTTP, hãy dùng Mở trình duyệt",
  "Switch to a healthy supported-region proxy before resetting VM": "Hãy đổi sang proxy khả dụng thuộc vùng được hỗ trợ trước khi reset VM",
  "VM reset acknowledgement missing": "Muse không xác nhận lệnh reset VM",
  "Unexpected /api/session payload before reset": "Phản hồi /api/session không hợp lệ trước khi reset VM",
  "Muse refused VM reset": "Muse từ chối reset VM",
  "New VM lease rejected (HTTP 403): proxy IP blocked by Muse region check": "Muse từ chối cấp VM mới (HTTP 403): IP proxy bị Muse chặn theo khu vực",
  "New VM lease rejected (HTTP 403): Meta age verification required": "Muse từ chối cấp VM mới (HTTP 403): Meta yêu cầu xác minh độ tuổi",
  "New VM lease rejected (HTTP 403): verification or region gate": "Muse từ chối cấp VM mới (HTTP 403): yêu cầu xác minh hoặc chặn khu vực",
  "Account not found": "Tài khoản không tồn tại",
  "Account has no cookies": "Tài khoản chưa có Cookie",
  "Account has no valid cookies": "Tài khoản chưa có Cookie hợp lệ",
  "Account is busy, retry later": "Tài khoản đang chạy tác vụ, thử lại sau",
  "Pool proxy not found": "Không tìm thấy proxy trong pool",
  "Proxy not found": "Không tìm thấy proxy",
  "Proxy name cannot be empty": "Tên proxy không được để trống",
  "Proxy URL is required": "Vui lòng nhập địa chỉ proxy",
  "Proxy URL is empty": "Địa chỉ proxy trống",
  "Provide a proxy URL or save a proxy on this account first": "Nhập địa chỉ proxy hoặc lưu proxy cho tài khoản trước",
  "Provide a proxy URL or batch list": "Vui lòng nhập địa chỉ proxy hoặc danh sách",
  "Provide at least one WireGuard .conf": "Vui lòng cung cấp ít nhất một tệp WireGuard .conf",
  "WireGuard config is empty": "Nội dung cấu hình WireGuard đang trống",
  "WireGuard config must contain [Interface] and [Peer] sections": "Cấu hình WireGuard phải có phần [Interface] và [Peer]",
  "WireGuard [Peer] is missing Endpoint": "Phần [Peer] của WireGuard thiếu Endpoint",
  "wireproxy binary not found, cannot start WireGuard tunnel": "Chưa có wireproxy, không thể bật tunnel WireGuard",
  "WireGuard proxy is disabled, enable it before testing": "Proxy WireGuard đang tắt, hãy bật trước khi kiểm tra",
  "Session valid": "Phiên hợp lệ",
  "Session valid, quota read failed": "Phiên hợp lệ, chưa đọc được hạn mức",
  "Cookies updated": "Đã cập nhật Cookie",
  "Video cooldown cleared": "Đã gỡ tạm nghỉ video",
  "7-day video limit reached": "Hết hạn mức video 7 ngày",
  "24h video limit reached": "Hết hạn mức video 24h",
  "Video quota reached": "Hết hạn mức video",
  "Account quota exhausted": "Hết hạn mức tài khoản",
  "Generation timed out": "Quá thời gian tạo",
  "Generation timed out with no output media": "Hết thời gian chờ nhưng chưa có file kết quả",
  "Queue timeout reached before generation started": "Hết thời gian chờ hàng đợi, chưa bắt đầu tạo",
  "Generation time limit reached": "Hết thời gian tạo, đã dừng chờ",
  "Preparation timed out before sending prompt": "Quá thời gian chuẩn bị, chưa gửi được prompt",
  "Timed out waiting for chat slot": "Quá thời gian chờ luồng chat",
  "All accounts are busy, wait timed out": "Tất cả tài khoản đều đang bận, quá thời gian chờ",
  "All available accounts tried, no fallback left": "Đã thử tất cả tài khoản khả dụng, không còn tài khoản dự phòng",
  "No available accounts": "Chưa có tài khoản khả dụng",
  "No available accounts, import cookies first": "Chưa có tài khoản khả dụng, hãy đăng nhập hoặc nhập Cookie",
  "No accounts available for generation": "Không có tài khoản khả dụng, kiểm tra danh sách tài khoản",
  "All video accounts are cooling down, retry later or add accounts": "Tất cả tài khoản video đều đang tạm nghỉ, thử lại sau hoặc thêm tài khoản",
  "Interrupted by server restart, please resubmit": "Tác vụ bị ngắt do máy chủ khởi động lại, hãy gửi lại",
  "Cancelled because parallel attempt finished first": "Đã hủy vì luồng song song khác hoàn tất trước",
  "Client disconnected, task stopped": "Kết nối phía gọi đã đóng, đã dừng tác vụ",
  "Task cancelled": "Đã hủy tác vụ",
  "Muse media service overloaded (503)": "Dịch vụ tạo media của Muse đang quá tải (503), thử lại sau",
  "Region or IP not supported by Muse": "IP/khu vực không được Muse hỗ trợ",
  "Prompt rejected by Muse content policy": "Nội dung bị Muse từ chối theo chính sách",
  "Muse acknowledged without returning media": "Muse chỉ phản hồi xác nhận, chưa trả file",
  "Muse returned text only without media": "Muse chỉ trả về chữ, không có file",
  "Muse did not create generation session (404)": "Muse chưa tạo được phiên sinh media (404)",
  "Muse did not start video thread, aborted early": "Muse không khởi tạo được luồng tạo video, đã dừng sớm",
  "Muse gateway timed out, switching account": "Quá thời gian kết nối cổng Muse, đang tự chuyển tài khoản",
  "Muse page load timed out, session not confirmed invalid": "Trang Muse tải quá thời gian chờ, chưa xác nhận lỗi phiên",
  "Could not read quota from Muse, kept previous cache": "Không đọc được hạn mức từ Muse, giữ nguyên dữ liệu cũ",
  "Timed out waiting for Muse reply": "Quá thời gian chờ Muse phản hồi",
  "Timed out waiting for first reply token": "Quá thời gian chờ Muse bắt đầu trả lời",
  "Muse VM connection timed out (Still sending)": "Quá thời gian kết nối VM của Muse",
  "Prompt delivery not confirmed by Muse, retrying": "Prompt chưa gửi tới Muse, đang thử lại",
  "Prompt submission not confirmed": "Chưa xác nhận gửi prompt",
  "Chat input not found on page": "Không tìm thấy ô nhập liệu trên trang Muse",
  "Upload control not found on page": "Không tìm thấy nút tải tệp trên trang Muse",
  "Failed to attach reference media": "Không đính kèm được ảnh/tệp tham chiếu",
  "Media generated but failed to download": "Đã tạo xong nhưng không tải được file về",
  "Muse returned only the uploaded reference media, no new output": "Muse chỉ trả lại ảnh mẫu đã tải lên, chưa có kết quả mới",
  "Muse session authentication failed": "Xác thực phiên Muse thất bại",
  "Muse session valid (default network)": "Phiên Muse hợp lệ (mạng mặc định)",
  "Proxy egress and Muse session verified": "Proxy và phiên Muse hợp lệ",
  "Proxy reachable, Muse session failed": "Proxy thông nhưng phiên Muse lỗi, hãy nhập lại Cookie",
  "Proxy egress check failed": "Kiểm tra đầu ra proxy thất bại",
  "Proxy egress check failed, verify proxy and credentials": "Kiểm tra đầu ra proxy thất bại, kiểm tra kết nối hoặc xác thực",
  "Browser proxy connection failed, check node or auth": "Trình duyệt không kết nối được qua proxy, kiểm tra node hoặc xác thực",
  "Proxy auth failed (HTTP 407), check username/password": "Sai tài khoản/mật khẩu proxy (HTTP 407)",
  "Proxy auth failed (HTTP 407) during VM wake": "Sai tài khoản/mật khẩu proxy (HTTP 407), chưa đánh thức được VM",
  "Proxy auth failed (HTTP 407) during VM check": "Sai tài khoản/mật khẩu proxy (HTTP 407), chưa kiểm tra được VM",
  "Proxy auth failed (HTTP 407), One-Tap renewal stopped": "Sai tài khoản/mật khẩu proxy (HTTP 407), dừng gia hạn One-Tap",
  "Proxy auth failed (HTTP 407)": "Sai tài khoản/mật khẩu proxy (HTTP 407)",
  "Session expired (HTTP 401), sign in again or update cookies": "Phiên đã hết hạn (HTTP 401), cần đăng nhập lại hoặc cập nhật Cookie",
  "Session expired (/api/session HTTP 401)": "Phiên đã hết hạn (HTTP 401)",
  "Session expired (/api/hatch/token HTTP 401)": "Phiên đã hết hạn (HTTP 401)",
  "Signed out by Muse, please sign in again": "Phiên đã bị Muse đăng xuất, cần đăng nhập lại",
  "One-Tap credential expired, sign in on muse.ai": "One-Tap đã hết hiệu lực, hãy đăng nhập lại Muse",
  "One-Tap renewal requires 2FA": "Gia hạn One-Tap yêu cầu xác minh 2FA",
  "Account requires reactivation on muse.ai": "Tài khoản cần xác nhận kích hoạt lại trên muse.ai",
  "One-Tap renewal returned no new session": "Gia hạn One-Tap không cấp được phiên mới",
  "Missing One-Tap cookie for 30-day auto renewal": "Thiếu cookie One-Tap, không thể tự gia hạn 30 ngày",
  "Starting temporary browser...": "Đang khởi động trình duyệt tạm...",
  "Waiting for Muse login in browser...": "Chờ đăng nhập Muse trên màn hình...",
  "Saving account cookies...": "Đang lưu Cookie...",
  "Guided login cancelled": "Đã hủy đăng nhập",
  "Browser window closed before login completed": "Cửa sổ trình duyệt đã đóng trước khi hoàn tất đăng nhập",
  "Chrome/Chromium not found": "Không tìm thấy trình duyệt Chrome/Chromium",
  "Guided login session not found": "Không tìm thấy phiên đăng nhập",
  "Guided login link invalid or expired": "Liên kết đăng nhập không hợp lệ hoặc đã hết hạn",
  "Queued": "Đang chờ xử lý",
  "Cancelled": "Đã hủy",
  "Skipped": "Đã bỏ qua",
  "Login did not complete": "Đăng nhập chưa hoàn tất",
  "Running HTTP session test...": "Đang kiểm tra phiên HTTP...",
  "Running browser and quota test...": "Đang kiểm tra trình duyệt và hạn mức...",
  "Imported": "Đã nhập",
  "Updated": "Đã cập nhật",
  "Imported and verified": "Đã nhập và đạt kiểm tra",
  "Updated and verified": "Đã cập nhật và đạt kiểm tra",
  "Imported with warnings": "Đã nhập, một số kiểm tra chưa đạt",
  "Updated with warnings": "Đã cập nhật, một số kiểm tra chưa đạt",
  "No free proxy slots, stopped": "Hết slot proxy trống, đã dừng dòng này",
  "An auto-import job is already running": "Đang có tác vụ tự động nhập chạy",
  "Auto-import job not found": "Không tìm thấy tác vụ tự động nhập",
  "No valid account lines found": "Không có dòng tài khoản hợp lệ",
  "Resumed autofill, checking page...": "Đã tiếp tục tự điền, đang kiểm tra trang...",
  "Switching to password sign-in...": "Đang chuyển sang đăng nhập mật khẩu...",
  "Selecting authenticator 2FA...": "Đang chọn xác thực 2FA...",
  "Authenticator option not found, select it manually in browser": "Không tìm thấy tùy chọn 2FA, hãy chọn thủ công trên màn hình",
  "2FA code required but no 2FA secret provided for this row": "Trang yêu cầu mã 2FA nhưng dòng này chưa có khóa 2FA",
  "Waiting for next 2FA code window...": "Đang chờ chu kỳ mã 2FA tiếp theo...",
  "Entering 2FA code...": "Đang nhập mã 2FA...",
  "2FA submitted, waiting for session cookies...": "Đã gửi 2FA, chờ nhận Cookie phiên...",
  "Entering email and password...": "Đang nhập email và mật khẩu...",
  "Entering password...": "Đang nhập mật khẩu...",
  "Password submitted, waiting for next step...": "Đã gửi mật khẩu, chờ bước tiếp theo...",
  "Entering email...": "Đang nhập email...",
  "Email submitted, waiting for next step...": "Đã gửi email, chờ bước tiếp theo...",
  "Could not recognize login step, complete manually or skip": "Không nhận diện được bước đăng nhập, hãy thao tác tay hoặc bỏ qua",
  "Email is not registered on muse.ai, please skip": "Email này chưa đăng ký trên muse.ai, hãy bỏ qua",
  "2FA secret is empty": "Khóa 2FA đang trống",
  "2FA secret is not valid Base32": "Khóa 2FA không đúng định dạng Base32",
  "2FA secret length is invalid": "Độ dài khóa 2FA không hợp lệ",
  "Expected format: email|pass|2fa (optional 4th column: proxy or cookies)": "Sai định dạng, cần: email|pass|2fa (cột 4 tùy chọn là proxy)",
  "Invalid email or phone format": "Định dạng email hoặc số điện thoại không hợp lệ",
  "Duplicate email in batch": "Email bị trùng trong danh sách",
  "Password cannot be empty": "Mật khẩu không được để trống",
  "Invalid proxy format (use http://, socks5://, or socks5h://)": "Định dạng proxy không hợp lệ (dùng http://, socks5:// hoặc socks5h://)",
  "No cookies parsed, check format": "Không phân tích được cookie, kiểm tra lại định dạng",
  "No cookies parsed": "Không phân tích được cookie",
  "Managed image deployment, rebuild container to update": "Bản triển khai Docker, hãy build lại image để cập nhật",
  "Tasks are still running, wait before updating": "Đang có tác vụ chạy, chờ hoàn tất trước khi cập nhật",
  "Could not verify remote commit, update aborted": "Không xác minh được commit từ xa, đã hủy cập nhật",
  "Failed to fetch remote commits": "Không đọc được commit từ xa",
  "Failed to fetch remote version": "Không đọc được phiên bản từ xa",
  "Keep-alive is already running": "Tác vụ gia hạn đang chạy",
  "New API key active, previous key invalidated": "API Key mới đã kích hoạt, key cũ đã hết hiệu lực",
  "Selected account has no saved proxy": "Tài khoản này chưa lưu proxy",
  "Payload too large, import in smaller batches": "Nội dung quá lớn, hãy chia nhỏ thành nhiều đợt",
  "Media file expired or not found": "Tệp media đã hết hạn hoặc không tồn tại",
  "Task not found": "Không tìm thấy tác vụ",
  "Image task not found": "Không tìm thấy tác vụ ảnh",
  "File not found": "Không tìm thấy tệp",
  "Invalid filename": "Tên tệp không hợp lệ",
  "Video thumbnail unavailable": "Chưa có ảnh xem trước video",
  "Error screenshot not found": "Không tìm thấy ảnh lỗi",
  "No running job to resume": "Không có tác vụ đang chạy để tiếp tục",
  "No active account row to skip": "Không có dòng tài khoản nào để bỏ qua",
  "Failed to fetch invite code": "Không lấy được mã mời",
  "Committed and pushed to GitHub": "Đã commit và đẩy lên GitHub",
}

const SERVER_EN_EXACT_EN: Record<string, string> = {
  "ws handshake timed out": "Muse WebSocket handshake timed out",
  "chat/stream retries exhausted": "Muse stream retries exhausted",
}

const SERVER_EN_PATTERNS_VI: Array<[RegExp, string]> = [
  [/^Missing required cookie:\s*(.+)$/, "Thiếu cookie cốt lõi: $1"],
  [/^Added account:\s*(.+)$/, "Đã thêm: $1"],
  [/^Updated account:\s*(.+)$/, "Đã cập nhật: $1"],
  [/^Proxy request(?:\s+to\s+\S+)?\s+failed\s*\(([^)]+)\).*$/, "Lỗi kết nối qua proxy ($1), kiểm tra node hoặc xác thực"],
  [/^Failed to wake or check VM via proxy\s*\(([^)]+)\).*$/, "Không đánh thức được VM qua proxy ($1)"],
  [/^Network request to\s+(\S+)\s+failed\s*\(([^)]+)\).*$/, "Lỗi mạng khi gọi $1 ($2)"],
  [/^Quota API returned no valid usage\s*\((HTTP \d+)\)$/, "API hạn mức không trả dữ liệu hợp lệ ($1)"],
  [/^Quota cache not updated\s*\(([^)]+)\)$/, "Chưa cập nhật được hạn mức ($1), giữ dữ liệu cũ"],
  [/^Muse returned HTTP\s+(\d+)\s+on\s+(\S+).*$/, "Muse trả về HTTP $1 tại $2, chưa kết luận lỗi Cookie"],
  [/^Workspace not assigned yet\s*\(status=([^)]+)\).*$/, "Muse chưa cấp workspace (status=$1), đã giữ Cookie mới"],
  [/^Invalid non-JSON response on\s+(\S+).*$/, "Muse trả phản hồi không hợp lệ tại $1, chưa xác nhận phiên"],
  [/^Lost connection to Muse VM session.*$/, "Mất kết nối phiên tới máy chủ Muse"],
  [/^Failed to reconnect to Muse VM session.*$/, "Không kết nối lại được tới máy chủ Muse"],
  [/^All video accounts are cooling down,\s*earliest recovery in\s*~?(\d+)m\s*\(([^)]+)\)$/, "Tất cả tài khoản video đang tạm nghỉ, sớm nhất hồi sau $1 phút ($2)"],
  [/^Account\s+(\S+)\s+not found or disabled$/, "Tài khoản $1 không tồn tại hoặc đang tắt"],
  [/^Account not found:\s*(.+)$/, "Không tìm thấy tài khoản: $1"],
  [/^Human verification required\s*\((.+)\),\s*complete in browser$/, "Cần xác minh tay ($1), hãy mở màn hình xử lý"],
  [/^Page error\s*\((.+)\),\s*paused$/, "Lỗi trang ($1), đã tạm dừng"],
  [/^Proxy\s+(.+?)\s+is at capacity\s*\((\d+)\/(\d+)\)$/, "Proxy $1 đạt giới hạn ($2/$3)"],
  [/^All pool proxies are at capacity\s*\(max\s+(\d+)\s+accounts each\)$/, "Tất cả proxy trong pool đã đầy (tối đa $1 tài khoản mỗi proxy)"],
  [/^Proxy already exists in pool:\s*(.+)$/, "Proxy đã tồn tại trong pool: $1"],
  [/^Duplicate WireGuard PrivateKey\s*\(already used by (.+)\)$/, "Trùng PrivateKey WireGuard (đã dùng ở $1)"],
  [/^WireGuard local ports exhausted\s*\(([^)]+)\)$/, "Hết cổng nội bộ WireGuard ($1)"],
  [/^(\d+)\s+accounts are still bound to this proxy.*$/, "Đang có $1 tài khoản gắn proxy này, hãy gỡ liên kết hoặc xác nhận xóa"],
  [/^Account\s+(.+?)\s+is busy,\s*cannot unbind proxy$/, "Tài khoản $1 đang chạy tác vụ, chưa thể gỡ proxy"],
  [/^Login timed out after\s+(\d+)s$/, "Quá thời gian chờ đăng nhập ($1s)"],
  [/^Line\s+(\d+):\s*(.+)$/, "Dòng $1: $2"],
  [/^One-Tap renewal rejected\s*\((HTTP \d+)\)$/, "Gia hạn One-Tap bị từ chối ($1)"],
  [/^One-Tap renewal unavailable\s*\(([^)]+)\)$/, "Gia hạn One-Tap không khả dụng ($1)"],
  [/^One-Tap\s+(\/\S+)\s+returned\s+(HTTP \d+|non-JSON|no csrf_token)$/, "Gia hạn One-Tap lỗi tại $1 ($2)"],
  [/^Expected video output,\s*got image\s*\(([^)]+)\)$/, "Yêu cầu video nhưng Muse trả về ảnh ($1)"],
  [/^Maximum\s+(\d+)\s+reference files allowed.*$/, "Tối đa $1 tệp tham chiếu mỗi lượt"],
  [/^Reference file exceeds\s+(\d+)\s*MiB limit$/, "Mỗi tệp tham chiếu tối đa $1 MiB"],
  [/^Total reference size exceeds\s+(\d+)\s*MiB limit$/, "Tổng dung lượng tệp tham chiếu tối đa $1 MiB"],
  [/^Unsupported reference file type\s*\(([^)]+)\).*$/, "Định dạng tệp tham chiếu không được hỗ trợ ($1)"],
  [/^Failed to download update package\s*\((HTTP \d+)\)$/, "Tải gói cập nhật thất bại ($1)"],
  [/^Installed version\s+(.+)$/, "Đã cài phiên bản $1"],
  [/^Muse returned text only:\s*(.+)$/, "Muse chỉ trả về chữ, không có file: $1"],
  [/^Unsupported country \(([^)]+)\) for Muse,\s*switch proxy before reset$/, "Quốc gia ($1) không được Muse hỗ trợ, hãy đổi proxy trước khi reset"],
  [/^Unsupported country \(([^)]+)\) for Muse$/, "Quốc gia ($1) không được Muse hỗ trợ"],
  [/^Geo mismatch \(([^)]+) not supported by Muse\)$/, "Lệch vị trí IP ($1 không được Muse hỗ trợ)"],
  [/^muse\.ai unreachable \((HTTP \d+)\)$/, "Không truy cập được muse.ai ($1)"],
  [/^Proxy failed IP quality check before reset:\s*(.+)$/, "Proxy không đạt kiểm tra IP trước khi reset: $1"],
  [/^VM reset \(([^)]+)\)$/, "Đã reset VM ($1)"],
  [/^VM reset failed:\s*(.+)$/, "Reset VM thất bại: $1"],
  [/^VM reset failed \((HTTP \d+)\)$/, "Reset VM thất bại ($1)"],
  [/^Muse refused VM reset \(([^)]+)\)$/, "Muse từ chối reset VM ($1)"],
  [/^Age verification check failed \((HTTP \d+)\),\s*reset aborted$/, "Kiểm tra độ tuổi thất bại ($1), đã hủy reset"],
  [/^New VM lease rejected \(HTTP 403\):\s*(.+)$/, "Muse từ chối cấp VM mới (HTTP 403): $1"],
  [/^Old VM deleted but new VM was not assigned \(([^)]+)\)$/, "Đã xóa VM cũ nhưng chưa cấp được VM mới ($1)"],
  [/^Workspace status (\S+) is not eligible for reset$/, "Trạng thái workspace $1 không thể reset"],
  [/^Auto-switched from blocked proxy (.+)$/, "Đã tự chuyển khỏi proxy lỗi $1"],
  [/^Disabled: proxy (.+) failed IP check, no healthy fallback$/, "Đã tắt: proxy $1 lỗi IP, không còn proxy sạch thay thế"],
]

function translateStructuredMessage(trimmed: string, lang: Lang, depth: number): string {
  // 0. Muse quota labels (Free plan, Chinese dates/token counts from Muse UI)
  const quotaHit = translateQuotaField(trimmed, lang)
  if (quotaHit) return quotaHit

  // 1a. Canonical English keep-alive / session status notes
  const kaAutoEn = trimmed.match(
    /^Session valid,\s*(?:(One-Tap 30d renewed),\s*)?auto keep-alive(?:\s*\(VM(?:\s+(standby|disabled)|:\s*([^)]+))\))?$/i
  )
  if (kaAutoEn) {
    const hasOt = Boolean(kaAutoEn[1])
    const vmTag = formatVmTag(kaAutoEn[2] || kaAutoEn[3], lang)
    if (lang === "vi") {
      return `${hasOt ? "Phiên hợp lệ, gia hạn One-Tap 30d" : "Phiên hợp lệ, tự gia hạn"}${vmTag}`
    }
    return `${hasOt ? "Session valid, One-Tap 30d renewed" : "Session valid, auto keep-alive"}${vmTag}`
  }

  const kaManualEn = trimmed.match(
    /^Session valid(?:,\s*(One-Tap 30d renewed))?(?:\s*\(VM(?:\s+(standby|disabled)|:\s*([^)]+))\))?$/i
  )
  if (kaManualEn) {
    const hasOt = Boolean(kaManualEn[1])
    const vmTag = formatVmTag(kaManualEn[2] || kaManualEn[3], lang)
    if (lang === "vi") {
      return `${hasOt ? "Phiên bình thường, gia hạn One-Tap 30d" : "Phiên hợp lệ"}${vmTag}`
    }
    return `${hasOt ? "Session valid, One-Tap 30d renewed" : "Session valid"}${vmTag}`
  }

  // 1b. Legacy Chinese keep-alive / session status notes (existing DB rows)
  const kaAutoZh = trimmed.match(
    /^\u4f1a\u8bdd\u6709\u6548\s*[\u00b7,\uff0c]\s*(?:(\u514d\u5bc6\u7eed\u7b7e30\u5929)\s*[\u00b7,\uff0c]\s*)?\u81ea\u52a8\u4fdd\u6d3b(?:\s*(?:\(VM:\s*([^)]+)\)|\uff08VM\s*[:\uff1a]?\s*([^\uff09]+)\uff09))?$/
  )
  if (kaAutoZh) {
    const hasOt = Boolean(kaAutoZh[1])
    const vmTag = formatVmTag(kaAutoZh[2] || kaAutoZh[3], lang)
    if (lang === "vi") {
      return `${hasOt ? "Phiên hợp lệ, gia hạn One-Tap 30d" : "Phiên hợp lệ, tự gia hạn"}${vmTag}`
    }
    return `${hasOt ? "Session valid, One-Tap 30d renewed" : "Session valid, auto keep-alive"}${vmTag}`
  }

  const kaManualZh = trimmed.match(
    /^\u4f1a\u8bdd\u6b63\u5e38(?:\s*[\u00b7,\uff0c]\s*(\u514d\u5bc6\u7eed\u7b7e30\u5929))?(?:\s*(?:\(VM:\s*([^)]+)\)|\uff08VM\s*[:\uff1a]?\s*([^\uff09]+)\uff09))?$/
  )
  if (kaManualZh) {
    const hasOt = Boolean(kaManualZh[1])
    const vmTag = formatVmTag(kaManualZh[2] || kaManualZh[3], lang)
    if (lang === "vi") {
      return `${hasOt ? "Phiên bình thường, gia hạn One-Tap 30d" : "Phiên bình thường"}${vmTag}`
    }
    return `${hasOt ? "Session valid, One-Tap 30d renewed" : "Session valid"}${vmTag}`
  }

  // 2a. Canonical English cooldown notes (HH:MM or MM-DD HH:MM for 24h+ cooldowns)
  const coolEn = trimmed.match(
    /^(Video|Timeout|Region)\s+cooldown\s+until\s+([0-9:/ -]+)\s*\(24h:\s*(\d+)\)(?:\s*:\s*(.+))?$/i
  )
  if (coolEn) {
    const kind = coolEn[1].toLowerCase()
    const wake = coolEn[2]
    const cnt = coolEn[3]
    const rawReason = coolEn[4] || ""
    const reason = rawReason ? summarizeModelText(rawReason, lang) : ""
    const head = lang === "vi"
      ? (
        kind === "timeout"
          ? `Tạm nghỉ timeout đến ${wake} (24h: ${cnt})`
          : kind === "region"
            ? `Tạm nghỉ vùng/IP đến ${wake} (24h: ${cnt})`
            : `Tạm nghỉ video đến ${wake} (24h: ${cnt})`
      )
      : (
        kind === "timeout"
          ? `Timeout cooldown until ${wake} (24h: ${cnt})`
          : kind === "region"
            ? `Region cooldown until ${wake} (24h: ${cnt})`
            : `Video cooldown until ${wake} (24h: ${cnt})`
      )
    return reason ? `${head}: ${reason}` : head
  }

  // 2b. Legacy Chinese cooldown notes (existing DB rows)
  const coolZh = trimmed.match(
    /^(?:⏳\s*)?\u89c6\u9891(\u989d\u5ea6|\u8d85\u65f6)\u51b7\u5374\u81f3\s*([0-9:]+)\s*\uff0824h\u5df2\u51fa\s*(\d+)\s*\u6761\uff09(?:\s*[:\uff1a]\s*(.+))?$/
  )
  if (coolZh) {
    const isTimeout = coolZh[1] === "\u8d85\u65f6"
    const wake = coolZh[2]
    const cnt = coolZh[3]
    const rawReason = coolZh[4] || ""
    const reason = rawReason ? summarizeModelText(rawReason, lang) : ""
    const head = lang === "vi"
      ? (isTimeout ? `Tạm nghỉ timeout đến ${wake} (24h: ${cnt})` : `Tạm nghỉ video đến ${wake} (24h: ${cnt})`)
      : (isTimeout ? `Timeout cooldown until ${wake} (24h: ${cnt})` : `Video cooldown until ${wake} (24h: ${cnt})`)
    return reason ? `${head}: ${reason}` : head
  }

  // 3. Quota exhausted / Service busy / Model returned text only (legacy Chinese or English)
  const quotaExh = trimmed.match(/^(?:\u8d26\u53f7\u89c6\u9891\/\u5a92\u4f53\u989d\u5ea6\u5df2\u8017\u5c3d|Video quota exhausted)[:\uff1a]\s*(.+)$/i)
  if (quotaExh) {
    return summarizeModelText(quotaExh[1], lang)
  }

  const busy = trimmed.match(/^(?:Muse\s+\u5a92\u4f53\u670d\u52a1\u6682\u65f6\u4e0d\u53ef\u7528\uff08\u4e0a\u6e38\u8fc7\u8f7d\/503\uff09|Muse\s+media\s+service\s+overloaded\s*\(503\))[^:\uff1a]*(?:[:\uff1a]\s*(.+))?$/i)
  if (busy) {
    return lang === "vi"
      ? "Dịch vụ tạo media của Muse đang quá tải (503), thử lại sau"
      : "Muse media service overloaded (503), retry later"
  }

  const textOnly = trimmed.match(/^(?:\u6a21\u578b\u672a\u751f\u6210\u5a92\u4f53\uff0c\u4ec5\u8fd4\u56de\u6587\u672c|Muse returned text only)[:\uff1a]\s*(.+)$/i)
  if (textOnly) {
    const inner = summarizeModelText(textOnly[1], lang)
    if (lang === "vi") {
      if (
        inner.startsWith("Hết hạn mức") ||
        inner.startsWith("IP/khu vực") ||
        inner.startsWith("Nội dung bị Muse") ||
        inner.startsWith("Máy chủ Muse") ||
        inner.startsWith("Muse chỉ phản hồi") ||
        inner.startsWith("Muse chỉ trả về chữ")
      ) {
        return inner
      }
      return `Muse chỉ trả về chữ, không có file: ${inner}`
    }
    if (
      inner.includes("limit reached") ||
      inner.includes("quota reached") ||
      inner.includes("not supported") ||
      inner.includes("content policy") ||
      inner.includes("overloaded") ||
      inner.startsWith("Muse acknowledged") ||
      inner.startsWith("Muse returned text only")
    ) {
      return inner
    }
    return `Muse returned text only: ${inner}`
  }

  // 4. Outer wrappers with nested inner errors (recursive translation, capped depth)
  if (depth < 2) {
    for (const [re, labels, unwrapClean] of WRAPPER_PREFIXES) {
      const m = trimmed.match(re)
      if (m) {
        const inner = translateStructuredMessage(m[1].trim(), lang, depth + 1)
        const label = labels[lang]
        if (unwrapClean && inner && !HAN_RE.test(inner)) {
          return inner
        }
        return `${label}: ${inner}`
      }
    }
  }

  // 5. Known English exact strings, patterns, and proxy_err codes
  if (lang === "vi" && Object.prototype.hasOwnProperty.call(SERVER_EN_EXACT_VI, trimmed)) {
    return SERVER_EN_EXACT_VI[trimmed]
  }
  if (lang === "en" && Object.prototype.hasOwnProperty.call(SERVER_EN_EXACT_EN, trimmed)) {
    return SERVER_EN_EXACT_EN[trimmed]
  }
  const pxErr = trimmed.match(/^proxy_err:\s*(.+)$/i)
  if (pxErr) {
    return lang === "vi"
      ? `Lỗi đường truyền proxy (${pxErr[1].trim()})`
      : `Proxy transport error (${pxErr[1].trim()})`
  }

  if (!HAN_RE.test(trimmed)) {
    if (lang === "vi") {
      for (const [re, rep] of SERVER_EN_PATTERNS_VI) {
        if (re.test(trimmed)) {
          return trimmed.replace(re, rep)
        }
      }
    }
    return trimmed
  }

  // 6. Legacy Chinese exact/pattern fallback for old DB rows
  const exact = lang === "vi" ? SERVER_LEGACY_ZH_EXACT_VI : SERVER_LEGACY_ZH_EXACT_EN
  if (Object.prototype.hasOwnProperty.call(exact, trimmed)) {
    return exact[trimmed]
  }
  const patterns = lang === "vi" ? SERVER_LEGACY_ZH_PATTERNS_VI : SERVER_LEGACY_ZH_PATTERNS_EN
  for (const [re, rep] of patterns) {
    if (re.test(trimmed)) {
      const out = trimmed.replace(re, rep)
      if (!HAN_RE.test(out)) return out
    }
  }
  const summarized = summarizeModelText(trimmed, lang)
  if (summarized && !HAN_RE.test(summarized)) {
    return summarized
  }

  // 7. Hard zero-CJK guard: never let raw Chinese characters leak into VI or EN UI.
  const httpCode = trimmed.match(/HTTP\s*\d{3}/i)?.[0]
  if (lang === "vi") {
    return httpCode ? `Lỗi máy chủ Muse (${httpCode})` : "Lỗi máy chủ Muse"
  }
  return httpCode ? `Muse server error (${httpCode})` : "Muse server error"
}

export function translateServerMessage(raw: string | null | undefined, lang: Lang): string {
  if (!raw) return ""
  const cleaned = stripWidgetMarkup(raw)
  if (!cleaned) return ""
  return sanitizeDisplayText(translateStructuredMessage(cleaned, lang, 0))
}
