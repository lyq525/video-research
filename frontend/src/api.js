export function queryString(values) {
  return new URLSearchParams(Object.entries(values).filter(([, v]) => v !== '' && v != null)).toString();
}
export async function request(path, { method = 'GET', body, signal, allowError = false } = {}) {
  const controller = new AbortController();
  const abort = () => controller.abort();
  if (signal?.aborted) abort();
  else signal?.addEventListener('abort', abort, { once: true });
  const timeout = setTimeout(abort, 60000);
  try {
    const headers = {};
    const key = sessionStorage.getItem('vidscope-api-key');
    if (key && method !== 'GET') headers['X-API-Key'] = key;
    if (body && !(body instanceof FormData)) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(body); }
    const response = await fetch(path, { method, body, headers, signal: controller.signal });
    const raw = await response.text();
    let data;
    try { data = raw ? JSON.parse(raw) : {}; } catch { throw new Error('接口返回了非 JSON 内容，请检查服务地址'); }
    if (!response.ok && !allowError) {
      const error = new Error([data.error?.message || `请求失败 (${response.status})`, data.error?.hint].filter(Boolean).join('；'));
      error.status = response.status;
      throw error;
    }
    return data;
  } finally {
    clearTimeout(timeout);
    signal?.removeEventListener('abort', abort);
  }
}
export const videoPath = (id, action = '') => `/api/videos/${encodeURIComponent(id)}${action ? '/' + action : ''}`;
