//! Media candidate extraction and assistant text classification (quota, busy, pending, refusal).

// Escaped Chinese in this file matches muse.ai replies (quota, pending, busy, refusal).
use std::collections::HashSet;
use std::sync::OnceLock;

use regex::Regex;
use serde_json::Value;

pub const VIDEO_EXTS: &[&str] = &[".mp4", ".webm", ".mov"];
pub const IMAGE_EXTS: &[&str] = &[".webp", ".png", ".jpg", ".jpeg", ".gif"];

#[derive(Clone, Debug)]
pub struct Candidate {
    pub path: String,
    pub mime: String,
    pub w: u32,
    pub h: u32,
}

fn ws_path_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r#"(?:sandbox://|https?://[^\s)"']+/(?:media|fs)/raw/)?workspace/[^\s)"'>]+"#).unwrap()
    })
}

pub fn builtin_prompt_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"(?i)\u{5185}\u{7f6e}\u{901a}\u{9053}|built[-\s]?in\s+(?:video|channel)").unwrap())
}

pub fn quota_exhausted_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(
            r"(?i)(?:(?:\u{6eda}\u{52a8}\s*24\s*\u{5c0f}\u{65f6}|\u{8fd1}\s*7\s*\u{5929}|7\s*\u{5929}\u{5185}?|\u{672c}\u{5468}|\u{6bcf}\u{5468})[^\u{3002}\u{ff01}\u{ff1f}!?\n]{0,40}(?:\u{5df2}\u{8017}\u{5c3d}|\u{8017}\u{5c3d}|\u{5df2}\u{7528}\u{5b8c}|\u{7528}\u{5b8c}|\u{7528}\u{5c3d}|\u{5df2}?\u{8fbe}\u{5230}?\u{4e0a}\u{9650}|\u{4e0a}\u{9650}|\u{5df2}\u{6ee1}|\u{4e0d}\u{8db3}|\u{9650}\u{989d}|\u{8017}\u{5c3d}\u{5468}\u{671f}|\u{540c}\u{4e00}\u{989d}\u{5ea6}\u{5468}\u{671f}|\u{6ca1}\u{6cd5}|\u{65e0}\u{6cd5}|\u{4e0d}\u{80fd}|\u{6ca1}\u{80fd}|\u{6062}\u{590d}\u{540e})|(?:\u{89c6}\u{9891}|\u{5185}\u{7f6e}\u{89c6}\u{9891}|\u{56fe}\u{7247}|\u{5a92}\u{4f53}|\u{751f}\u{6210})?(?:\u{901a}\u{9053}|\u{989d}\u{5ea6}|\u{914d}\u{989d}|\u{9650}\u{989d}|\u{79ef}\u{5206})[^\u{3002}\u{ff01}\u{ff1f}!?\n]{0,24}(?:\u{5df2}\u{8017}\u{5c3d}|\u{5df2}\u{7528}\u{5b8c}|\u{7528}\u{5c3d}|\u{5df2}?\u{8fbe}\u{5230}?\u{4e0a}\u{9650}|\u{5df2}\u{6ee1}|\u{4e0d}\u{8db3}|\u{4ecd}\u{5728}\u{8017}\u{5c3d}\u{5468}\u{671f})|\u{989d}\u{5ea6}\u{6062}\u{590d}\u{540e}(?:\u{518d}|\u{81ea}\u{52a8})?(?:\u{751f}\u{6210}|\u{4ea4}\u{4ed8}|\u{91cd}\u{8bd5}|\u{5904}\u{7406})|(?:\u{4eca}\u{65e5}|\u{4eca}\u{5929}|24\s*\u{5c0f}\u{65f6}|\u{6bcf}\u{65e5}|\u{6bcf}\u{5929}|\u{8fd1}\s*7\s*\u{5929}|7\s*\u{5929}|\u{672c}\u{5468}|\u{6bcf}\u{5468})[^\u{3002}\u{ff01}\u{ff1f}!?\n]{0,18}(?:\u{989d}\u{5ea6}|\u{914d}\u{989d}|\u{6b21}\u{6570}|\u{9650}\u{989d})[^\u{3002}\u{ff01}\u{ff1f}!?\n]{0,14}(?:\u{8017}\u{5c3d}|\u{7528}\u{5b8c}|\u{5df2}?\u{8fbe}\u{5230}?\u{4e0a}\u{9650}|\u{4e0a}\u{9650}|\u{5df2}\u{6ee1}|\u{4e0d}\u{8db3})|\u{8fd4}\u{56de}\u{4e86}?\u{9650}\u{989d}|\u{4ecd}\u{5728}\u{8017}\u{5c3d}\u{5468}\u{671f}|\u{4ecd}\u{5728}\u{540c}\u{4e00}\u{989d}\u{5ea6}\u{5468}\u{671f}|\u{6ca1}\u{6709}\u{91cd}\u{590d}\u{63a2}\u{989d}\u{5ea6}|\u{4e0d}\u{518d}\u{91cd}\u{590d}\u{63a2}\u{989d}\u{5ea6}|(?:rolling\s*24[\s-]*h(?:our)?|daily|24[\s-]*h(?:our)?|7[\s-]*days?|last\s*7\s*days?|weekly)\s*(?:video\s*)?(?:quota|limit|allowance|credits?)\s*(?:is\s*|has\s*been\s*)?(?:exhausted|reached|used\s*up|exceeded|depleted)|(?:video\s*)?(?:quota|limit|allowance)\s*(?:for\s*the\s*)?(?:last\s*7\s*days?|past\s*7\s*days?|past\s*24\s*hours?)\s*(?:is\s*|has\s*been\s*)?(?:exhausted|reached|used\s*up|exceeded|depleted)|quota\s*(?:is\s*|has\s*been\s*)?(?:exhausted|exceeded|reached|depleted|used\s*up)|out\s*of\s*(?:credits?|quota)|\blimit\s*(?:has\s*been\s*)?reached\b)"
        ).unwrap()
    })
}

fn pending_neg_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(
            r"(?i)(?:\u{672a}|\u{6ca1}(?:\u{6709})?|\u{65e0}\u{6cd5}|\u{4e0d}\u{80fd}|\u{672a}\u{80fd})[^\u{3002}\u{ff01}\u{ff1f}!?\n]{0,16}(?:\u{751f}\u{6210}|\u{5236}\u{4f5c}|\u{63d0}\u{4f9b}|\u{5b8c}\u{6210})|(?:\u{751f}\u{6210}|\u{5236}\u{4f5c}|\u{6e32}\u{67d3}|\u{5904}\u{7406})[^\u{3002}\u{ff01}\u{ff1f}!?\n]{0,12}(?:\u{5931}\u{8d25}|\u{672a}\u{6210}\u{529f})|\u{751f}\u{6210}(?:\u{4e86})?(?:\u{63d0}\u{793a}\u{8bcd}|\u{6587}\u{6848}|\u{811a}\u{672c}|\u{5927}\u{7eb2}|\u{6e05}\u{5355}|\u{5217}\u{8868})|[\u{ff1f}?]\s*$|\b(?:not|never|hasn['’]t|wasn['’]t|isn['’]t)\s+(?:(?:be|been|successfully)\s+){0,3}(?:generated|created|completed|ready)|\b(?:no|without)\s+(?:video|clip|image|picture|animation)\b[^.\n]{0,60}\b(?:generated|created|ready)|\b(?:failed|cannot|can['’]t|could not|couldn['’]t|unable to)\b[^.\n]{0,60}\b(?:generat(?:e|ed|ing)|creat(?:e|ed|ing)|render|provide|video|image)\b|\b(?:video|image|render|upload)\b[^.\n]{0,32}\bfailed\b"
        ).unwrap()
    })
}

fn pending_pos_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(
            r"(?i)\.(?:webp|png|jpe?g|mp4|webm)|imagine_media|deliverable|generated\s+.*image|verified\s+generated|artifact|(?:\u{5f00}\u{59cb}|\u{6b63}\u{5728}|\u{5df2}\u{5728}|\u{6b63}\u{5728}\u{4e3a}\u{4f60}|\u{5df2}\u{63d0}\u{4ea4}|\u{5df2}\u{7ecf}\u{5f00}\u{59cb}|\u{76f4}\u{63a5})(?:\u{4e3a}\u{4f60})?(?:\u{751f}\u{6210}|\u{5236}\u{4f5c}|\u{6e32}\u{67d3}|\u{5904}\u{7406})|(?:\u{5df2}(?:\u{6309}|\u{4ee5}|\u{7528}|\u{6536}\u{5230})|\u{6b63}\u{5728}(?:\u{6309}|\u{4ee5}|\u{7528}|\u{4e3a})|\u{6211}(?:\u{6765}|\u{76f4}\u{63a5})?(?:\u{6309}|\u{4ee5}|\u{7528})|\u{6309}\u{8fd9}\u{5f20})[^\u{3002}\u{ff01}\u{ff1f}!?\n]{0,48}(?:\u{751f}\u{6210}|\u{5236}\u{4f5c}|\u{6e32}\u{67d3})|(?:\u{751f}\u{6210}|\u{6e32}\u{67d3}|\u{5236}\u{4f5c})\u{5b8c}\u{6210}\u{540e}(?:\u{6211}\u{4f1a}|\u{5c06}|\u{76f4}\u{63a5})?(?:\u{53d1}|\u{53d1}\u{9001}|\u{4f20}|\u{63d0}\u{4f9b}|\u{4ea4}\u{4ed8})|(?:start(?:ed|ing)?|working\s+on|generating|rendering)\s+(?:your\s+|the\s+)?(?:video|clip|image|animation)|(?:i['’]?ll|will)\s+(?:send|post|share|deliver)\s+(?:the\s+)?(?:finished\s+|final\s+)?(?:video|clip|image)|^(?:\u{5df2}(?:\u{7ecf})?(?:\u{6210}\u{529f})?\u{751f}\u{6210}|\u{751f}\u{6210}\u{597d}\u{4e86}|\u{751f}\u{6210}\u{5b8c}\u{6bd5}|\u{5df2}\u{5b8c}\u{6210}|\u{505a}\u{597d}\u{4e86})(?:[\u{ff0c}\u{3002}\u{ff01}\s]|$)|(?:\u{89c6}\u{9891}|\u{5f71}\u{7247}|\u{77ed}\u{7247}|\u{56fe}\u{7247}|\u{56fe}\u{50cf})[^\u{3002}\u{ff01}\u{ff1f}!?\n]{0,40}(?:\u{5df2}(?:\u{7ecf})?(?:\u{6210}\u{529f})?\u{751f}\u{6210}|\u{751f}\u{6210}(?:\u{6210}\u{529f}|\u{597d}\u{4e86}|\u{5b8c}\u{6bd5}|\u{5b8c}\u{6210})|\u{5df2}(?:\u{7ecf})?\u{5b8c}\u{6210}|\u{505a}\u{597d}\u{4e86})|(?:\u{5df2}(?:\u{7ecf})?(?:\u{6210}\u{529f})?\u{751f}\u{6210}|\u{751f}\u{6210}\u{597d}\u{4e86}|\u{751f}\u{6210}\u{5b8c}\u{6bd5}|\u{5df2}\u{5b8c}\u{6210}|\u{505a}\u{597d}\u{4e86})[^\u{3002}\u{ff01}\u{ff1f}!?\n]{0,32}(?:\u{89c6}\u{9891}|\u{5f71}\u{7247}|\u{77ed}\u{7247}|\u{56fe}\u{7247}|\u{56fe}\u{50cf})|\b(?:video|clip|image|picture|animation)\b[^.\n]{0,60}\b(?:generated|created|rendered|completed|ready)\b|\b(?:generated|created|rendered|completed)\b[^.\n]{0,32}\b(?:video|clip|image|picture|animation)\b"
        ).unwrap()
    })
}

fn service_busy_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(
            r"(?i)(?:\b50[234]\b|\u{8fc7}\u{8f7d}|\u{8d85}\u{8f7d}|\u{7e41}\u{5fd9}|\u{62e5}\u{6324}|(?:\u{670d}\u{52a1}|\u{63a5}\u{53e3}|\u{540e}\u{7aef}|\u{90a3}\u{8fb9})[^\u{3002}\u{ff01}\u{ff1f}!?\n]{0,12}(?:\u{6682}\u{65f6})?(?:\u{4e0d}\u{53ef}\u{7528}|\u{65e0}\u{6cd5}\u{4f7f}\u{7528}|\u{51fa}\u{9519}|\u{8fd4}\u{56de}(?:\u{4e86})?(?:\u{9519}\u{8bef}|\u{4e0d}\u{53ef}\u{7528}))|\u{6682}\u{65f6}\u{4e0d}\u{53ef}\u{7528}|\u{6682}\u{4e0d}\u{53ef}\u{7528}|\boverload(?:ed)?\b|\btemporarily unavailable\b|\bservice unavailable\b|\b(?:service|server|backend)\b[^.\n]{0,40}\b(?:unavailable|down|busy|error)\b)"
        ).unwrap()
    })
}

fn service_busy_excl_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"(?i)\u{56fd}\u{5bb6}|\u{5730}\u{533a}|country|region|\u{8fdd}\u{89c4}|\u{653f}\u{7b56}|policy|\u{5b89}\u{5168}|safety|\u{4e0d}\u{5141}\u{8bb8}|not allowed|\u{989d}\u{5ea6}|\u{79ef}\u{5206}|credits?\b|quota|\u{4e0a}\u{9650}|limit reached").unwrap()
    })
}

fn refusal_video_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(
            r"(?i)^(?:(?:\u{6ca1}\u{751f}\u{6210}\u{6210}|\u{89c6}\u{9891}\u{6ca1}\u{751f}\u{6210}\u{6210}\u{529f}|\u{89c6}\u{9891}\u{672a}\u{751f}\u{6210}\u{6210}\u{529f}|\u{89c6}\u{9891}\u{751f}\u{6210}\u{5931}\u{8d25})[^\n]{0,240}(?:\u{56fd}\u{5bb6}|\u{5730}\u{533a}|country|region)[^\n]{0,160}(?:\u{4e0d}\u{652f}\u{6301}|\u{4e0d}\u{53ef}\u{7528}|\u{65e0}\u{6cd5}|not available|unavailable|not supported)|(?:could not|couldn't|cannot|can't|unable to)[^\n]{0,120}video[^\n]{0,160}(?:country|region|not available|unavailable|not supported))"
        ).unwrap()
    })
}

fn refusal_image_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"(?i)^(?:\u{56fe}\u{7247}\u{6ca1}\u{751f}\u{6210}\u{6210}\u{529f}|\u{56fe}\u{7247}\u{672a}\u{751f}\u{6210}\u{6210}\u{529f}|\u{56fe}\u{7247}\u{751f}\u{6210}\u{5931}\u{8d25}|\u{65e0}\u{6cd5}\u{751f}\u{6210}\u{56fe}\u{7247}|(?:could not|couldn't|cannot|can't|unable to)[^\n]{0,120}image)").unwrap()
    })
}

fn hatch_widget_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"\[\[hatch_widget:[^\]]*\]\]|\[\[hatch_widge.*$").unwrap())
}

pub fn clean_text(s: &str, max_chars: usize) -> String {
    let stripped = hatch_widget_re().replace_all(s, " ");
    let joined: String = stripped.split_whitespace().collect::<Vec<_>>().join(" ");
    joined.chars().take(max_chars).collect()
}

pub fn is_quota_exhausted(text: &str) -> bool {
    let clean = clean_text(text, 2000);
    !clean.is_empty() && quota_exhausted_re().is_match(&clean)
}

pub fn is_media_status_pending(text: &str) -> bool {
    if is_quota_exhausted(text) || pending_neg_re().is_match(text) {
        return false;
    }
    pending_pos_re().is_match(text)
}

pub fn is_service_busy(text: &str) -> bool {
    let clean = clean_text(text, 2000);
    if clean.is_empty() || service_busy_excl_re().is_match(&clean) {
        return false;
    }
    service_busy_re().is_match(&clean)
}

pub fn media_refusal_text(text: &str, expect: &str) -> Option<String> {
    let re = if expect == "video" { refusal_video_re() } else { refusal_image_re() };
    for line in text.lines().rev() {
        let clean = clean_text(line, 240);
        if !clean.is_empty() && re.is_match(&clean) {
            return Some(clean);
        }
    }
    None
}

fn has_cjk(s: &str) -> bool {
    s.chars().any(|c| ('\u{3400}'..='\u{9fff}').contains(&c))
}

fn quota_7d_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"(?i)\u{8fd1}\s*7\s*\u{5929}|7\s*\u{5929}|last\s*7\s*days?|7[\s-]*days?|weekly").unwrap())
}

fn quota_24h_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"(?i)\u{6eda}\u{52a8}\s*24\s*\u{5c0f}\u{65f6}|24\s*\u{5c0f}\u{65f6}|24h|rolling\s*24|daily").unwrap())
}

fn region_word_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"(?i)\u{56fd}\u{5bb6}|\u{5730}\u{533a}|country|region").unwrap())
}

fn unsupported_word_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"(?i)\u{4e0d}\u{652f}\u{6301}|\u{4e0d}\u{53ef}\u{7528}|\u{65e0}\u{6cd5}|not available|unavailable|not supported").unwrap())
}

fn policy_word_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"(?i)\u{8fdd}\u{89c4}|\u{653f}\u{7b56}|policy|safety|\u{5b89}\u{5168}|\u{4e0d}\u{5141}\u{8bb8}|not allowed").unwrap())
}

fn ack_text_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"(?i)(?:\u{6b63}\u{5728}|\u{5df2}\u{6536}\u{5230}|\u{6536}\u{5230}|\u{5df2}\u{5f00}\u{59cb}|\u{5df2}\u{6309}|\u{6211}\u{6765}\u{6309}|\u{5168}\u{65b0}\u{6587}\u{751f}\u{89c6}\u{9891}|\u{76f4}\u{63a5}\u{751f}\u{6210}\u{4e2d})[^\u{3002}]{0,60}(?:\u{751f}\u{6210}|\u{5236}\u{4f5c}|\u{6e32}\u{67d3}|\u{89c6}\u{9891}|brief|\u{9996}\u{5e27})")
            .unwrap()
    })
}

pub fn is_streaming_quota_ready(text: &str) -> bool {
    let clean = clean_text(text, 2000);
    if clean.is_empty() || !quota_exhausted_re().is_match(&clean) {
        return false;
    }
    if quota_7d_re().is_match(&clean) || quota_24h_re().is_match(&clean) {
        return true;
    }
    clean.chars().count() >= 60
        || clean.contains('\u{3002}')
        || clean.contains('\u{ff01}')
        || clean.contains('\n')
        || clean.contains(". ")
}

pub fn summarize_model_error(text: &str, kind: &str) -> String {
    let clean = clean_text(text, 300);
    if kind == "busy" {
        return "Muse media service overloaded (503)".to_string();
    }
    if kind == "quota" || is_quota_exhausted(&clean) {
        if quota_7d_re().is_match(&clean) {
            return "7-day video limit reached".to_string();
        }
        if quota_24h_re().is_match(&clean) {
            return "24h video limit reached".to_string();
        }
        return "Video quota reached".to_string();
    }
    if is_service_busy(&clean) {
        return "Muse media service overloaded (503)".to_string();
    }
    if region_word_re().is_match(&clean) && unsupported_word_re().is_match(&clean) {
        return "Region or IP not supported by Muse".to_string();
    }
    if policy_word_re().is_match(&clean) {
        return "Prompt rejected by Muse content policy".to_string();
    }
    if ack_text_re().is_match(&clean) {
        return "Muse acknowledged without returning media".to_string();
    }
    if !clean.is_empty() && !has_cjk(&clean) {
        let short: String = clean.chars().take(140).collect();
        return format!("Muse returned text only: {short}");
    }
    "Muse returned text only without media".to_string()
}

pub fn normalize_workspace_path(raw: &str) -> String {
    let mut s = raw.trim();
    if s.is_empty() {
        return String::new();
    }
    if let Some(rest) = s.strip_prefix("sandbox://") {
        s = rest;
    } else if let Some((_, rest)) = s.split_once("/media/raw/") {
        s = rest;
    } else if let Some((_, rest)) = s.split_once("/fs/raw/") {
        s = rest;
    }
    if let Some((before, _)) = s.split_once('?') {
        s = before;
    }
    let s = s.trim_start_matches('/');
    if s.starts_with("workspace/") {
        s.to_string()
    } else {
        String::new()
    }
}

pub fn pick_ext(mime: &str, path: &str, expect: &str) -> &'static str {
    let m = mime.to_ascii_lowercase();
    for (k, ext) in [
        ("mp4", ".mp4"),
        ("webm", ".webm"),
        ("png", ".png"),
        ("jpeg", ".jpg"),
        ("jpg", ".jpg"),
        ("webp", ".webp"),
        ("gif", ".gif"),
    ] {
        if m.contains(k) {
            return ext;
        }
    }
    let lp = path.to_ascii_lowercase();
    for ext in [".mp4", ".webm", ".png", ".jpg", ".webp"] {
        if lp.contains(ext) {
            return ext;
        }
    }
    if expect == "video" { ".mp4" } else { ".png" }
}

fn is_commentary_payload(pl: &Value) -> bool {
    if let Some(meta) = pl.get("metadata").and_then(|m| m.as_object()) {
        if meta.get("message_kind").and_then(|v| v.as_str()) == Some("commentary")
            || meta.get("recipient").and_then(|v| v.as_str()) == Some("commentary")
        {
            return true;
        }
    }
    false
}

pub fn extract_done_text(pl: &Value) -> String {
    if let Some(msgs) = pl.get("transcript").and_then(|t| t.get("messages")).and_then(|m| m.as_array()) {
        let mut parts = Vec::new();
        for m in msgs {
            if is_commentary_payload(m) {
                continue;
            }
            if let Some(arr) = m.get("content").and_then(|c| c.as_array()) {
                for c in arr {
                    if c.get("type").and_then(|t| t.as_str()) == Some("text") {
                        if let Some(t) = c.get("text").and_then(|t| t.as_str()) {
                            parts.push(t);
                        }
                    }
                }
            }
        }
        if !parts.is_empty() {
            return parts.concat().trim().to_string();
        }
    }
    pl.get("display_text")
        .or_else(|| pl.get("content"))
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .trim()
        .to_string()
}

pub fn extract_candidates(events: &[Value], expect: &str) -> Vec<Candidate> {
    let wanted = if expect == "video" { VIDEO_EXTS } else { IMAGE_EXTS };
    let mut out = Vec::new();
    let mut seen = HashSet::new();

    fn add_cand(
        raw: &str,
        mime: &str,
        w: u32,
        h: u32,
        expect: &str,
        wanted: &[&str],
        seen: &mut HashSet<String>,
        out: &mut Vec<Candidate>,
    ) {
        let norm = normalize_workspace_path(raw);
        if norm.is_empty() || seen.contains(&norm) {
            return;
        }
        let low = norm.to_ascii_lowercase();
        if low.starts_with("workspace/user/media_library/") || low.starts_with("workspace/user/files/") {
            return;
        }
        let ext_ok = wanted.iter().any(|e| low.ends_with(e));
        let mime_ok = if expect == "video" {
            mime.to_ascii_lowercase().starts_with("video/")
        } else {
            mime.to_ascii_lowercase().starts_with("image/")
        };
        if expect == "video" {
            if (!ext_ok && !mime_ok) || IMAGE_EXTS.iter().any(|e| low.ends_with(e)) {
                return;
            }
        } else if (!ext_ok && !mime_ok) || VIDEO_EXTS.iter().any(|e| low.ends_with(e)) {
            return;
        }
        seen.insert(norm.clone());
        out.push(Candidate {
            path: norm,
            mime: mime.to_string(),
            w,
            h,
        });
    }

    fn walk(
        obj: &Value,
        fb_mime: &str,
        expect: &str,
        wanted: &[&str],
        seen: &mut HashSet<String>,
        out: &mut Vec<Candidate>,
    ) {
        match obj {
            Value::Object(map) => {
                let mime = map
                    .get("mime")
                    .or_else(|| map.get("mime_type"))
                    .or_else(|| map.get("content_type"))
                    .and_then(|v| v.as_str())
                    .unwrap_or(fb_mime);
                let w = map.get("width").or_else(|| map.get("w")).and_then(|v| v.as_u64()).unwrap_or(0) as u32;
                let h = map.get("height").or_else(|| map.get("h")).and_then(|v| v.as_u64()).unwrap_or(0) as u32;
                let mut has_primary = false;
                for k in ["path", "workspace_path", "file_path", "video_path", "src", "url"] {
                    if let Some(s) = map.get(k).and_then(|v| v.as_str()) {
                        let before = out.len();
                        add_cand(s, mime, w, h, expect, wanted, seen, out);
                        if out.len() > before {
                            has_primary = true;
                        }
                    }
                }
                if let Some(Value::Object(vars)) = map.get("variants") {
                    for (vk, vv) in vars {
                        let vkl = vk.to_ascii_lowercase();
                        if has_primary && matches!(vkl.as_str(), "thumbnail" | "preview" | "poster") {
                            continue;
                        }
                        if let Some(s) = vv.as_str() {
                            add_cand(s, mime, w, h, expect, wanted, seen, out);
                        }
                    }
                }
                for (k, v) in map {
                    if matches!(k.as_str(), "poster" | "poster_url" | "thumbnail" | "thumbnail_url" | "preview" | "variants") {
                        continue;
                    }
                    if expect == "image" && matches!(k.as_str(), "video" | "videos") {
                        continue;
                    }
                    if expect == "video" && matches!(k.as_str(), "image" | "images") {
                        continue;
                    }
                    match v {
                        Value::Object(_) | Value::Array(_) => walk(v, mime, expect, wanted, seen, out),
                        Value::String(s) if s.contains("workspace/") => {
                            for m in ws_path_re().find_iter(s) {
                                add_cand(m.as_str(), mime, w, h, expect, wanted, seen, out);
                            }
                        }
                        _ => {}
                    }
                }
            }
            Value::Array(arr) => {
                for it in arr {
                    walk(it, fb_mime, expect, wanted, seen, out);
                }
            }
            Value::String(s) if s.contains("workspace/") => {
                for m in ws_path_re().find_iter(s) {
                    add_cand(m.as_str(), fb_mime, 0, 0, expect, wanted, seen, out);
                }
            }
            _ => {}
        }
    }

    for ev in events {
        let ename = ev.get("event_name").and_then(|v| v.as_str()).unwrap_or("");
        if ename != "delta.presentation" && ename != "message.assistant" {
            continue;
        }
        let pl = ev.get("payload").unwrap_or(&Value::Null);
        if ename == "delta.presentation" {
            if let Some(data) = pl.get("data") {
                walk(data, "", expect, wanted, &mut seen, &mut out);
            }
            for k in ["video_path", "image_path", "path", "fallback_text"] {
                if let Some(s) = pl.get(k).and_then(|v| v.as_str()) {
                    if s.contains("workspace/") {
                        walk(&Value::String(s.to_string()), "", expect, wanted, &mut seen, &mut out);
                    }
                }
            }
        } else {
            let txt = ev
                .get("display_text")
                .or_else(|| pl.get("display_text"))
                .or_else(|| pl.get("content"))
                .and_then(|v| v.as_str())
                .unwrap_or("");
            if txt.contains("workspace/") {
                walk(&Value::String(txt.to_string()), "", expect, wanted, &mut seen, &mut out);
            }
            if let Some(arr) = ev.get("resources").or_else(|| pl.get("resources")).and_then(|v| v.as_array()) {
                for r in arr {
                    walk(r, "", expect, wanted, &mut seen, &mut out);
                }
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn test_quota_pending_and_candidates() {
        assert!(is_quota_exhausted("\u{8fd9}\u{6761}\u{4ecd}\u{672a}\u{751f}\u{6210}\u{6210}\u{529f}\u{ff1a}\u{8fd1} 7 \u{5929}\u{7684}\u{89c6}\u{9891}\u{989d}\u{5ea6}\u{5df2}\u{8fbe}\u{4e0a}\u{9650}"));
        assert!(is_quota_exhausted("Your video limit for the last 7 days has been reached."));
        assert!(is_media_status_pending("\u{5df2}\u{6309}\u{4f60}\u{521a}\u{4e0a}\u{4f20}\u{7684}\u{8fd9}\u{5f20}\u{56fe}\u{4f5c}\u{4e3a}\u{7b2c}\u{4e00}\u{5e27}\u{ff0c}\u{5f00}\u{59cb}\u{751f}\u{6210}\u{4e86}\u{ff0c}\u{751f}\u{6210}\u{5b8c}\u{6210}\u{540e}\u{6211}\u{4f1a}\u{76f4}\u{63a5}\u{628a}\u{6210}\u{54c1}\u{89c6}\u{9891}\u{53d1}\u{5230}\u{8fd9}\u{91cc}\u{3002}"));
        assert!(is_media_status_pending("\u{5168}\u{65b0}\u{6587}\u{751f}\u{89c6}\u{9891}\u{6536}\u{5230}\u{ff0c}\u{6211}\u{76f4}\u{63a5}\u{6309} 16:9\u{3001}\u{4e25}\u{683c} 5 \u{79d2}\u{751f}\u{6210}\u{591c}\u{665a}\u{65e5}\u{5f0f}\u{62c9}\u{9762}\u{5e97}\u{7684}\u{6210}\u{54c1}\u{89c6}\u{9891}\u{ff0c}\u{4e0d}\u{53c2}\u{8003}\u{4efb}\u{4f55}\u{5386}\u{53f2}\u{56fe}\u{7247}\u{3002}"));
        assert!(is_media_status_pending("\u{5df2}\u{6309}\u{7eaf}\u{6587}\u{672c} brief \u{751f}\u{6210}\u{ff0c}\u{4e0d}\u{53c2}\u{8003}\u{4efb}\u{4f55}\u{5386}\u{53f2}\u{56fe}\u{7247}\u{3002}"));
        assert!(is_media_status_pending("\u{6b63}\u{5728}\u{6309}\u{672c}\u{6b21}\u{4e0a}\u{4f20}\u{56fe}\u{7247}\u{4e3a}\u{4e25}\u{683c}\u{8d77}\u{59cb}\u{5e27}\u{751f}\u{6210}\u{ff1a}16:9 \u{6a2a}\u{5c4f}\u{3001}\u{4e25}\u{683c} 5 \u{79d2}"));
        assert!(is_media_status_pending("\u{5df2}\u{6536}\u{5230}\u{ff0c}\u{6b63}\u{5728}\u{4ee5}\u{672c}\u{6b21}\u{4e0a}\u{4f20}\u{56fe}\u{7247}\u{4e3a}\u{7b2c}\u{4e00}\u{5e27}\u{751f}\u{6210} 5 \u{79d2} 16:9 \u{56fe}\u{751f}\u{89c6}\u{9891}\u{3002}"));
        assert_eq!(clean_text("hello [[hatch_widget:abc]] world [[hatch_widge", 100), "hello world");
        assert!(!is_media_status_pending("\u{5df2}\u{6309}\u{4f60}\u{4e0a}\u{4f20}\u{7684}\u{90a3}\u{5f20}\u{56fe}\u{4f5c}\u{4e3a}\u{7b2c}\u{4e00}\u{5e27}\u{751f}\u{6210}\u{63d0}\u{793a}\u{8bcd}\u{3002}"));
        assert!(!is_media_status_pending("\u{662f}\u{5426}\u{5df2}\u{6309}\u{4f60}\u{4e0a}\u{4f20}\u{7684}\u{90a3}\u{5f20}\u{56fe}\u{4f5c}\u{4e3a}\u{7b2c}\u{4e00}\u{5e27}\u{751f}\u{6210}\u{ff1f}"));
        assert!(!is_media_status_pending("\u{8fd1} 7 \u{5929}\u{7684}\u{89c6}\u{9891}\u{989d}\u{5ea6}\u{5df2}\u{8fbe}\u{4e0a}\u{9650}"));
        assert_eq!(summarize_model_error("\u{8fd9}\u{6761}\u{4ecd}\u{672a}\u{751f}\u{6210}\u{6210}\u{529f}\u{ff1a}\u{8fd1} 7 \u{5929}\u{7684}\u{89c6}\u{9891}\u{989d}\u{5ea6}\u{5df2}\u{8fbe}\u{4e0a}\u{9650}", "quota"), "7-day video limit reached");
        assert_eq!(summarize_model_error("\u{6eda}\u{52a8} 24 \u{5c0f}\u{65f6}\u{89c6}\u{9891}\u{989d}\u{5ea6}\u{5df2}\u{8017}\u{5c3d}", "quota"), "24h video limit reached");
        assert_eq!(summarize_model_error("\u{89c6}\u{9891}\u{670d}\u{52a1}\u{8fc7}\u{8f7d}\u{ff08}503\u{ff09}", "busy"), "Muse media service overloaded (503)");
        assert_eq!(summarize_model_error("\u{89c6}\u{9891}\u{6ca1}\u{751f}\u{6210}\u{6210}\u{529f}\u{ff1a}\u{4f60}\u{6240}\u{5728}\u{7684}\u{56fd}\u{5bb6}/\u{5730}\u{533a}\u{4e0d}\u{652f}\u{6301}\u{89c6}\u{9891}\u{751f}\u{6210}", "refusal"), "Region or IP not supported by Muse");
        assert_eq!(summarize_model_error("\u{6b63}\u{5728}\u{6309}\u{7eaf}\u{6587}\u{672c} brief \u{751f}\u{6210} 5 \u{79d2}\u{89c6}\u{9891}", "text_only"), "Muse acknowledged without returning media");
        assert_eq!(summarize_model_error("\u{4e00}\u{6bb5}\u{672a}\u{77e5}\u{7684}\u{4e2d}\u{6587}\u{56de}\u{590d}\u{5185}\u{5bb9}", "text_only"), "Muse returned text only without media");
        assert!(!is_streaming_quota_ready("\u{672a}\u{751f}\u{6210} MP4\u{ff0c}\u{89c6}\u{9891}\u{989d}\u{5ea6}\u{5df2}\u{8fbe}\u{4e0a}\u{9650}"));
        assert!(is_streaming_quota_ready("\u{672a}\u{751f}\u{6210} MP4\u{ff0c}\u{89c6}\u{9891}\u{989d}\u{5ea6}\u{5df2}\u{8fbe}\u{4e0a}\u{9650}\u{ff08}last 7 days limit\u{ff09}"));
        assert!(is_streaming_quota_ready("\u{5f53}\u{524d}\u{89c6}\u{9891}\u{989d}\u{5ea6}\u{5df2}\u{7528}\u{5b8c}\u{ff0c}\u{8bf7}\u{7a0d}\u{540e}\u{518d}\u{8bd5}\u{3002}"));

        let evs = vec![json!({
            "event_name": "delta.presentation",
            "payload": {
                "data": {
                    "images": [{"path": "sandbox://workspace/imagine_media/a.webp", "mime": "image/webp", "width": 2048, "height": 1152}],
                    "videos": [{"path": "sandbox://workspace/imagine_media/v.mp4", "poster": "sandbox://workspace/imagine_media/p.jpg", "mime": "video/mp4"}]
                }
            }
        })];
        let imgs = extract_candidates(&evs, "image");
        assert_eq!(imgs.len(), 1);
        assert_eq!(imgs[0].path, "workspace/imagine_media/a.webp");
        let vids = extract_candidates(&evs, "video");
        assert_eq!(vids.len(), 1);
        assert_eq!(vids[0].path, "workspace/imagine_media/v.mp4");
    }
}

