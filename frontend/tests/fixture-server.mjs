// Local UI fixture only. Never used by the product or real model inference.
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const root = path.resolve(fileURLToPath(new URL('../../', import.meta.url)));
const sample = process.env.VIDSCOPE_FIXTURE_VIDEO || '';
const calls = [];
let items = [{ id: 'qa-a', title: '界面测试视频 A（合成素材）', duration_s: 2, status: 'READY', manual_tags: [], text_status: '', error: '' }, { id: 'qa-b', title: '界面测试视频 B（合成素材）', duration_s: 2, status: 'READY', manual_tags: [], text_status: '', error: '' }];
let jobs = [];
const config = { alpha: .4, candidates: 20, top_k: 5, encoder_backend: 'openclip', embedding_dim: 512, frames_per_video: 8 };
function hit(v, i) { return { ...v, video_id: v.id, score: .84 - .12 * i, coarse_score: .6, fine_score: 1 - .2 * i, best_time_s: .5, best_frame_index: 2, reasons: [], concepts: [], matched_concepts: [], signals: [] }; }
function send(res, value, code = 200) { res.writeHead(code, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(value)); }
function serve(req, res, file) {
  if (!fs.existsSync(file)) { res.writeHead(404); res.end(); return; }
  const size = fs.statSync(file).size;
  const type = ({ '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.mp4': 'video/mp4' })[path.extname(file)] || 'application/octet-stream';
  const range = req.headers.range?.match(/bytes=(\d+)-(\d*)/);
  const start = range ? Number(range[1]) : 0, end = range && range[2] ? Math.min(Number(range[2]), size - 1) : size - 1;
  res.writeHead(range ? 206 : 200, { 'Content-Type': type, 'Content-Length': end - start + 1, 'Accept-Ranges': 'bytes', ...(range ? { 'Content-Range': `bytes ${start}-${end}/${size}` } : {}) });
  fs.createReadStream(file, { start, end }).pipe(res);
}
export function createFixtureServer() { return http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://127.0.0.1:3217');
  if (calls.length >= 1000) calls.shift();
  calls.push({ path: url.pathname, query: Object.fromEntries(url.searchParams), method: req.method });
  if (url.pathname === '/__qa') return send(res, { calls, items, jobs });
  if (url.pathname === '/health/ready') return send(res, { ready: true, checks: { model: { ok: true, path: 'UI MOCK — no real model loaded' }, index: { ok: true, videos: items.length } } });
  if (url.pathname === '/api/system/stats') return send(res, { config, model: { encoder: 'UI MOCK', model: '界面模拟数据 / 非真实推理', device: 'mock' }, index: { videos: items.length, version: 'ui-fixture', last_build_ms: 0 }, jobs: {}, feedback: {}, energy: {} });
  if (url.pathname === '/api/system/audit') return send(res, { items: [] });
  if (url.pathname === '/api/system/concepts') return send(res, []);
  if (url.pathname === '/api/search') {
    const q = url.searchParams.get('q');
    if (q === 'error') return send(res, { error: { message: '测试模型未就绪', hint: '这是错误状态测试' } }, 503);
    const ordered = url.searchParams.get('mode') === 'single' ? [...items].reverse() : items;
    return send(res, { query: q, results: q === 'empty' ? [] : ordered.map(hit), notes: ['仅用于 Vue 界面验证，合成视频与模拟分数'], took_ms: 1.2, total_candidates: items.length, mode: url.searchParams.get('mode'), cached: false });
  }
  if (url.pathname === '/api/videos' && req.method === 'GET') {
    const filtered = items.filter(v => (!url.searchParams.get('q') || v.title.includes(url.searchParams.get('q'))) && (!url.searchParams.get('status') || v.status === url.searchParams.get('status')));
    const page = Math.max(1, Number(url.searchParams.get('page') || 1)), size = Math.max(1, Number(url.searchParams.get('page_size') || 12));
    return send(res, { items: filtered.slice((page - 1) * size, page * size), total: filtered.length });
  }
  if (url.pathname === '/api/videos' && req.method === 'POST') {
    for await (const chunk of req) { /* drain synthetic multipart upload */ }
    const id = 'qa-upload-' + items.length;
    items.push({ ...items[0], id, title: '界面测试上传（合成素材）', status: 'READY' });
    return send(res, { video_id: id, job_id: 'qa-job', status: 'QUEUED' }, 202);
  }
  if (url.pathname === '/api/jobs') return send(res, { items: jobs });
  if (url.pathname === '/api/feedback') return send(res, { ok: true, applied: false, message: '测试反馈已保存' });
  if (url.pathname.startsWith('/api/system/maintenance/')) return send(res, { ok: true });
  if (url.pathname.endsWith('/thumb/1')) return serve(req, res, root + '/frontend/static/img/placeholder.svg');
  if (url.pathname.endsWith('/stream')) return serve(req, res, sample);
  if (url.pathname.endsWith('/similar')) return send(res, items.map(hit));
  if (url.pathname.startsWith('/api/videos/') && req.method === 'DELETE') { items = items.filter(v => v.id !== decodeURIComponent(url.pathname.split('/')[3])); return send(res, { ok: true }); }
  if (url.pathname.startsWith('/ui/')) return safeAsset(req, res, 'frontend/dist', url.pathname.slice(4));
  if (url.pathname.startsWith('/static/')) return safeAsset(req, res, 'frontend/static', url.pathname.slice(8));
  if (['/', '/library', '/system'].includes(url.pathname)) {
    const entry = path.join(root, 'frontend/dist/index.html');
    if (!fs.existsSync(entry)) return send(res, { error: { message: 'Run npm run build first' } }, 503);
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
    return res.end(fs.readFileSync(entry, 'utf8').replace('<body>', '<body><p style="padding:16px;background:#fff0bc;color:#2d2614;text-align:center">界面演示数据：没有加载模型，分数与视频条目均为模拟。重启后重置。</p>'));
  }
  return send(res, { error: { message: 'QA route missing' } }, 404);
}); }
function safeAsset(req, res, directory, name) {
  const base = path.resolve(root, directory), file = path.resolve(base, name);
  if (!file.startsWith(base + path.sep)) return send(res, {}, 404);
  return serve(req, res, file);
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const port = Number(process.env.VIDSCOPE_FIXTURE_PORT || 3217);
  createFixtureServer().listen(port, '127.0.0.1', () => process.stdout.write('UI fixture only: http://127.0.0.1:' + port + '\n'));
}
