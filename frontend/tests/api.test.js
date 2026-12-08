import test from 'node:test';
import assert from 'node:assert/strict';
import { request, queryString, videoPath } from '../src/api.js';

test('query and video paths encode user input and preserve false/zero', () => {
  assert.equal(queryString({ q: 'a dog & cat', pure: false, alpha: 0, empty: '', unused: null }), 'q=a+dog+%26+cat&pure=false&alpha=0');
  assert.equal(videoPath('a/b', 'stream'), '/api/videos/a%2Fb/stream');
});
test('write keys stay in headers; requests are same-origin', async () => {
  globalThis.sessionStorage = { getItem: () => 'test-key' };
  const original = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    assert.equal(url, '/api/feedback');
    assert.equal(options.headers['X-API-Key'], 'test-key');
    assert.deepEqual(JSON.parse(options.body), { label: 'relevant' });
    return new Response(JSON.stringify({ ok: true }));
  };
  try { assert.deepEqual(await request('/api/feedback', { method: 'POST', body: { label: 'relevant' } }), { ok: true }); }
  finally { globalThis.fetch = original; }
});
test('503 health is readable while normal API failures include the hint', async () => {
  globalThis.sessionStorage = { getItem: () => null };
  const original = globalThis.fetch;
  globalThis.fetch = async () => new Response(JSON.stringify({ error: { message: 'model missing', hint: 'prepare local weights' } }), { status: 503 });
  try {
    assert.ok((await request('/health/ready', { allowError: true })).error);
    await assert.rejects(request('/api/search'), /model missing；prepare local weights/);
  } finally { globalThis.fetch = original; }
});
