{
  const $ = (id) => document.getElementById(id);
  const clock = (ms) => {
    const t = Math.max(0, Math.floor(ms / 1000)),
      h = Math.floor(t / 3600),
      m = Math.floor(t / 60) % 60,
      x = String(t % 60).padStart(2, '0');
    return h ? h + ':' + String(m).padStart(2, '0') + ':' + x : m + ':' + x;
  };
  const text = (id, value) => {
    if ($(id).textContent !== value) $(id).textContent = value;
  };
  const web = (value) => (/^https?:|^picture\//i.test(value || '') ? value : '');
  const el = (tag, content, props) => {
    const e = Object.assign(document.createElement(tag), props);
    if (content) e.append(...[].concat(content));
    return e;
  };
  const names = (() => {
    try {
      return new Intl.DisplayNames([navigator.language, 'en'], { type: 'language' });
    } catch {
      return null;
    }
  })();
  const language = (code) => {
    if (!code) return '';
    if (/^(und|mul|zxx)$/i.test(code)) return 'Unknown';
    try {
      const n = names.of(code);
      return n === code ? code : n[0].toUpperCase() + n.slice(1);
    } catch {
      return code;
    }
  };
  $('gear').innerHTML = ICONS.settings + '<i class="dot" id="dot" hidden></i>';
  $('full').innerHTML = ICONS.fullScreen;
  $('back').innerHTML = ICONS.back + '<small>30</small>';
  $('fwd').innerHTML = ICONS.forward + '<small>30</small>';
  $('stop').innerHTML = ICONS.stop;
  $('skip').innerHTML = ICONS.next;
  document.querySelector('#subs .ic').innerHTML = ICONS.subtitles;
  document.querySelector('#audio .ic').innerHTML = ICONS.audio;
  document.querySelector('.go').innerHTML = ICONS.play;
  document.querySelectorAll('.close').forEach((e) => {
    e.innerHTML = ICONS.close;
  });

  let s = null,
    got = 0,
    dragging = false,
    sheet = '',
    message = '',
    coding = null,
    opener = null,
    drawn = {};
  const PHONE = location.pathname.startsWith('/phone/');
  document.documentElement.classList.toggle('phone', PHONE);
  const post = (path, body) =>
    fetch(path, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) }).then(async (r) => {
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw Object.assign(new Error(d.error || 'That did not work'), d);
      return d;
    });
  const control = (body) =>
    post('controls/do', { ...body, tv: s && s.now && s.now.tv }).then(corrected, (e) => {
      corrected(e);
      flash(e.message);
    });
  // The bar moves at once. The answer says where the video really is.
  const corrected = (d) => {
    if (d.time === undefined || !s || !s.now || dragging) return;
    s.now.time = d.time;
    got = performance.now();
    tick();
  };
  let flashed = '',
    flashing = 0;
  const flash = (value) => {
    flashed = value;
    clearTimeout(flashing);
    flashing = setTimeout(() => {
      flashed = '';
      if (s && s.now) draw();
    }, 3000);
    if (s && s.now) draw();
  };
  const say = (value) => {
    message = value;
    text('message', value);
  };
  const place = () => {
    const n = s.now;
    return Math.min(n.duration || Infinity, n.time + (n.state === 'playing' ? performance.now() - got : 0));
  };
  const changed = (key, value) => {
    const j = JSON.stringify(value);
    if (drawn[key] === j) return false;
    drawn[key] = j;
    return true;
  };

  const VLC = { off: 'VLC is closed', idle: 'VLC is open', loading: 'Loading a video', playing: 'Playing', paused: 'Paused' };

  function bar(ms) {
    const d = s.now.duration || 1,
      part = Math.min(100, (100 * ms) / d) + '%';
    $('done').style.width = part;
    $('knob').style.left = part;
    $('tip').style.left = Math.min(94, Math.max(6, parseFloat(part))) + '%';
    text('time', clock(ms));
    text('left', s.now.duration ? clock(d - ms) + ' left' : '');
    if (dragging) text('tip', clock(ms));
    $('bar').setAttribute('aria-valuetext', clock(ms));
  }
  function tick() {
    if (s && s.now && !dragging) {
      const at = place();
      $('bar').value = at;
      bar(at);
    }
  }

  function draw() {
    const n = s.now,
      info = (n && n.info) || {},
      m = s.message;
    if (changed('tvs', [s.tvs, s.target])) {
      $('tvs').replaceChildren(
        ...(s.tvs.length ? s.tvs.map((t) => [t.id, t.name, t.vlc]).concat([['pc', 'This PC', null]]) : []).map(([id, label, vlc]) => {
          const b = el(
            'button',
            [...(vlc !== null && id === s.target ? [el('b', '', { className: vlc === 'off' ? 'off' : '', title: VLC[vlc] })] : []), label],
            { onclick: () => (PHONE ? post('target', { id }) : post('manage', { do: 'target', id })).catch((e) => say(e.message)) },
          );
          b.setAttribute('aria-pressed', id === s.target);
          return b;
        }),
      );
      $('tvs').hidden = !s.tvs.length;
    }
    $('playing').hidden = !n;
    $('playing').style.display = n ? 'contents' : 'none';
    $('ready').hidden = !!n;
    const art = n ? web(info.background) || web(info.poster) : '';
    if (changed('art', [art, !!n])) {
      $('art').style.height = n ? '' : '620px';
      $('scene').innerHTML = scene('a', n ? DUSK : NIGHT);
      $('scene').style.height = '100%';
      $('scene').firstChild.style.cssText = 'width:100%;height:100%;display:block';
      $('picture').hidden = true;
      $('scene').hidden = false;
      if (art) $('picture').src = art;
      else $('picture').removeAttribute('src');
    }
    if (!n) {
      text('big', m.title);
      text('more', m.text);
      text('main', m.button);
      $('main').hidden = !m.button;
      document.title = 'Stremio to Apple TV';
      if (sheet === 'choose') open('');
      return settings();
    }
    const c = n.choices,
      loading = n.state === 'loading',
      stopped = n.state === 'stopped';
    text('live', flashed || m.title);
    $('busy').hidden = !loading;
    const title = info.name || 'A video in VLC',
      number = info.season != null && info.episode != null ? 'Season ' + info.season + ', episode ' + info.episode : '';
    text('title', title);
    text('episode', [number, info.episodeTitle].filter(Boolean).join(': '));
    document.title = title + ' - Stremio to Apple TV';
    $('bar').max = n.duration || 1;
    $('bar').disabled = loading || !n.duration;
    $('loaded').style.width = 100 * n.loaded + '%';
    const start = n.state === 'paused' || stopped;
    if (changed('toggle', start)) {
      $('toggle').innerHTML = start ? ICONS.play : ICONS.pause;
      $('toggle').setAttribute('aria-label', start ? 'Play' : 'Pause');
    }
    $('toggle').title = m.do === 'play' ? m.button : ''; // the big button does the same as the one of the message
    $('back').disabled = $('fwd').disabled = stopped;
    $('stop').disabled = stopped;
    $('problem').hidden = !m.problem;
    text('problemText', m.text);
    text('problemDo', m.button);
    $('problemDo').hidden = !m.button;
    const next = c && info.next;
    $('skip').disabled = !next;
    $('next').hidden = !next;
    if (next && changed('next', [next, art])) {
      text('nextName', (next.episode != null ? next.episode + '. ' : '') + (next.title || 'Next'));
      const image = web(next.thumbnail) || art;
      $('thumb').innerHTML = scene('n', NIGHT);
      if (image)
        $('thumb').replaceChildren(
          el('img', '', {
            src: image,
            alt: '',
            onerror() {
              $('thumb').innerHTML = scene('n', NIGHT);
            },
          }),
        );
    }
    const sub = c && c.subs.find((t) => t.id === c.sub),
      track = c && c.audio.find((t) => t.id === c.track);
    $('subs').disabled = !c || !c.subs.length;
    $('audio').disabled = !c || c.audio.length < 2;
    text('subName', !c ? 'On the TV' : sub ? language(sub.lang) || sub.label : c.subs.length ? 'Off' : 'None found');
    text('audioName', !c ? 'On the TV' : track ? language(track.lang) : 'Standard');
    if (sheet === 'choose') options();
    settings();
    tick();
  }

  // -- the panels -------------------------------------------------------------
  let kind = 'subs';
  function options() {
    const c = s.now && s.now.choices;
    if (!c) return open('');
    const chosen = kind === 'subs' ? c.sub : c.track;
    text('delay', (c.delay > 0 ? '+' : '') + (c.delay / 1000).toFixed(1) + ' s');
    $('sync').hidden = kind !== 'subs' || !c.sub;
    if (!changed('options', [kind, chosen, c.subs, c.audio])) return;
    const count = {},
      own = navigator.language.slice(0, 2),
      first = (t) => {
        const l = language(t.lang);
        return l === language(own) ? 0 : l === language('en') ? 1 : 2;
      };
    const rows =
      kind === 'subs'
        ? [
            ['', 'Off', ''],
            ...[...c.subs]
              .sort((a, b) => first(a) - first(b) || language(a.lang).localeCompare(language(b.lang)))
              .map((t) => {
                const l = language(t.lang) || t.label;
                count[l] = (count[l] || 0) + 1;
                return [t.id, l + (count[l] > 1 ? ' ' + count[l] : ''), t.origin || (t.label !== t.lang ? t.label : '')];
              }),
          ]
        : c.audio.map((t) => [t.id, language(t.lang), t.title !== t.lang ? t.title : '']);
    text('chooseTitle', kind === 'subs' ? 'Subtitles' : 'Audio');
    $('options').replaceChildren(
      ...rows.map(([id, name, note]) => {
        const b = el('button', [name, el('span', note)], {
          className: 'opt',
          onclick: () => {
            control({ do: kind, value: id || null });
            open('');
          },
        });
        b.setAttribute('aria-pressed', (id || null) === (chosen || null));
        return b;
      }),
    );
  }
  let asked = false,
    version = '';
  function update() {
    const u = s.update,
      busy = s.updating !== null;
    if (version && version !== s.version) return location.reload(); // this window belongs to the version before
    version = s.version;
    text('version', 'Version ' + s.version);
    $('updateOpen').hidden = $('dot').hidden = $('dot2').hidden = $('news').hidden = !u;
    $('gear').title = u ? 'Settings. An update is ready' : 'Settings';
    if (u) {
      text('looked', 'Version ' + u.version + ' is ready');
      text('newsTitle', 'New in version ' + u.version);
      text('newsText', u.notes);
    }
    const plays = !!s.now && s.now.state !== 'stopped'; // then only the dot
    if (!u) return sheet === 'update' && open('');
    text('updateTitle', busy ? 'Updating to version ' + u.version : 'An update is ready: version ' + u.version);
    text('updateNotes', u.notes);
    $('updateIgnore').disabled = $('updateNo').disabled = $('updateYes').disabled = busy;
    text(
      'updateYes',
      !busy ? (plays ? 'Stop the video and update' : 'Yes') : s.updating < 1 ? Math.round(s.updating * 100) + '%' : 'Restarting…',
    );
    if (!asked && !u.ignored && !plays && !sheet) {
      asked = true;
      open('update');
    }
  }
  function settings() {
    if (sheet === 'qr' && s.phones.length > before && !$('qrCode').hidden) {
      $('qrCode').hidden = true;
      text('qrTitle', 'Your phone is connected');
      text('qrText', 'Tip: add the page to the phone’s home screen, so it opens like an app. It stays connected.');
    }
    if (sheet !== 'settings') return;
    if (changed('phones', s.phones))
      $('phones').replaceChildren(
        ...(s.phones.length
          ? s.phones.map((p) =>
              el(
                'div',
                [
                  el('div', [p.name, el('span', 'Can control the video')]),
                  el('button', 'Remove', {
                    className: 'b',
                    onclick: (e) => {
                      e.target.disabled = true;
                      post('manage', { do: 'remove_phone', id: p.id }).catch((x) => say(x.message));
                    },
                  }),
                ],
                { className: 'tv' },
              ),
            )
          : []),
      );
    $('reload').disabled = !(s.now && s.now.reload && s.now.state !== 'loading');
    if (!changed('list', [s.tvs, s.found, coding])) return;
    const busy = async (b, work) => {
      b.disabled = true;
      try {
        await work();
      } catch (e) {
        say(e.message);
      }
      b.disabled = false;
    };
    const pair = (id, name) => async (e) =>
      busy(e.target, async () => {
        say('Look at ' + name + ' for a code…');
        try {
          await post('manage', { do: 'pair', identifier: id });
          coding = { id, name };
          say('');
        } catch (x) {
          say(name + ' is added, but pairing failed: ' + x.message + '. It still works if you open VLC on it first.');
        }
        drawn.list = '';
        settings();
        const i = $('list').querySelector('input');
        if (i) i.focus();
      });
    const added = s.tvs.map((t) => {
      const f = s.found.find((x) => x.added && x.name && t.name.startsWith(x.name));
      return el(
        'div',
        [
          el('div', [t.name, el('span', VLC[t.vlc] + (t.paired ? '' : '. Not paired, so open VLC on it yourself'))]),
          ...(!t.paired && f ? [el('button', 'Pair', { className: 'b main', onclick: pair(f.identifier, t.name) })] : []),
          el('button', 'Remove', { className: 'b', onclick: (e) => busy(e.target, () => post('manage', { do: 'remove', id: t.id })) }),
        ],
        { className: 'tv' },
      );
    });
    const found = s.found
      .filter((f) => !f.added)
      .map((f) =>
        el(
          'div',
          [
            el('div', [f.name, el('span', 'Not added yet, tvOS ' + f.version)]),
            el('button', 'Add', { className: 'b main', onclick: pair(f.identifier, f.name) }),
          ],
          { className: 'tv' },
        ),
      );
    const code = [];
    if (coding) {
      const input = el('input', '', { inputMode: 'numeric', maxLength: 4, autocomplete: 'off' });
      input.setAttribute('aria-label', 'Code on the TV');
      const form = el(
        'form',
        [
          input,
          el('button', 'Pair', { className: 'b main' }),
          el('button', 'No code', {
            className: 'b',
            type: 'button',
            onclick: () => {
              const name = coding.name;
              coding = null;
              post('manage', { do: 'cancel' }).catch(() => {});
              say(name + ' is added without pairing. Open VLC on it before you play something.');
              drawn.list = '';
              settings();
            },
          }),
        ],
        { className: 'code' },
      );
      form.onsubmit = async (e) => {
        e.preventDefault();
        try {
          await post('manage', { do: 'code', code: input.value.trim() });
          say(coding.name + ' is paired.');
        } catch (x) {
          say('Pairing failed: ' + x.message + '. Try again, or open VLC on the TV yourself.');
        }
        coding = null;
        drawn.list = '';
        settings();
      };
      code.push(el('p', 'Type the code that ' + coding.name + ' shows.'), form);
    }
    $('list').replaceChildren(...code, ...added, ...found);
  }
  let logs = 0;
  async function log() {
    try {
      const lines = (await fetch('status').then((r) => r.json())).log.join('\n');
      if ($('log').textContent !== lines) {
        $('log').textContent = lines;
        $('log').scrollTop = 1e6;
      }
    } catch {
      /* the app is closed */
    }
  }
  function open(name) {
    if (sheet === name) return;
    if (!sheet) opener = document.activeElement;
    const sheetWas = sheet;
    sheet = name;
    clearInterval(logs);
    $('choose').hidden = name !== 'choose';
    $('settings').hidden = name !== 'settings';
    $('update').hidden = name !== 'update';
    if (sheetWas === 'qr') post('manage', { do: 'cancel_invite' }).catch(() => {});
    $('qr').hidden = name !== 'qr';
    $('shade').hidden = !name;
    if (name === 'choose') {
      drawn.options = '';
      options();
    }
    if (name === 'settings') {
      drawn.list = '';
      settings();
      log();
      logs = setInterval(log, 1000);
    }
    if (name)
      $(name)
        .querySelector(name === 'update' ? '#updateYes' : '.close')
        .focus();
    else if (opener) opener.focus();
  }
  const TABS = ['tvs', 'phones', 'updates', 'help'];
  function tab(name) {
    for (const t of TABS) {
      $('page-' + t).hidden = t !== name;
      $('tab-' + t).setAttribute('aria-selected', t === name);
      $('tab-' + t).tabIndex = t === name ? 0 : -1;
    }
  }
  async function scan() {
    open('settings');
    tab('tvs');
    $('scan').disabled = true;
    say('Searching…');
    try {
      const r = await post('manage', { do: 'scan' });
      say(r.count ? '' : 'No Apple TV found. Is it switched on, and on the same network as this PC?');
    } catch (e) {
      say(e.message);
    }
    $('scan').disabled = false;
  }

  // -- buttons and keys ---------------------------------------------------------
  const jump = (by) => () => {
    if (s.now) {
      s.now.time = Math.max(0, Math.min(s.now.duration || Infinity, place() + by));
      got = performance.now();
      tick();
      control({ do: 'skip', by });
    }
  };
  const act = {
    toggle: () => control({ do: s.now.state === 'paused' || s.now.state === 'stopped' ? 'play' : 'pause' }),
    back: jump(-30000),
    fwd: jump(30000),
  };
  for (const [id, f] of Object.entries(act)) $(id).onclick = f;
  $('stop').onclick = () => control({ do: 'stop' });
  $('skip').onclick = $('next').onclick = () => control({ do: 'next' });
  $('reload').onclick = () => {
    control({ do: 'reload' });
    open('');
  };
  $('bar').oninput = () => {
    dragging = true;
    $('tip').hidden = false;
    bar(Number($('bar').value));
  };
  $('bar').onchange = () => {
    const to = Number($('bar').value);
    dragging = false;
    $('tip').hidden = true;
    s.now.time = to;
    got = performance.now();
    control({ do: 'seek', to });
  };
  $('subs').onclick = () => {
    kind = 'subs';
    open('choose');
  };
  $('audio').onclick = () => {
    kind = 'audio';
    open('choose');
  };
  const shift = (by) => () => {
    const c = s.now && s.now.choices;
    if (c) {
      c.delay += by;
      options();
      control({ do: 'delay', value: c.delay });
    }
  };
  $('earlier').onclick = shift(-500);
  $('later').onclick = shift(500);
  const full = () =>
    (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen()).catch(() => {});
  $('full').onclick = full;
  document.addEventListener('fullscreenchange', () => {
    const on = !!document.fullscreenElement;
    $('full').innerHTML = on ? ICONS.leaveFullScreen : ICONS.fullScreen;
    $('full').title = on ? 'Leave full screen (F)' : 'Full screen (F)';
    $('full').setAttribute('aria-label', on ? 'Leave full screen' : 'Full screen');
  });
  // The app opens again the way it was left.
  let sized = 0;
  if (!PHONE)
    addEventListener('resize', () => {
      clearTimeout(sized);
      sized = setTimeout(() => {
        if (document.fullscreenElement || innerHeight >= screen.height) return;
        post('manage', {
          do: 'resize',
          width: outerWidth,
          height: outerHeight,
          big: outerWidth >= screen.availWidth && outerHeight >= screen.availHeight,
        }).catch(() => {});
      }, 600);
    });
  TABS.forEach((t, i) => {
    $('tab-' + t).onclick = () => tab(t);
    $('tab-' + t).onkeydown = (e) => {
      const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (by) {
        const to = TABS[(i + by + TABS.length) % TABS.length];
        tab(to);
        $('tab-' + to).focus();
      }
    };
  });
  tab('tvs');
  $('look').onclick = async () => {
    $('look').disabled = true;
    text('looked', 'Looking…');
    try {
      text('looked', (await post('manage', { do: 'look' })).text);
    } catch (e) {
      text('looked', e.message);
    }
    $('look').disabled = false;
  };
  $('gear').onclick = () => {
    if (s && s.update) tab('updates');
    open('settings');
  };
  $('shade').onclick = () => {
    if (!s || s.updating === null) open('');
  };
  document.querySelectorAll('.close').forEach((b) => {
    b.onclick = () => open('');
  });
  $('updateOpen').onclick = () => {
    asked = true;
    open('update');
  };
  $('updateNo').onclick = () => open('');
  $('updateIgnore').onclick = () => {
    post('manage', { do: 'ignore_update' }).catch((e) => say(e.message));
    open('');
  };
  $('updateYes').onclick = () => {
    text('updateError', '');
    post('manage', { do: 'update', stop: true }).catch((e) => {
      if (s) text('updateError', 'The update did not work: ' + e.message);
    });
  };
  let before = 0;
  $('invite').onclick = async () => {
    try {
      const q = await post('manage', { do: 'invite' });
      $('qrCode').innerHTML = q.svg;
      $('qrCode').firstChild.setAttribute('role', 'img');
      $('qrCode').firstChild.setAttribute('aria-label', 'QR code');
      before = s.phones.length;
      $('qrCode').hidden = false;
      text('qrTitle', 'Connect a phone');
      text('qrText', 'Scan this with the phone’s camera, on the same Wi-Fi as this PC. The code works once, for 10 minutes.');
      open('qr');
    } catch (e) {
      say(e.message);
    }
  };
  $('scan').onclick = scan;
  $('copy').onclick = () =>
    navigator.clipboard.writeText($('log').textContent).then(() => {
      text('copy', 'Copied');
      setTimeout(() => text('copy', 'Copy text'), 1500);
    });
  // The one button of the message
  const go = (b, words) => async () => {
    const what = s.message.do;
    if (what === 'scan') return scan();
    b.disabled = true;
    try {
      await (what === 'play' ? control({ do: 'play' }) : post('manage', { do: what }));
    } catch (e) {
      text(words, e.message);
    }
    b.disabled = false;
  };
  $('main').onclick = go($('main'), 'more');
  $('problemDo').onclick = go($('problemDo'), 'problemText');
  $('picture').onload = () => {
    $('picture').hidden = false;
    $('scene').hidden = true;
  };
  $('picture').onerror = () => {
    $('picture').hidden = true;
    $('scene').hidden = false;
  };
  const KEYS = { ' ': 'toggle', ArrowLeft: 'back', ArrowRight: 'fwd' };
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') return sheet === 'update' && s && s.updating !== null ? undefined : open('');
    if ((e.key === 'f' || e.key === 'F') && !PHONE && !sheet && !e.ctrlKey && !e.altKey && !e.metaKey) return full();
    if (!s || !s.now || sheet || e.ctrlKey || e.altKey || e.metaKey || !KEYS[e.key]) return;
    e.preventDefault();
    if (!$(KEYS[e.key]).disabled && !(e.key === ' ' && e.repeat)) act[KEYS[e.key]]();
  });
  document.addEventListener('keyup', (e) => {
    if (e.key === ' ' && s && s.now && !sheet) e.preventDefault();
  }); // or a focused button reacts twice

  let link = null; // the app also uses this connection to see that its window is open
  const lost = () => {
    $('playing').hidden = true;
    $('playing').style.display = 'none';
    $('ready').hidden = false;
    $('main').hidden = true;
  };
  const heard = (e) => {
    s = JSON.parse(e.data);
    got = performance.now();
    update();
    if (!dragging) draw();
  };
  let restarting = false,
    again = 0;
  const failed = async () => {
    if (s) {
      restarting = s.updating !== null;
      s = null;
      drawn = {};
      open('');
    }
    lost();
    if (!PHONE) {
      text('big', restarting ? 'Starting the new version…' : 'The app has stopped');
      text('more', restarting ? 'This can take a few seconds.' : 'Close this window and start it again.');
      return;
    }
    text('big', 'Connecting…');
    text('more', 'Open the app on the PC, and use the same Wi-Fi.');
    const answer = await fetch(location.href, { cache: 'no-store' }).then(
      (r) => r.status,
      () => 0,
    );
    if (answer === 403) {
      link.close();
      text('big', 'This phone isn’t connected');
      text('more', 'In the app on the PC, press Connect a phone and scan the code.');
      return;
    }
    clearTimeout(again);
    again = setTimeout(connect, 2000);
  };
  function connect() {
    if (link) link.close();
    link = new EventSource('window');
    link.onmessage = heard;
    link.onerror = failed;
  }
  connect();
  // A phone cuts the connection when its screen goes off.
  if (PHONE)
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) connect();
    });
  setInterval(tick, 250);
}
