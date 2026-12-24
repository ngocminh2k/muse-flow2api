import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const CJK_RE = /[\u3400-\u9fff]/;
const FORBIDDEN_PUNCT_RE = /[\u00b7\u2014\u2013]/;

// 1. Verify rebuilt shadcn admin.html exists, defaults to vi, removes zh language completely, and has zero CJK leaks
{
  const html = fs.readFileSync(path.join(ROOT, 'admin.html'), 'utf8');
  assert.match(html, /<html lang="vi"/, 'admin.html must default to lang="vi"');
  assert.match(html, /HadesDev99\/muse2api/, 'admin.html must reference repo');

  // Ensure Chinese language option and dictionary are completely removed from frontend source
  const noZhFiles = [
    'web/src/lib/types.ts',
    'web/src/lib/api.ts',
    'web/src/App.tsx',
    'web/src/components/AdminAuthScreen.tsx',
    'web/src/components/dialogs/UpdateDialog.tsx',
    'guided_login.html',
  ];
  for (const rel of noZhFiles) {
    const src = fs.readFileSync(path.join(ROOT, rel), 'utf8');
    assert.ok(!/["']zh["']/.test(src), `Removed language "zh" still referenced in ${rel}`);
    assert.ok(!CJK_RE.test(src), `CJK character leaked into ${rel}`);
  }

  // Ensure version.json has zero CJK across all highlight lists
  const versionSrc = fs.readFileSync(path.join(ROOT, 'version.json'), 'utf8');
  assert.ok(!CJK_RE.test(versionSrc), 'CJK character found in version.json');

  const i18nMod = await import(path.join(ROOT, 'web', 'src', 'lib', 'i18n.ts'));
  assert.equal(i18nMod.loadInitialLang(), 'vi', 'default language must be vi');

  // Verify i18n.ts has no ZH dictionary, no "zh" option, zero CJK in VI/EN, and zero middots/dashes
  const i18nSrc = fs.readFileSync(path.join(ROOT, 'web', 'src', 'lib', 'i18n.ts'), 'utf8');
  assert.ok(!/const ZH\b/.test(i18nSrc), 'ZH dictionary must be removed from i18n.ts');
  assert.ok(!/["']zh["']/.test(i18nSrc), 'Language "zh" must not appear in i18n.ts');
  const viBlockStart = i18nSrc.indexOf('const VI = {');
  const enBlockEnd = i18nSrc.indexOf('const DICTS:', viBlockStart);
  assert.ok(viBlockStart !== -1 && enBlockEnd !== -1, 'VI/EN dictionary blocks missing');
  const dictBlocks = i18nSrc.slice(viBlockStart, enBlockEnd);
  assert.ok(!CJK_RE.test(dictBlocks), 'CJK leaked into VI or EN dictionary');
  assert.ok(!FORBIDDEN_PUNCT_RE.test(i18nSrc), 'middots or em/en dashes found in i18n.ts');

  // Verify server message translation produces clean VI/EN without CJK, raw VM: UNKNOWN, or widget tags
  const samples = [
    // New canonical English backend messages
    'Session valid, auto keep-alive',
    'Session valid, auto keep-alive (VM standby)',
    'Session valid, One-Tap 30d renewed, auto keep-alive (VM standby)',
    'Session valid (VM disabled)',
    'Missing required cookie: hatch_sess',
    'Proxy changed, retest required',
    'Proxy saved, browser check pending',
    'Video cooldown until 14:15 (24h: 2): 7-day video limit reached',
    'Video cooldown until 12-24 13:35 (24h: 0): 7-day video limit reached',
    'Timeout cooldown until 16:00 (24h: 1): Generation timed out',
    'Region cooldown until 17:30 (24h: 0): Region or IP not supported by Muse',
    'Unsupported country (VN) for Muse',
    'Geo mismatch (RU not supported by Muse)',
    'Proxy IP blocked by Muse region check',
    'Could not determine proxy country',
    'Invalid age-verification response before reset',
    'Age verification check failed (HTTP 503), reset aborted',
    'muse.ai unreachable (HTTP 403)',
    'muse.ai unreachable through proxy',
    'Selected pool proxy failed IP quality check or is disabled',
    'Account requires Meta age verification, reset aborted to protect workspace',
    'Confidential VM cannot be reset via HTTP, use Open Browser',
    'Switch to a healthy supported-region proxy before resetting VM',
    'New VM lease rejected (HTTP 403): proxy IP blocked by Muse region check',
    'New VM lease rejected (HTTP 403): Meta age verification required',
    'VM reset (a1b2c3d4)',
    'Auto-switched from blocked proxy us-wg-16',
    'Disabled: proxy us-wg-16 failed IP check, no healthy fallback',
    '7-day video limit reached',
    '24h video limit reached',
    'Video quota reached',
    'Generation timed out',
    'Video cooldown cleared',
    'Keep-alive unconfirmed (status kept): Proxy request failed (ProxyError), check proxy or auth',
    'Task error: Muse acknowledged without returning media',
    'Region or IP not supported by Muse',
    'Prompt rejected by Muse content policy',
    'Muse media service overloaded (503)',
    'Muse returned text only without media',
    'Generation timed out with no output media',
    'Session expired (HTTP 401), sign in again or update cookies',
    'Lost connection to Muse VM session: ws handshake timed out',
    'ws handshake timed out',
    'proxy_err: TLS handshake timed out',
    'Interrupted by server restart, please resubmit',
    'All video accounts are cooling down, earliest recovery in ~45m (14:10)',
    'Proxy http://127.0.0.1:18801 is at capacity (5/5)',
    // Legacy Chinese DB rows (backward compatibility)
    '\u4f1a\u8bdd\u6709\u6548 \u00b7 \u81ea\u52a8\u4fdd\u6d3b (VM: RUNNING)',
    '\u4f1a\u8bdd\u6709\u6548 \u00b7 \u81ea\u52a8\u4fdd\u6d3b (VM: UNKNOWN)',
    '\u4f1a\u8bdd\u6709\u6548 \u00b7 \u514d\u5bc6\u7eed\u7b7e30\u5929 \u00b7 \u81ea\u52a8\u4fdd\u6d3b (VM: UNKNOWN)',
    '\u4f1a\u8bdd\u6709\u6548\uff0c\u81ea\u52a8\u4fdd\u6d3b\uff08VM \u5f85\u673a\uff09',
    '\u4f1a\u8bdd\u6b63\u5e38 (VM: UNKNOWN)',
    '\u7f3a\u5c11\u6838\u5fc3 cookie\uff1ahatch_sess\uff0c\u8be5\u8d26\u53f7\u53ef\u80fd\u65e0\u6cd5\u751f\u6210',
    '\u4ee3\u7406\u5df2\u4fee\u6539\uff0c\u8bf7\u91cd\u65b0\u6d4b\u8bd5',
    '\u4ee3\u7406\u914d\u7f6e\u5df2\u4fdd\u5b58\uff0c\u8d26\u53f7\u6d4f\u89c8\u5668\u72b6\u6001\u5f85\u6d4b\u8bd5',
    '⏳ \u89c6\u9891\u989d\u5ea6\u51b7\u5374\u81f3 09:10\uff0824h\u5df2\u51fa 0 \u6761\uff09: \u8d26\u53f7\u89c6\u9891/\u5a92\u4f53\u989d\u5ea6\u5df2\u8017\u5c3d: \u8fd9\u6b21\u751f\u6210\u5931\u8d25\uff0c\u6ca1\u6709\u4ea7\u51fa\u89c6\u9891\u6587\u4ef6\uff1a\u8fd1 7 \u5929\u7684\u89c6\u9891\u751f\u6210\u989d\u5ea6\u5df2\u8fbe\u4e0a\u9650\u3002[[hatch_widge',
    '\u89c6\u9891\u989d\u5ea6\u51b7\u5374\u81f3 14:15\uff0824h\u5df2\u51fa 2 \u6761\uff09: \u8fd17\u5929\u89c6\u9891\u989d\u5ea6\u5df2\u8fbe\u4e0a\u9650',
    '\u89c6\u9891\u8d85\u65f6\u51b7\u5374\u81f3 16:00\uff0824h\u5df2\u51fa 1 \u6761\uff09: \u751f\u6210\u8d85\u65f6',
    '\u8fd17\u5929\u89c6\u9891\u989d\u5ea6\u5df2\u8fbe\u4e0a\u9650',
    '24h\u89c6\u9891\u989d\u5ea6\u5df2\u8fbe\u4e0a\u9650',
    '\u89c6\u9891\u989d\u5ea6\u5df2\u8fbe\u4e0a\u9650',
    '\u751f\u6210\u8d85\u65f6',
    'TimeoutError\uff1b\u989d\u5ea6\u7f13\u5b58\u672a\u66f4\u65b0',
    '\u5df2\u624b\u52a8\u89e3\u9664\u89c6\u9891\u51b7\u5374',
    '\u4fdd\u6d3b\u672a\u786e\u8ba4\uff08\u4fdd\u7559\u8d26\u53f7\u72b6\u6001\uff09: \u8d26\u53f7\u4ee3\u7406\u8bf7\u6c42\u5931\u8d25 (ProxyError)\uff1b\u8bf7\u68c0\u67e5\u4ee3\u7406\u8fde\u63a5\u6216\u8ba4\u8bc1\uff0c\u672a\u56de\u9000\u76f4\u8fde',
    '\u4efb\u52a1\u5f02\u5e38: \u6a21\u578b\u672a\u751f\u6210\u5a92\u4f53\uff0c\u4ec5\u8fd4\u56de\u6587\u672c: \u6b63\u5728\u6309\u7eaf\u6587\u672c brief \u751f\u6210 5 \u79d2\u89c6\u9891\uff0c\u4e0d\u53c2\u8003\u4efb\u4f55\u5386\u53f2\u56fe\u7247\u3002',
    '\u6a21\u578b\u672a\u751f\u6210\u5a92\u4f53\uff0c\u4ec5\u8fd4\u56de\u6587\u672c: \u5730\u533a\u4e0d\u53ef\u7528',
    '\u7b49\u5f85\u751f\u6210\u8d85\u65f6\uff0c\u672a\u51fa\u73b0\u65b0\u7684\u751f\u6210\u7ed3\u679c',
    '\u4f1a\u8bdd\u8ba4\u8bc1\u5931\u8d25 (/api/session HTTP 401)\uff0c\u8bf7\u5728\u5b98\u7f51\u786e\u8ba4\u767b\u5f55\u540e\u91cd\u65b0\u5bfc\u5165 cookie',
    'Muse \u5a92\u4f53\u670d\u52a1\u6682\u65f6\u4e0d\u53ef\u7528\uff08\u4e0a\u6e38\u8fc7\u8f7d/503\uff09\uff0c\u672c\u6b21\u672a\u751f\u6210\u5a92\u4f53: overloaded',
    'Noise \u8f6e\u8be2\u65ad\u8fde: ws handshake timed out',
    '\u670d\u52a1\u91cd\u542f\u4e2d\u65ad\u4e86\u4efb\u52a1\uff0c\u8bf7\u91cd\u65b0\u63d0\u4ea4',
    '\u5168\u90e8\u89c6\u9891\u8d26\u53f7\u5747\u5728\u989d\u5ea6\u51b7\u5374\u4e2d\uff0c\u9884\u8ba1\u6700\u65e9 14:10 \u6062\u590d',
    // Chinese Muse quota labels
    '\u514d\u8cbb\u8a08\u5283',
    '\u514d\u8d39\u8ba1\u5212',
    '10\u670830\u65e5',
    '\u5269\u9918 20 \u5104\u500b\u6191\u8b49',
    '\u5269\u4f59 20 \u4ebf\u4ee4\u724c',
    // Arbitrary unseen Chinese strings (must be blocked by hard zero-CJK guard)
    '\u8fd9\u662f\u4e00\u6bb5\u672a\u89c1\u8fc7\u7684\u4e2d\u6587\u9519\u8bef (HTTP 502)',
    '\u5b8c\u5168\u672a\u77e5\u7684\u9519\u8bef\u5185\u5bb9',
  ];
  for (const lang of ['vi', 'en']) {
    for (const s of samples) {
      const out = i18nMod.translateServerMessage(s, lang);
      assert.ok(out.length > 0, `Empty translation (${lang}) for: ${s}`);
      assert.ok(!CJK_RE.test(out), `Server sample leaked CJK in ${lang}: ${s} -> ${out}`);
      assert.ok(!FORBIDDEN_PUNCT_RE.test(out), `Forbidden dash/middot in translated output (${lang}): ${out}`);
      assert.ok(!out.includes('VM: UNKNOWN'), `Raw VM: UNKNOWN leaked (${lang}): ${out}`);
      assert.ok(!out.includes('hatch_widge'), `Raw widget tag leaked (${lang}): ${out}`);
    }
  }
  assert.equal(
    i18nMod.translateServerMessage('Session valid, auto keep-alive (VM standby)', 'vi'),
    'Phiên hợp lệ, tự gia hạn (VM chờ)',
  );
  assert.equal(
    i18nMod.translateServerMessage('\u4f1a\u8bdd\u6709\u6548 \u00b7 \u81ea\u52a8\u4fdd\u6d3b (VM: UNKNOWN)', 'vi'),
    'Phiên hợp lệ, tự gia hạn (VM chờ)',
  );
  assert.equal(
    i18nMod.translateServerMessage('7-day video limit reached', 'vi'),
    'Hết hạn mức video 7 ngày',
  );
  assert.equal(
    i18nMod.translateServerMessage('\u514d\u8cbb\u8a08\u5283', 'vi'),
    'Gói miễn phí',
  );
  assert.equal(
    i18nMod.translateServerMessage('10\u670830\u65e5', 'vi'),
    '30/10',
  );
  assert.equal(
    i18nMod.translateServerMessage('ProxyError: upstream dropped', 'vi'),
    'ProxyError: upstream dropped',
  );
}

// 2. Check docs, config, and tools have zero CJK characters
const zeroCjkFiles = [
  '.env.example',
  '.gitignore',
  'Dockerfile',
  'GENERATION_QUEUE.md',
  'README.md',
  'VERSION_REPORTING.md',
  'data/accounts.example.json',
  'deploy/nginx.example.conf',
  'docker-compose.yml',
  'tools/mailtm_otp.py',
];

for (const rel of zeroCjkFiles) {
  const txt = fs.readFileSync(path.join(ROOT, rel), 'utf8');
  assert.ok(!CJK_RE.test(txt), `CJK character found in ${rel}`);
}

// 3. Check guided_login.html inline script syntax, default vi, zero CJK, and zero middots/dashes
{
  const gHtml = fs.readFileSync(path.join(ROOT, 'guided_login.html'), 'utf8');
  const sStart = gHtml.lastIndexOf('<script>') + 8;
  const sEnd = gHtml.lastIndexOf('</script>');
  const gScript = gHtml.slice(sStart, sEnd);
  new Function(gScript);
  assert.match(gHtml, /<html lang="vi">/);
  assert.ok(!CJK_RE.test(gHtml), 'CJK character found in guided_login.html');
  assert.ok(!FORBIDDEN_PUNCT_RE.test(gHtml), 'Forbidden dash/middot found in guided_login.html');
}

console.log('PASS: Zero-Chinese enforcement, VI/EN localization, zero-dash/middot, and syntax checks all passed');
