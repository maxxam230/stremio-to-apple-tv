// Runs inside Stremio's own page. Stremio plays video by sending commands to the PC player (mpv).
// While the app is open and a TV is chosen, those commands go to the app instead, and Stremio is told
// what the TV is doing in the same way that it would hear from the PC player.
(() => {
  if (window !== window.top || window.__tv) return;
  const shell = window.chrome && window.chrome.webview;
  if (!shell) return;
  const rawPost = shell.postMessage.bind(shell), rawAdd = shell.addEventListener.bind(shell), rawRemove = shell.removeEventListener.bind(shell);
  const listeners = new Map();
  const tv = window.__tv = { on: false, beat: 0, load: null, count: 1e6, volume: null, last: {}, pc: null, pcTime: 0, length: 0, pcLength: 0,
    heard: {}, wants: null, began: 0, touched: 0, picked: 0 };  // of the PC player: what it said, the track it still has to get, when its film began, and what someone did
  const live = () => tv.on && Date.now() - tv.beat < 8000;
  // The app keeps a video for 10 seconds when only the link drops. So before that, nothing goes on here.
  const gone = () => !tv.on || Date.now() - tv.beat > 15000;
  const tell = message => { try { window.tvSend(JSON.stringify(message)); } catch { /* the app is closed */ } };
  const hear = text => { for (const cb of [...listeners.keys()]) try { cb({ data: text }); } catch { /* its own problem */ } };
  const emit = (name, data) => hear(JSON.stringify({ id: 1, object: 'transport', type: 1, args: [name, data] }));
  const prop = (name, data) => { tv.last[name] = data; emit('mpv-prop-change', { name, data }); };
  const audio = () => tv.last['track-list'] || [];
  const HIDDEN = new Set(['time-pos', 'pause', 'seeking', 'eof-reached', 'duration', 'video-params', 'track-list', 'chapter-list', 'metadata', 'path',
    'paused-for-cache', 'cache-buffering-state', 'demuxer-cache-time', 'aid', 'sid', 'vid', 'volume', 'mute', 'speed']);

  // The same loadfile command, starting somewhere else. Never add more to its options: with 'start=+90,aid=2' the PC player
  // plays nothing at all, and doesn't say so.
  const from = (params, at) => {
    const more = params.slice(2).filter(p => !/^start=/.test(String(p)));
    return ['loadfile', params[1], ...(more.length ? more : ['replace', '-1']), 'start=+' + Math.floor(at || 0)];
  };
  const number = value => /^\d+$/.test(String(value)) ? Number(value) : null;
  // Another film on the PC. Its player only says what changes, so what it said about the track and the pause still holds.
  const fresh = track => {
    tv.heard = { aid: tv.heard.aid, pause: tv.heard.pause };
    tv.wants = track;
    tv.began = Date.now();
  };
  const raw = (method, params) => rawPost(JSON.stringify({ id: 0, type: 6, args: [method, params] }));

  function begin(params, track = null) {
    const start = params.slice(1).map(p => /^start=\+?([\d.]+)/.exec(String(p))).find(Boolean);
    tv.pc = null;
    tv.load = { id: ++tv.count, url: params[1], start: start ? Number(start[1]) * 1000 : 0, raw: params, ready: false, track };
    tv.last = {};
    raw('mpv-command', ['stop']);
    tell({ type: 'load', id: tv.load.id, url: tv.load.url, start: tv.load.start });
    // Say that the video is ready, because Stremio chooses its subtitles only after that.
    setTimeout(() => {
      if (!tv.load) return;
      emit('mpv-event-video-ready', { loadId: tv.load.id, ready: false });
      prop('track-list', []);
      prop('sid', 'no');
      prop('chapter-list', []);
      prop('video-params', {});
      prop('paused-for-cache', false);
      prop('volume', 50);
      emit('mpv-event-video-ready', { loadId: tv.load.id, ready: true });
    });
  }

  // Go on playing on the PC, where the TV was.
  function here() {
    tv.pc = from(tv.load.raw, tv.last['time-pos']);
    tv.pcTime = tv.last['time-pos'] || 0;
    fresh(number(tv.last.aid ?? tv.load.track));
    tv.load = null;
    raw('mpv-command', tv.pc);
    raw('mpv-set-prop', ['pause', false]);
    // The PC player was never paused, so it doesn't report this. Without it, Stremio's pause button does nothing.
    prop('pause', false);
    prop('paused-for-cache', false);
    if (tv.volume !== null) emit('mpv-prop-change', { name: 'volume', data: tv.volume });
  }

  // Returns true if the command was for the TV.
  function take(method, params) {
    if (!Array.isArray(params)) return false;
    const [name, value] = params;
    if (method === 'mpv-command') {
      if (name === 'loadfile' || name === 'stop') tv.length = tv.pcLength = 0;
      if (name === 'loadfile' && live()) { begin(params); return true; }
      if (name === 'loadfile') { tv.load = null; tv.pc = params; tv.pcTime = 0; fresh(null); }
      if (name === 'stop') tv.pc = null;
      if (name === 'stop' && tv.load) {
        tell({ type: 'stop', id: tv.load.id });
        tv.load = null;
        if (tv.volume !== null) emit('mpv-prop-change', { name: 'volume', data: tv.volume });
      }
      return false;
    }
    if (method !== 'mpv-set-prop') return false;
    if (!tv.load) {
      // Stremio also says some of this by itself, right after a film begins and when a phone picked something.
      if (tv.pc && ['pause', 'time-pos', 'aid'].includes(name) && Date.now() - tv.began > 1500 && Date.now() - tv.picked > 500) tv.touched++;
      return false;
    }
    if (!live()) {
      // The app was closed while the TV played. Pressing play goes on here, on the PC.
      if (name === 'pause' && !value && gone()) { here(); return false; }
      return HIDDEN.has(name);
    }
    if (name === 'pause') { tell({ type: 'pause', value: !!value }); prop('pause', !!value); return true; }
    if (name === 'time-pos') { tell({ type: 'seek', to: value * 1000 }); prop('time-pos', value); return true; }
    if (name === 'volume') {
      // A TV only knows louder and softer, so the slider goes back to the middle.
      if (value !== 50) tell({ type: 'volume', up: value > 50 });
      setTimeout(() => prop('volume', 50));
      return true;
    }
    if (name === 'aid') {
      const track = audio().find(t => String(t.id) === String(value));
      if (track && String(tv.last.aid) !== String(track.id)) { tell({ type: 'audio', track: track.id }); prop('aid', track.id); }
      return true;
    }
    if (name === 'speed') { if (value && value !== 1) setTimeout(() => prop('speed', 1)); return true; }
    return HIDDEN.has(name);
  }

  function post(text) {
    let message = null;
    try { message = JSON.parse(text); } catch { /* not ours */ }
    if (message && Array.isArray(message.args) && take(message.args[0], message.args[1])) return;
    rawPost(text);
  }

  function add(type, cb, options) {
    if (type !== 'message' || typeof cb !== 'function') return rawAdd(type, cb, options);
    const own = event => {
      let args = null;
      try { args = JSON.parse(event.data).args; } catch { /* not ours */ }
      if (Array.isArray(args) && args[0] === 'mpv-prop-change' && args[1]) {
        if (args[1].name === 'volume' && !tv.load) tv.volume = args[1].data;
        if (args[1].name === 'time-pos' && tv.pc && args[1].data) tv.pcTime = args[1].data;
        if (tv.load && HIDDEN.has(args[1].name)) return;
        if (args[1].name === 'duration') {
          if (tv.length) return cb({ data: JSON.stringify({ ...JSON.parse(event.data), args: [args[0], { ...args[1], data: tv.length }] }) });
          tv.pcLength = args[1].data || tv.pcLength;
        }
      }
      if (tv.load && Array.isArray(args) && String(args[0]).startsWith('mpv-event-')) return;
      cb(event);
    };
    listeners.set(cb, own);
    rawAdd(type, own, options);
  }
  const remove = (type, cb, options) => { rawRemove(type, listeners.get(cb) || cb, options); listeners.delete(cb); };

  // What the PC player says about its film.
  rawAdd('message', event => {
    let args = null;
    try { args = JSON.parse(event.data).args; } catch { /* not ours */ }
    if (!Array.isArray(args) || args[0] !== 'mpv-prop-change' || !args[1]) return;
    const { name, data } = args[1];
    tv.heard[name] = data;
    if (name !== 'track-list' || !tv.pc || !Array.isArray(data) || !data.length) return;
    tv.began = Date.now();  // from here on, Stremio chooses its tracks by itself
    // It begins with the track that the file prefers, so it gets the one that was chosen. Before this it has no tracks yet.
    if (tv.wants && data.some(t => t.type === 'audio' && t.id === tv.wants)) raw('mpv-set-prop', ['aid', String(tv.wants)]);
    tv.wants = null;
  });

  // Closing Stremio's window can also hide it next to the clock. Minimizing doesn't say this.
  let open = true;
  rawAdd('message', event => {
    let args = null;
    try { args = JSON.parse(event.data).args; } catch { /* not ours */ }
    if (!Array.isArray(args) || args[0] !== 'win-visibility-changed' || !args[1] || !!args[1].visible === open) return;
    open = !!args[1].visible;
    tell({ type: 'window', open });
  });

  // Take the place of the connection to the PC player, in whichever way this browser version allows.
  const own = { postMessage: post, addEventListener: add, removeEventListener: remove };
  const ways = [
    () => Object.entries(own).forEach(([name, value]) => Object.defineProperty(shell, name, { value, configurable: true, writable: true })),
    () => Object.defineProperty(window.chrome, 'webview', { value: own, configurable: true }),
    () => Object.defineProperty(window, 'chrome', { value: new Proxy(window.chrome, { get: (t, k) => k === 'webview' ? own : Reflect.get(t, k) }), configurable: true }),
  ];
  for (const way of ways) {
    try { way(); } catch { continue; }
    if (window.chrome.webview.postMessage === post && window.chrome.webview.addEventListener === add) { tv.works = true; break; }
  }

  // The arrow keys skip 30 seconds while the TV plays.
  window.addEventListener('keydown', event => {
    if (!tv.load || !live() || event.ctrlKey || event.altKey || event.metaKey || !location.hash.startsWith('#/player')) return;
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    if (event.target instanceof Element && event.target.closest('input, textarea, [contenteditable="true"]')) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    tell({ type: 'skip', by: event.key === 'ArrowLeft' ? -30000 : 30000 });
  }, true);

  // What the TV is doing, from the app. Times are in milliseconds.
  tv.state = s => {
    tv.beat = Date.now();
    const was = tv.on;
    tv.on = s.on;
    if (!s.on && tv.load) {
      // This PC was chosen, or the app closes: then Stremio waits until you press play.
      if (s.here) here(); else if (was) { prop('paused-for-cache', false); prop('pause', true); }
    }
    if (!s.on || !tv.load || s.id !== tv.load.id) return;
    if (s.tracks && !tv.load.tracks) {
      tv.load.tracks = true;
      // The track that played on the PC goes along to the TV.
      const same = s.tracks.find(t => t.id === tv.load.track) || s.tracks[0];
      prop('aid', same ? same.id : null);
      if (same && same !== s.tracks[0]) tell({ type: 'audio', track: same.id });
      prop('track-list', s.tracks);
    }
    const change = (name, data) => { if (tv.last[name] !== data) prop(name, data); };
    // Stremio takes a video whose length changes for live television, and switches its bar off. So it hears one length,
    // from its own loadfile until the next one or a stop, also when the video goes to the PC and back.
    if (s.duration > 0) {
      tv.length = tv.length || tv.pcLength || s.duration / 1000;
      change('duration', tv.length);
    }
    if (s.time !== null) change('time-pos', s.time / 1000);
    change('paused-for-cache', s.loading);
    change('pause', s.paused);
    if (s.ended) emit('mpv-event-ended', { reason: 'eof' });
  };

  // A TV was picked. Returns whether a video goes there from the PC.
  tv.move = () => {
    tv.state({ on: true, id: null });
    if (tv.pc) begin(from(tv.pc, tv.pcTime), tv.wants || number(tv.heard.aid));
    else if (tv.load) begin(from(tv.load.raw, (tv.last['time-pos'] ?? tv.load.start / 1000)), number(tv.last.aid ?? tv.load.track));  // the app lost it
    return !!tv.load;
  };

  // The video that Stremio has for the TV, and where it is by now. For when the app lost it.
  tv.now = () => tv.load && JSON.stringify({ type: 'load', id: tv.load.id, url: tv.load.url, audio: tv.last.aid ?? null,
    start: tv.last['time-pos'] == null ? tv.load.start : tv.last['time-pos'] * 1000 });

  // Stremio's player keeps the chosen subtitles in its React state.
  const videoState = () => {
    const read = fiber => {
      let found = null;
      for (let hook = fiber.memoizedState, n = 0; hook && typeof hook === 'object' && n < 300; hook = hook.next, n++) {
        const value = hook.memoizedState;
        if (value && typeof value === 'object' && value.current && typeof value.current === 'object' && typeof value.current.dispatch === 'function') tv.video = value.current;
        if (Array.isArray(value) && value[0] && typeof value[0].onExtraSubtitlesDelayChanged === 'function') tv.menu = value[0];
        // What its audio menu calls. That menu only exists while it is open, so look for the function itself.
        if (Array.isArray(value) && typeof value[0] === 'function' && value[0].length === 1 && /\.setAudioTrack\(/.test(String(value[0]))) tv.audio = value[0];
        if (!found && value && typeof value === 'object' && !Array.isArray(value) && 'selectedExtraSubtitlesTrackId' in value) found = value;
      }
      return found;
    };
    const root = [...document.querySelectorAll('body, body > *')].map(e => e[Object.keys(e).find(k => k.startsWith('__reactContainer$'))]).find(Boolean);
    if (!root) return null;
    const stack = [root.stateNode && root.stateNode.current || root];
    for (let n = 0; stack.length && n < 50000; n++) {
      const fiber = stack.pop();
      if (typeof fiber.type === 'function' || fiber.tag === 0 || fiber.tag === 15 || fiber.tag === 11) {
        const found = read(fiber);
        if (found) return found;
      }
      if (fiber.sibling) stack.push(fiber.sibling);
      if (fiber.child) stack.push(fiber.child);
    }
    return null;
  };

  // What is being watched, for the app's window.
  tv.info = async () => {
    const ready = x => x && x.type === 'Ready' ? x.content : null;
    const out = { id: tv.load ? tv.load.id : null, page: location.hash.slice(0, 9), subs: null, chosen: false, settled: false, tracks: [] };
    const player = window.core ? await window.core.getState('player') : null;
    if (player) {
      const meta = ready(player.metaItem) || {}, series = player.seriesInfo || {}, next = player.nextVideo;
      const video = series.season != null && Array.isArray(meta.videos) ? meta.videos.find(v => v.season === series.season && v.episode === series.episode) : null;
      Object.assign(out, {
        name: meta.name || player.title || null, title: player.title || null, poster: meta.poster || null, background: meta.background || null,
        season: series.season ?? null, episode: series.episode ?? null, episodeTitle: video ? video.title : null,
        next: next ? { season: next.season ?? (next.seriesInfo || {}).season ?? null, episode: next.episode ?? (next.seriesInfo || {}).episode ?? null, title: next.title || null, thumbnail: next.thumbnail || null } : null,
      });
    }
    const v = videoState();
    if (v) {
      const id = v.selectedExtraSubtitlesTrackId, track = id && (v.extraSubtitlesTracks || []).find(t => t.id === id);
      const url = track && (track.fallbackUrl || track.url);
      out.chosen = true;
      out.tracks = (v.extraSubtitlesTracks || []).filter(t => /^https?:/i.test(t.fallbackUrl || t.url || '')).map(t => ({ id: t.id, lang: t.lang || '', label: t.label || '', origin: t.origin || '' }));
      const settings = (((await window.core.getState('ctx')) || {}).profile || {}).settings || {}, on = ((player || {}).streamState || {}).subtitlesEnabled;
      out.settled = !!id || on === false || (!on && !settings.subtitlesLanguage && !settings.secondarySubtitlesLanguage);
      if (url && /^https?:/i.test(url)) out.subs = { id, url, delay: Math.round(v.extraSubtitlesDelay || 0), lang: track.lang || null };
    }
    return JSON.stringify(out);
  };

  // The film that Stremio plays on the PC itself, for the phones. Times are in milliseconds.
  tv.pcSays = () => {
    if (!tv.pc || tv.load) return null;
    const h = tv.heard, tracks = (h['track-list'] || []).filter(t => t.type === 'audio');
    return JSON.stringify({ time: Math.max(0, h['time-pos'] ?? tv.pcTime) * 1000, duration: (tv.length || h.duration || 0) * 1000, paused: !!h.pause,
      loading: h['time-pos'] == null || !!h['paused-for-cache'], touched: tv.touched, track: tv.wants || number(h.aid),
      tracks: tracks.map((t, n) => ({ id: t.id, lang: String(t.lang || 'Track ' + (n + 1)), title: String(t.title || '') })) });
  };
  // A command from a phone for that film. The PC player tells Stremio itself what changed.
  tv.pcDo = (what, value) => {
    if (!tv.pc || tv.load) return;
    if (what === 'pause') raw('mpv-set-prop', ['pause', !!value]);
    if (what === 'seek') { raw('mpv-set-prop', ['time-pos', value / 1000]); tv.pcTime = value / 1000; }
  };

  // Choices made in the app's window go through Stremio, so that both show the same.
  tv.pick = (what, value) => {
    videoState();
    if (!tv.load && !tv.pc || !tv.video) return;
    tv.picked = Date.now();
    const set = (propName, propValue) => tv.video.dispatch({ type: 'setProp', propName, propValue });
    const menu = tv.menu || {}, track = value && (menu.extraSubtitlesTracks || []).find(t => t.id === value);
    if (what === 'subs' && typeof menu.onExtraSubtitlesTrackSelected === 'function' && (!value || track)) menu.onExtraSubtitlesTrackSelected(track || null);
    else if (what === 'subs') { set('selectedSubtitlesTrackId', null); set('selectedExtraSubtitlesTrackId', value); }
    if (what === 'delay' && typeof menu.onExtraSubtitlesDelayChanged === 'function') menu.onExtraSubtitlesDelayChanged(value);
    else if (what === 'delay') set('extraSubtitlesDelay', value);
    // Stremio only remembers a track that came through its own menu. Any other one it changes back when the film moves.
    if (what === 'audio' && tv.audio) tv.audio('EMBEDDED_' + value);
    else if (what === 'audio') set('selectedAudioTrackId', 'EMBEDDED_' + value);
  };

  tv.next = async () => {
    const player = window.core && await window.core.getState('player');
    const links = player && player.nextVideo && player.nextVideo.deepLinks;
    const link = links && (links.player || links.metaDetailsStreams);
    if (link) location.replace('#' + link.replace(/^#/, ''));
    return !!link;
  };
})();
