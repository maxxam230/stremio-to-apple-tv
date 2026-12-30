// Runs app/bridge.js with a stand-in for Stremio's page and its PC player: node tests/bridge_test.js
const fs = require('fs'), path = require('path'), assert = require('assert');
const sent = [], heard = {}, listeners = [], lengths = [];
const webview = { postMessage: text => sent.push(JSON.parse(text).args), addEventListener: (_, cb) => listeners.push(cb), removeEventListener() {} };
const window = { chrome: { webview }, addEventListener() {}, tvSend() {} };
window.top = window;
new Function('window', 'location', 'document', fs.readFileSync(path.join(__dirname, '..', 'app', 'bridge.js'), 'utf8'))(window, { hash: '#/player' }, { querySelectorAll: () => [] });
window.chrome.webview.addEventListener('message', e => { const [name, value] = JSON.parse(e.data).args; if (name === 'mpv-prop-change') { heard[value.name] = value.data; if (value.name === 'duration') lengths.push(value.data); } });
const send = (method, ...params) => window.chrome.webview.postMessage(JSON.stringify({ id: 0, type: 6, args: [method, params] }));
const tv = window.__tv, on = { on: true, id: null };

function plays(state) {
  tv.state(on);
  send('mpv-command', 'loadfile', 'http://127.0.0.1/film.mkv', 'replace', '-1', 'start=+60');
  tv.state({ on: true, id: tv.load.id, time: 90000, duration: 600000, paused: false, loading: false, ...state });
  sent.length = 0;
}
for (const [what, state] of [['stopped on the TV', { paused: true }], ['still loading', { loading: true }], ['playing', {}]]) {
  plays(state);
  tv.state({ on: false, here: true });
  assert.deepStrictEqual(sent[0][1].slice(0, 2), ['loadfile', 'http://127.0.0.1/film.mkv'], what);
  assert.ok(sent[0][1].includes('start=+90'), what);
  assert.strictEqual(heard.pause, false, what + ': the page thinks that it is paused');
  assert.strictEqual(heard['paused-for-cache'], false, what + ': the page thinks that it is loading');
  sent.length = 0;
  send('mpv-set-prop', 'pause', true);
  assert.deepStrictEqual(sent, [['mpv-set-prop', ['pause', true]]], what + ': the pause button works on the PC');
}

// Stremio takes a video whose length changes for live television, and switches its bar off.
const says = duration => tv.state({ on: true, id: tv.load.id, time: 90000, duration, paused: false, loading: false });
const pc = data => listeners.forEach(cb => cb({ data: JSON.stringify({ args: ['mpv-prop-change', { name: 'duration', data }] }) }));
const hears = (what, ...right) => { assert.deepStrictEqual(lengths.splice(0).filter((x, i, all) => x !== all[i - 1]), right, what); };
const load = () => { tv.state(on); send('mpv-command', 'loadfile', 'http://127.0.0.1/film.mkv', 'replace', '-1', 'start=+60'); lengths.length = 0; };
load(); says(0); says(7200400); says(7201100);
hears('one length for a video', 7200.4);
tv.state({ on: false, here: true }); pc(null); pc(7201.1);
hears('the same one on the PC', 7200.4);
assert.ok(tv.move()); says(7202000);
hears('and back on the TV', 7200.4);
load(); says(7201100);
hears('a new video has its own length', 7201.1);
tv.state({ on: false }); tv.on = false;
send('mpv-command', 'loadfile', 'http://127.0.0.1/live.mkv', 'replace', '-1'); lengths.length = 0;
pc(100); pc(110);
hears('on the PC alone nothing changes', 100, 110);
assert.ok(tv.move()); says(7000000);
hears('from the PC to the TV', 110);

// The app is silent. Only when that lasts, the video goes on here, because otherwise it would play twice.
const now = Date.now;
plays({ paused: true });
Date.now = () => now() + 10000;
send('mpv-set-prop', 'pause', false);
assert.deepStrictEqual(sent, [], 'the link only dropped for a moment');
Date.now = () => now() + 16000;
send('mpv-set-prop', 'pause', false);
assert.strictEqual(sent[0][1][0], 'loadfile', 'the app is gone');
Date.now = now;
tv.pc = null; tv.load = null;
assert.strictEqual(tv.move(), false, 'nothing plays on the PC');

// The app lost the video, but Stremio still has it.
plays({});
send('mpv-set-prop', 'aid', 2);
assert.deepStrictEqual(JSON.parse(tv.now()), { type: 'load', id: tv.load.id, url: 'http://127.0.0.1/film.mkv', audio: null, start: 90000 }, 'where it is now, and not where it began');
const lost = tv.load.id;
assert.ok(tv.move());
assert.ok(tv.load.id > lost && tv.load.start === 90000, 'picking a TV sends it again');
send('mpv-command', 'stop');
assert.strictEqual(tv.now(), null);

plays({});
tv.state({ on: false });
send('mpv-set-prop', 'pause', false);
assert.strictEqual(sent.at(-1)[0], 'mpv-set-prop', 'the app said that it closes');
assert.strictEqual(tv.load, null);
