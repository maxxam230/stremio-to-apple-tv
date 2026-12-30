// The page of a phone: what plays, and the buttons for it. The film itself, when this phone plays it, is in watch.js.
{
  const clock = (ms) => {
    const t = Math.max(0, Math.floor(ms / 1000)),
      h = Math.floor(t / 3600),
      m = Math.floor(t / 60) % 60,
      x = String(t % 60).padStart(2, '0');
    return h ? h + ':' + String(m).padStart(2, '0') + ':' + x : m + ':' + x;
  };
  const web = (value) => (/^https?:|^picture\//i.test(value || '') ? value : '');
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
  $('back').innerHTML = ICONS.back + '<small>30</small>';
  $('fwd').innerHTML = ICONS.forward + '<small>30</small>';
  $('stop').innerHTML = ICONS.stop;
  $('skip').innerHTML = ICONS.next;
  document.querySelector('#subs .ic').innerHTML = ICONS.subtitles;
  document.querySelector('#audio .ic').innerHTML = ICONS.audio;
  document.querySelector('#quality .ic').innerHTML = ICONS.picture;
  document.querySelector('.go').innerHTML = $('tap').firstElementChild.innerHTML = ICONS.play;

  let s = null,
    got = 0,
    dragging = false;
  const control = (body) => {
    if (body.do === 'play' && watch.is()) watch.unlock(false); // the browser may have waited for a tap
    return send(body);
  };
  const send = (body) =>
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
  watch.use(send);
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
  const place = () => {
    const n = s.now;
    return Math.min(n.duration || Infinity, n.time + (n.state === 'playing' ? performance.now() - got : 0));
  };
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
    drawTvs(s, (id) => {
      const picked = s.tvs.length ? [...s.tvs.map((t) => t.id), 'pc'].indexOf(id) : -1;
      [...$('tvs').children].forEach((b, i) => b.setAttribute('aria-pressed', i === picked)); // at once, the PC follows in a moment
      if (id === s.own) watch.unlock(!!n && n.state !== 'stopped'); // now, because the browser only allows this during a tap
      post('target', { id }).catch((e) => {
        drawn.tvs = ''; // it wasn't picked after all
        flash(e.message);
        if (s) draw();
      });
    });
    $('tvs').hidden = !s.tvs.length;
    $('playing').hidden = !n;
    $('playing').style.display = n ? 'contents' : 'none';
    $('ready').hidden = !!n;
    const art = n ? web(info.background) || web(info.poster) : '',
      here = watch.is();
    $('film').hidden = $('tools').hidden = !watch.visible();
    $('quality').hidden = !here;
    if (here && changed('name', [info.name, info.season, info.episode, art])) watch.name(info, art);
    text('qualityName', watch.best ? 'Best' : 'Smooth');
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
      if (sheet) openSheet('');
      return;
    }
    const c = n.choices,
      loading = n.state === 'loading',
      stopped = n.state === 'stopped';
    text('live', flashed || m.title);
    $('busy').hidden = !loading;
    const title = info.name || (n.tv === 'pc' ? 'A film on the PC' : 'A video in VLC');
    text('title', title);
    text('episode', [numberOf(info), info.episodeTitle].filter(Boolean).join(': '));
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
    $('stop').disabled = stopped || n.tv === 'pc'; // on the PC, closing the player is up to whoever sits there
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
    if (sheet) options();
    tick();
  }

  // -- the panels -------------------------------------------------------------
  let kind = 'subs';
  function options() {
    const c = s.now && s.now.choices;
    if (!c || (kind === 'picture' && !watch.is())) return openSheet('');
    const chosen = kind === 'subs' ? c.sub : kind === 'picture' ? (watch.best ? 'best' : 'smooth') : c.track;
    text('delay', (c.delay > 0 ? '+' : '') + (c.delay / 1000).toFixed(1) + ' s');
    $('sync').hidden = kind !== 'subs' || !c.sub;
    $('size').hidden = $('sync').hidden || !watch.is();
    document.querySelectorAll('#size button').forEach((b) => b.setAttribute('aria-pressed', b.value === watch.size()));
    if (!changed('options', [kind, chosen, c.subs, c.audio])) return;
    const count = {},
      own = navigator.language.slice(0, 2),
      first = (t) => {
        const l = language(t.lang);
        return l === language(own) ? 0 : l === language('en') ? 1 : 2;
      };
    const rows =
      kind === 'picture'
        ? [
            ['smooth', 'Smooth', 'At most 1080p when the PC has to convert it'],
            ['best', 'Best', 'Full quality, which can be hard work for the PC'],
          ]
        : kind === 'subs'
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
    text('chooseTitle', { subs: 'Subtitles', audio: 'Audio', picture: 'Picture' }[kind]);
    $('options').replaceChildren(
      ...rows.map(([id, name, note]) => {
        const b = el('button', [name, el('span', note)], {
          className: 'opt',
          onclick: () => {
            if (kind === 'picture') watch.picture(id === 'best');
            else control({ do: kind, value: id || null });
            openSheet('');
          },
        });
        b.setAttribute('aria-pressed', (id || null) === (chosen || null));
        return b;
      }),
    );
  }
  function choose(what) {
    kind = what;
    openSheet('choose');
    drawn.options = '';
    options();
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
  $('subs').onclick = () => choose('subs');
  $('audio').onclick = () => choose('audio');
  $('quality').onclick = () => choose('picture');
  document.querySelectorAll('#size button').forEach((b) => {
    b.onclick = () => {
      watch.size(b.value);
      options();
    };
  });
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
  $('shade').onclick = () => openSheet('');
  document.querySelectorAll('.close').forEach((b) => {
    b.onclick = () => openSheet('');
  });
  // The one button of the message. A phone only gets the one that plays again.
  $('main').onclick = $('problemDo').onclick = () => control({ do: 'play' });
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
    if (e.key === 'Escape') return openSheet('');
    if (!s || !s.now || sheet || e.ctrlKey || e.altKey || e.metaKey || !KEYS[e.key]) return;
    e.preventDefault();
    if (!$(KEYS[e.key]).disabled && !(e.key === ' ' && e.repeat)) act[KEYS[e.key]]();
  });
  document.addEventListener('keyup', (e) => {
    if (e.key === ' ' && s && s.now && !sheet) e.preventDefault();
  }); // or a focused button reacts twice

  let version = '',
    again = 0;
  const start = () => connect(heard, failed, watch.page);
  // When the film moves to another screen, the page gets another shape. Its parts slide to their new place.
  const PARTS = ['.what', '.bar', '.keys', '.pick', '.next'];
  function smoothly(change) {
    const app = document.querySelector('.app'),
      parts = PARTS.map((name) => document.querySelector(name)),
      tops = () => parts.map((e) => (e.offsetParent ? e.getBoundingClientRect().top : null)),
      shape = () => app.className.includes('watching'),
      before = tops(),
      was = shape();
    change();
    if (was === shape() || app.classList.contains('full') || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const after = tops(),
      how = { duration: 280, easing: 'cubic-bezier(.2, .8, .2, 1)' };
    parts.forEach((e, i) => {
      if (before[i] !== null && after[i] !== null) e.animate([{ transform: `translateY(${before[i] - after[i]}px)` }, { transform: 'none' }], how);
    });
    (was ? $('art') : $('film')).animate([{ opacity: 0 }, { opacity: 1 }], how);
  }
  // Between two screens there is no film for a moment. Keep showing it, or the page would be empty in between.
  let moved = 0,
    held = 0;
  function between(status) {
    clearTimeout(held);
    if (!s) return status;
    if (s.target !== status.target) moved = Date.now();
    const rest = moved + 2500 - Date.now();
    if (status.now || !s.now || rest <= 0) return status;
    held = setTimeout(() => s && heard(status), rest); // the PC only says something when it changes
    return { ...status, now: { ...s.now, tv: status.target, state: 'loading', time: s.now.state === 'loading' ? s.now.time : place() } };
  }
  const heard = (status) => {
    if (version && version !== status.version) return location.reload(); // this page belongs to the version before
    version = status.version;
    s = between(status);
    got = performance.now();
    smoothly(() => {
      watch.follow(s.task);
      if (!dragging) draw();
    });
  };
  const failed = async () => {
    if (s) {
      s = null;
      drawn = {};
      openSheet('');
    }
    $('playing').hidden = true;
    $('playing').style.display = 'none';
    $('ready').hidden = false;
    $('main').hidden = true;
    text('big', 'Connecting…');
    text('more', 'Open Stremio on the PC, and use the same Wi-Fi.');
    const answer = await fetch(location.href, { cache: 'no-store' }).then(
      (r) => r.status,
      () => 0,
    );
    if (answer === 403) {
      link.close();
      text('big', 'This phone isn’t connected');
      text('more', 'In Apple TV settings on the PC, press Connect a phone and scan the code.');
      return;
    }
    clearTimeout(again);
    again = setTimeout(start, 2000);
  };
  start();
  // A phone cuts the connection when its screen goes off.
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) start();
  });
  setInterval(tick, 250);
}
