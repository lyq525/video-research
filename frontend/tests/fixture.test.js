import test from 'node:test';
import assert from 'node:assert/strict';
import { createFixtureServer } from './fixture-server.mjs';

test('UI fixture is explicit, supports both modes, empty and error states', async () => {
  const server = createFixtureServer();
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = 'http://127.0.0.1:' + server.address().port;
  const read = async path => (await fetch(base + path)).json();
  try {
    const single = await read('/api/search?q=sample&mode=single');
    const two = await read('/api/search?q=sample&mode=two_stage');
    assert.notEqual(single.results[0].video_id, two.results[0].video_id);
    assert.ok(single.notes[0].includes('模拟'));
    assert.equal((await read('/api/search?q=empty')).results.length, 0);
    assert.equal((await fetch(base + '/api/search?q=error')).status, 503);
    assert.equal((await read('/api/videos?q=does-not-exist')).total, 0);
    const calls = await read('/__qa');
    assert.ok(calls.calls.some(call => call.query.mode === 'two_stage'));
  } finally { await new Promise(resolve => server.close(resolve)); }
});
