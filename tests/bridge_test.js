// Runs app/bridge.js with a stand-in for Stremio's page and its PC player: node tests/bridge_test.js
const fs = require('fs'), path = require('path'), assert = require('assert');
const sent = [], heard = {}, listeners = [], lengths = [], told = [], page = [];
const webview = { postMessage: text => sent.push(JSON.parse(text).args), addEventListener: (_, cb) => listeners.push(cb), removeEventListener() {} };
const window = { chrome: { webview }, addEventListener() {}, tvSend: text => told.push(JSON.parse(text)) };
window.top = window;
new Function('window', 'location', 'document', fs.readFileSync(path.join(__dirname, '..', 'app', 'bridge.js'), 'utf8'))(window, { hash: '#/player' }, { querySelectorAll: () => page });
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

// The audio track that was picked goes along to every screen.
const pcHears = (name, data) => listeners.forEach(cb => cb({ data: JSON.stringify({ args: ['mpv-prop-change', { name, data }] }) }));
const tracks = [{ id: 1, type: 'audio', lang: 'eng' }, { id: 2, type: 'audio', lang: 'fra' }];
load();
tv.state({ on: true, id: tv.load.id, time: 90000, duration: 600000, paused: false, loading: false, tracks });
assert.strictEqual(heard.aid, 1);
send('mpv-set-prop', 'aid', '2');
sent.length = 0;
tv.state({ on: false, here: true });
assert.deepStrictEqual(sent[0], ['mpv-command', ['loadfile', 'http://127.0.0.1/film.mkv', 'replace', '-1', 'start=+90']], 'to the PC, with nothing else in its options');
assert.deepStrictEqual(sent.filter(([, [name]]) => name === 'aid'), [], 'it has no tracks yet');
sent.length = 0;
pcHears('track-list', []); pcHears('aid', 1); pcHears('track-list', tracks);
assert.deepStrictEqual(sent, [['mpv-set-prop', ['aid', '2']]], 'and then the track');
pcHears('track-list', tracks);
assert.strictEqual(sent.length, 1, 'only once');
send('mpv-set-prop', 'aid', '2');
assert.strictEqual(tv.touched, 0, 'Stremio does that by itself then');
pcHears('aid', 2); told.length = 0;
assert.ok(tv.move());
tv.state({ on: true, id: tv.load.id, time: 95000, duration: 600000, paused: false, loading: false, tracks });
assert.strictEqual(heard.aid, 2);
assert.deepStrictEqual(told.map(m => m.type + ' ' + (m.track ?? m.start)), ['load 90000', 'audio 2'], 'and back to the TV');
send('mpv-command', 'loadfile', 'http://127.0.0.1/other.mkv', 'replace', '-1');
tv.state({ on: true, id: tv.load.id, time: 0, duration: 600000, paused: false, loading: false, tracks });
assert.strictEqual(heard.aid, 1, 'another film chooses for itself');

// A film on the PC itself, for a phone.
tv.state({ on: false }); tv.on = false;
assert.strictEqual(tv.pcSays(), null, 'nothing plays on the PC');
send('mpv-command', 'loadfile', 'http://127.0.0.1/here.mkv', 'replace', '-1');
tv.touched = 0;
send('mpv-set-prop', 'pause', false);
assert.strictEqual(JSON.parse(tv.pcSays()).loading, true);
for (const [name, data] of [['duration', 600], ['time-pos', 12.5], ['track-list', [...tracks, { id: 1, type: 'video' }]], ['aid', 2]]) pcHears(name, data);
assert.deepStrictEqual(JSON.parse(tv.pcSays()), { time: 12500, duration: 600000, paused: false, loading: false, touched: 0, track: 2,
  tracks: [{ id: 1, lang: 'eng', title: '' }, { id: 2, lang: 'fra', title: '' }] });
sent.length = 0;
tv.pcDo('pause', true); tv.pcDo('seek', 42000);
assert.deepStrictEqual(sent, [['mpv-set-prop', ['pause', true]], ['mpv-set-prop', ['time-pos', 42]]]);
tv.began = 0;
send('mpv-set-prop', 'pause', false);
assert.strictEqual(JSON.parse(tv.pcSays()).touched, 1, 'someone at the PC did that');
send('mpv-command', 'loadfile', 'http://127.0.0.1/after.mkv', 'replace', '-1');
pcHears('track-list', tracks);
assert.strictEqual(JSON.parse(tv.pcSays()).track, 2, 'the PC player says nothing about a track that stays the same');

// A track that a phone picks goes through the function of Stremio's own menu, because only then Stremio keeps it.
const picked = [], hook = (memoizedState, next = null) => ({ memoizedState, next });
const select = id => { const video = { setAudioTrack: x => picked.push(x) }; video.setAudioTrack(id); };
page.push({ __reactContainer$x: { type: () => {}, memoizedState: hook({ current: { dispatch: a => picked.push(a) } }, hook([select, []], hook({ selectedExtraSubtitlesTrackId: null }))) } });
tv.pick('audio', 1);
assert.deepStrictEqual(picked, ['EMBEDDED_1']);
page.length = 0;
send('mpv-command', 'stop');
assert.strictEqual(tv.pcSays(), null);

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
