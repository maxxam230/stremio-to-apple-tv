// Runs app/bridge.js with a stand-in for Stremio's page and its PC player: node tests/bridge_test.js
const fs = require('fs'), path = require('path'), assert = require('assert');
const sent = [], heard = {}, listeners = [];
const webview = { postMessage: text => sent.push(JSON.parse(text).args), addEventListener: (_, cb) => listeners.push(cb), removeEventListener() {} };
const window = { chrome: { webview }, addEventListener() {}, tvSend() {} };
window.top = window;
new Function('window', 'location', 'document', fs.readFileSync(path.join(__dirname, '..', 'app', 'bridge.js'), 'utf8'))(window, { hash: '#/player' }, { querySelectorAll: () => [] });
window.chrome.webview.addEventListener('message', e => { const [name, value] = JSON.parse(e.data).args; if (name === 'mpv-prop-change') heard[value.name] = value.data; });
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
