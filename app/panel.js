// Our controls inside Stremio's own page: the switch at the top right of every page, and the screen in the player while the
// video is on a TV. page.py puts icons.js in front of this. It only adds layers of its own and never changes one of Stremio.
// What it shows comes from Manager.panel, and it may only send what is in SAYS in follow.py.
if (window === window.top && window.__tv && !window.__panel) {
  const tv = window.__tv;
  let data = null,
    drawn = '';
  const say = (message) => {
    try {
      window.tvSend(JSON.stringify(message));
    } catch {
      /* the app is closed */
    }
  };
  const el = (tag, name, content) => {
    const e = document.createElement(tag);
    if (name) e.className = name;
    if (content) e.append(...[].concat(content));
    return e;
  };
  const button = (name, content, press) => {
    const b = el('button', name, content);
    b.type = 'button';
    b.onclick = press;
    return b;
  };
  const drawing = (name) => {
    const e = el('span', 'icon');
    e.innerHTML = ICONS[name]; // our own drawings, never something from outside
    return e;
  };

  // A layer in Stremio's page with styles of its own
  const layer = (id, place, style) => {
    const host = el('div');
    host.id = id;
    host.style.cssText = 'all: initial; ' + place; // written here, because Stremio's own rules for a div would win from :host
    const root = host.attachShadow({ mode: 'open' });
    root.append(el('style', '', BASE + style));
    // The keyboard stays with Stremio, so that space and the arrows keep working after a click here.
    host.addEventListener('mousedown', (e) => e.preventDefault());
    for (const kind of ['click', 'dblclick', 'contextmenu']) host.addEventListener(kind, (e) => e.stopPropagation());
    host.addEventListener('keydown', (e) => (e.key === ' ' || e.key === 'Enter') && e.stopPropagation());
    return { host, root };
  };
  const BASE = `
    .switch, .menu, .what { font-family: PlusJakartaSans, 'Segoe UI', sans-serif; color: var(--foreground-color-primary, #ffffffe6); }
    * { box-sizing: border-box; min-width: 0; margin: 0; }
    [hidden] { display: none !important; }
    button { font: inherit; color: inherit; border: 0; background: none; cursor: pointer; text-align: left; }
    :focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
    svg { display: block; width: 100%; height: 100%; fill: none; stroke: currentColor; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round; }
    .icon { flex: none; width: 22px; height: 22px; }
    .main { padding: 10px 18px; border-radius: 24px; font-weight: 600; background: var(--accent-background-color, var(--accent-color, #7b5bf5)); color: var(--accent-foreground-color, #fff); }
  `;

  // -- the switch ---------------------------------------------------------------
  const corner = layer(
    'appletv-switch',
    'position: fixed; z-index: 1; transition: opacity .2s',
    `
    .switch { position: relative; display: flex; align-items: center; gap: 10px; height: 44px; max-width: 260px; padding: 0 16px; border-radius: 22px; font-size: 15px; font-weight: 600; background: var(--overlay-background-color, #ffffff0d); }
    .switch:hover, .switch[aria-expanded=true] { background: var(--modal-background-color, #1a173e); }
    .switch.on { background: var(--accent-background-color, var(--accent-color, #7b5bf5)); color: var(--accent-foreground-color, #fff); }
    .switch.small { padding: 0 11px; } .switch.small b { display: none; }
    b { font-weight: inherit; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .dot { position: absolute; top: 2px; right: 4px; width: 11px; height: 11px; border-radius: 50%; background: var(--warning-color, #ffad6c); }
    .menu { position: absolute; top: 52px; right: 0; width: 290px; max-height: calc(100vh - 150px); overflow: auto; padding: 8px; border-radius: 14px; background: var(--modal-background-color, #1a173e); box-shadow: 0 12px 40px #000a; font-size: 15px; }
    .menu > button { display: flex; align-items: center; gap: 12px; width: 100%; padding: 12px; border-radius: 10px; }
    .menu > button:hover { background: #ffffff14; }
    .menu > button b { flex: 1; font-weight: 500; }
    .menu > button[aria-checked=true] b { font-weight: 700; }
    .menu hr { border: 0; border-top: 1px solid #ffffff1f; margin: 8px; }
    .line { padding: 12px; } .line p { margin: 4px 0 12px; color: var(--foreground-color-secondary, #ffffff99); font-size: 14px; line-height: 1.4; }
    .hint { color: var(--foreground-color-secondary, #ffffff99); font-size: 14px; line-height: 1.4; }
    .menu .mark { width: 10px; height: 10px; flex: none; border-radius: 50%; border: 2px solid currentColor; opacity: .5; }
    .menu [aria-checked=true] .mark { background: var(--accent-background-color, var(--accent-color, #7b5bf5)); border-color: transparent; opacity: 1; }
    .menu .mark.new { background: var(--warning-color, #ffad6c); border-color: transparent; opacity: 1; }
  `,
  );
  const label = el('b'),
    dot = el('i', 'dot'),
    menu = el('div', 'menu');
  const open = (on) => {
    menu.hidden = !on;
    main.setAttribute('aria-expanded', on);
  };
  const kind = drawing('tv');
  const main = button('switch', [kind, label, dot], () => open(menu.hidden));
  main.setAttribute('aria-haspopup', 'menu');
  menu.setAttribute('role', 'menu');
  open(false);
  corner.root.append(main, menu);
  addEventListener('mousedown', (e) => !menu.hidden && !e.composedPath().includes(corner.host) && open(false), true);
  addEventListener(
    'keydown',
    (e) => {
      if (e.key !== 'Escape' || menu.hidden) return;
      e.stopImmediatePropagation(); // or Stremio leaves the player
      e.preventDefault();
      open(false);
    },
    true,
  );

  const fix = (message) => button('main', message.button, () => { say({ type: 'fix', do: message.do }); open(false); });
  function drawSwitch() {
    const chosen = data.tvs.find((t) => t.id === data.target),
      m = data.message,
      name = chosen ? chosen.name : 'This PC';
    label.textContent = name;
    kind.innerHTML = ICONS[chosen && chosen.kind === 'phone' ? 'phone' : 'tv'];
    main.title = 'Play on: ' + name;
    main.classList.toggle('on', !!chosen);
    dot.hidden = !m.problem && !data.update;
    const row = (mark, words, message) => {
      const b = button('', [mark, el('b', '', words)], () => {
        say(message);
        open(false);
        main.blur();
      });
      b.setAttribute('role', 'menuitem');
      return b;
    };
    const place = (id, words, phone) => {
      const b = row(el('i', 'mark'), words, { type: 'choose', tv: id });
      if (phone) b.append(drawing('phone'));
      b.setAttribute('role', 'menuitemradio');
      b.setAttribute('aria-checked', id === data.target);
      return b;
    };
    // After a start no phone can connect until someone wants one, because the app isn't on the network yet.
    const phones = () => {
      if (data.phones === 'wait') return [el('p', 'line hint', 'Open the page on your phone. Then it shows up here.')];
      if (data.phones !== 'ask') return [];
      const b = row(drawing('phone'), 'Watch on a phone', { type: 'phones' });
      b.onclick = () => say({ type: 'phones' }); // the menu stays open, because it says what to do next
      return [b];
    };
    const line = m.button || m.problem ? [el('div', 'line', [el('strong', '', m.title), el('p', '', m.text), ...(m.button ? [fix(m)] : [])]), el('hr')] : [];
    menu.replaceChildren(
      ...line,
      place('pc', 'This PC'),
      ...data.tvs.map((t) => place(t.id, t.name, t.kind === 'phone')),
      ...phones(),
      el('hr'),
      ...(data.again ? [row(drawing('forward'), 'No picture? Start again', { type: 'again' })] : []),
      row(data.update ? el('i', 'mark new') : drawing('settings'), data.update ? 'Apple TV settings: update ready' : 'Apple TV settings', { type: 'settings' }),
    );
  }

  // -- the player ---------------------------------------------------------------
  const screen = layer(
    'appletv-screen',
    'position: absolute; inset: 0; z-index: 0; overflow: hidden; pointer-events: none; background: #000',
    `
    img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; opacity: .45; }
    .shade { position: absolute; inset: 0; background: linear-gradient(0deg, #000d 8%, #0004 55%, #0009); }
    .what { position: absolute; left: 5vw; right: 5vw; bottom: 150px; max-width: 900px; text-shadow: 0 1px 12px #000a; }
    .live { font-size: 17px; font-weight: 600; color: var(--accent-background-color, #b6a4fb); }
    h1 { margin: 8px 0 0; font-size: clamp(30px, 4.2vw, 64px); font-weight: 700; line-height: 1.12; letter-spacing: -.01em; overflow-wrap: anywhere; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; padding-bottom: .14em; }
    .episode { margin-top: 8px; font-size: 19px; opacity: .85; }
    .problem { margin-top: 14px; font-size: 17px; line-height: 1.4; }
    .keys { display: flex; gap: 12px; margin-top: 22px; transition: opacity .2s; }
    .keys button { display: flex; align-items: center; gap: 10px; height: 48px; padding: 0 20px 0 16px; border-radius: 24px; font-size: 16px; font-weight: 600; background: #ffffff24; pointer-events: auto; }
    .keys button.main { background: var(--accent-background-color, var(--accent-color, #7b5bf5)); }
    .keys button:hover { background: #ffffff3d; }
    .keys button.main:hover { filter: brightness(1.1); background: var(--accent-background-color, var(--accent-color, #7b5bf5)); }
    .keys.away { opacity: 0; } .keys.away button { pointer-events: none; }
  `,
  );
  const picture = el('img'),
    live = el('p', 'live'),
    title = el('h1'),
    episode = el('p', 'episode'),
    problem = el('p', 'problem'),
    keys = el('div', 'keys');
  picture.alt = '';
  picture.onload = () => (picture.hidden = false);
  picture.onerror = () => (picture.hidden = true);
  live.setAttribute('role', 'status');
  screen.root.append(picture, el('div', 'shade'), el('div', 'what', [live, title, episode, problem, keys]));
  const skip = (by) => () => say({ type: 'skip', by });

  function drawScreen() {
    const v = data.video,
      m = data.message;
    live.textContent = m.title;
    title.textContent = v.name || '';
    episode.textContent = [numberOf(v), v.episodeTitle].filter(Boolean).join(': ');
    problem.textContent = m.text;
    problem.hidden = !m.text;
    const link = /^https?:/i.test(v.background || '') ? v.background : '';
    if (picture.getAttribute('src') !== link) {
      picture.hidden = true;
      if (link) picture.src = link;
      else picture.removeAttribute('src');
    }
    keys.replaceChildren(
      ...(m.button
        ? [fix(m)]
        : [button('', [drawing('back'), '30 seconds back'], skip(-30000)), button('', [drawing('forward'), '30 seconds forward'], skip(30000))]),
    );
  }

  // -- where they go --------------------------------------------------------------
  const alive = () => data && Date.now() - tv.beat < 8000; // the app can be gone without saying so
  const inPlayer = () => location.hash.startsWith('#/player') && document.querySelector('[class*="player-container"]');

  function place() {
    const player = inPlayer();
    // Class names end in something random, so only their beginning is used.
    const bars = player && player.querySelector('[class*="nav-bar-layer"]');
    const away = !!bars && (/overlayHidden/.test(player.className) || getComputedStyle(bars).opacity < 0.5);
    corner.host.style.display = alive() ? '' : 'none';
    corner.host.style.opacity = away && menu.hidden ? '0' : '1';
    corner.host.style.pointerEvents = away && menu.hidden ? 'none' : '';
    keys.classList.toggle('away', away && !(data && data.message.button));
    // Inside the player: outside it, Stremio thinks that the mouse left and hides its bars, and this switch with them.
    const home = player || document.body;
    if (home && corner.host.parentNode !== home) home.append(corner.host);

    const shows = player && alive() && data.video;
    if (!shows) screen.host.remove();
    else if (screen.host.parentNode !== player) {
      const video = [...player.children].find((e) => /video-layer/.test(e.className));
      player.insertBefore(screen.host, video ? video.nextSibling : player.firstChild); // under the bars and menus
    }

    // Left of the buttons at the end of Stremio's bar. Their number differs from page to page.
    const bar = [...document.querySelectorAll('nav')].map((e) => [e, e.getBoundingClientRect()]).find(([, r]) => r.width > innerWidth / 2 && r.height);
    let right = 24,
      middle = 44,
      room = 400;
    if (bar) {
      const parts = [...bar[0].querySelectorAll('[class*="button-container"], input')].map((e) => e.getBoundingClientRect()).filter((r) => r.width);
      const end = parts.filter((r) => r.left > innerWidth * 0.75),
        rest = parts.filter((r) => r.left <= innerWidth * 0.75);
      const left = Math.min(innerWidth - 16, ...end.map((r) => r.left));
      right = innerWidth - left + 8;
      middle = end.length ? end[0].top + end[0].height / 2 : bar[1].top + bar[1].height / 2;
      room = left - Math.max(0, ...rest.map((r) => r.right));
    }
    main.classList.toggle('small', room < 230);
    Object.assign(corner.host.style, { right: right + 'px', top: middle - 22 + 'px' });
  }
  const safely = (work) => {
    try {
      work();
      return true;
    } catch {
      return false; // whatever goes wrong here, the video goes on
    }
  };
  setInterval(() => safely(place), 150);
  addEventListener('hashchange', () => safely(place));
  addEventListener('resize', () => safely(place));

  window.__panel = {
    /** Shows this, or nothing at all. Returns whether there was a place for it. */
    show(next) {
      return safely(() => {
        data = next;
        const now = JSON.stringify(next);
        if (data && now !== drawn) {
          drawSwitch();
          if (data.video) drawScreen();
          drawn = now;
        }
        place();
        if (data && !main.getBoundingClientRect().width) throw new Error('no place');
      });
    },
  };
}
