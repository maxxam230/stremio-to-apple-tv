// The window on this PC: Apple TVs, phones, how the connections are doing, updates and help. What plays is shown in Stremio itself.
{
  let s = null,
    coding = null,
    renaming = '',
    message = '';
  const manage = (body) => post('manage', body);
  const control = (body) => post('controls/do', { ...body, tv: s && s.now && s.now.tv }).catch((e) => text('more', e.message));
  const say = (value) => {
    message = value;
    text('message', value);
  };

  function draw() {
    const m = s.message,
      n = s.now,
      cast = n && !n.ours && n.state !== 'stopped';
    text('big', m.title);
    text('more', m.text);
    text('main', m.button);
    $('main').hidden = !m.button;
    $('now').classList.toggle('problem', m.problem);
    // Only a video from the cast button can't be stopped in Stremio's player.
    $('cast').hidden = !cast;
    if (cast) {
      text('castTitle', n.info.name || 'A video in VLC');
      text('toggle', n.state === 'paused' ? 'Play' : 'Pause');
    }
    // The switch is in Stremio, unless there is no place for it.
    $('where').hidden = s.panel || !s.tvs.length;
    if (!s.panel) drawTvs(s, (id) => manage({ do: 'target', id }).catch((e) => text('more', e.message)));
    $('reload').disabled = !(n && n.reload && n.state !== 'loading');
    $('console').setAttribute('aria-checked', s.console);
    $('iconRow').hidden = s.icon === null;
    $('icon').setAttribute('aria-checked', !!s.icon);
    text(
      'iconText',
      s.icon && s.pinned
        ? 'Stremio on your taskbar opens without the TV button. Unpin it there, and pin it again from the Start menu.'
        : 'The TV button is there each time you open Stremio.',
    );
    drawPhones();
    drawList();
    drawConnections();
  }
  function drawConnections() {
    if ($('page-status').hidden || !changed('connections', s.connections)) return;
    const row = (c) => el('div', [el('i', '', { className: 'light ' + c.state }), el('div', [el('strong', c.name), el('span', c.text)])], { className: 'tv' });
    $('connections').replaceChildren(...s.connections.map(row));
  }

  let asked = false,
    version = '';
  function update() {
    const u = s.update,
      busy = s.updating !== null;
    if (version && version !== s.version) return location.reload(); // this window belongs to the version before
    version = s.version;
    text('version', 'Version ' + s.version);
    $('updateOpen').hidden = $('dot').hidden = $('news').hidden = !u;
    if (u) {
      text('looked', 'Version ' + u.version + ' is ready');
      text('newsTitle', 'New in version ' + u.version);
      text('newsText', u.notes);
    }
    const plays = !!s.now && s.now.state !== 'stopped';
    drawSetup(busy, plays);
    if (!u) return sheet === 'update' && openSheet('');
    text('updateTitle', busy ? 'Updating to version ' + u.version : 'An update is ready: version ' + u.version);
    text('updateNotes', u.notes);
    $('updateIgnore').disabled = $('updateNo').disabled = $('updateYes').disabled = busy;
    text(
      'updateYes',
      !busy ? (plays ? 'Stop the video and update' : 'Yes') : s.updating < 1 ? Math.round(s.updating * 100) + '%' : 'Restarting…',
    );
    if (!asked && !u.ignored && !plays && !sheet) {
      asked = true;
      openSheet('update', '#updateYes');
    }
  }
  // The single .exe offers once to install itself, and says so in the installed app when it can go.
  function drawSetup(busy, plays) {
    $('setupRow').hidden = !s.setup;
    text('old', s.old ? 'You can delete the old app now: ' + s.old : '');
    if (!s.setup) return;
    $('setupNo').disabled = $('setupYes').disabled = busy;
    text('setupYes', !busy ? (plays ? 'Stop the video and install' : 'Yes') : Math.round(s.updating * 100) + '%');
    if (!s.setup.asked && !asked && !plays && !sheet) {
      asked = true;
      openSheet('setup', '#setupYes');
    }
  }
  function drawPhones() {
    if (sheet === 'qr' && s.phones.length > before && !$('qrCode').hidden) {
      $('qrCode').hidden = true;
      text('qrTitle', 'Your phone is connected');
      text('qrText', 'Tip: add the page to the phone’s home screen, so it opens like an app. It stays connected.');
    }
    if (renaming && $('phones').querySelector('form')) return; // someone is typing
    if (!changed('phones', s.phones)) return;
    const redraw = () => {
      $('phones').replaceChildren();
      drawn.phones = '';
      drawPhones();
      const i = $('phones').querySelector('input');
      if (i) i.select();
    };
    const rename = (p) => {
      const input = el('input', '', { value: p.name, maxLength: 30, autocomplete: 'off' });
      input.setAttribute('aria-label', 'Name of this phone');
      const form = el('form', [input, el('button', 'Save', { className: 'b main' })], { className: 'code' });
      form.onsubmit = async (e) => {
        e.preventDefault();
        await manage({ do: 'name_phone', id: p.id, name: input.value }).catch((x) => text('inviteError', x.message));
        renaming = '';
        redraw();
      };
      return form;
    };
    const row = (p) => {
      const remove = async (e) => {
        e.target.disabled = true;
        await manage({ do: 'remove_phone', id: p.id }).catch((x) => text('inviteError', x.message));
      };
      if (renaming === p.id) return rename(p);
      const name = el('div', [el('strong', p.name), el('span', p.here ? 'Connected' : 'Open its page to connect')]);
      const edit = () => {
        renaming = p.id;
        redraw();
      };
      return el('div', [name, el('button', 'Rename', { className: 'b', onclick: edit }), el('button', 'Remove', { className: 'b', onclick: remove })], { className: 'tv' });
    };
    $('phones').replaceChildren(...s.phones.map(row));
  }

  function drawList() {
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
          await manage({ do: 'pair', identifier: id });
          coding = { id, name };
          say('');
        } catch (x) {
          say(name + ' is added, but pairing failed: ' + x.message + '. It still works if you open VLC on it first.');
        }
        drawn.list = '';
        drawList();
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
          el('button', 'Remove', { className: 'b', onclick: (e) => busy(e.target, () => manage({ do: 'remove', id: t.id })) }),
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
              manage({ do: 'cancel' }).catch(() => {});
              say(name + ' is added without pairing. Open VLC on it before you play something.');
              drawn.list = '';
              drawList();
            },
          }),
        ],
        { className: 'code' },
      );
      form.onsubmit = async (e) => {
        e.preventDefault();
        try {
          await manage({ do: 'code', code: input.value.trim() });
          say(coding.name + ' is paired.');
        } catch (x) {
          say('Pairing failed: ' + x.message + '. Try again, or open VLC on the TV yourself.');
        }
        coding = null;
        drawn.list = '';
        drawList();
      };
      code.push(el('p', 'Type the code that ' + coding.name + ' shows.'), form);
    }
    $('list').replaceChildren(...code, ...added, ...found);
  }

  async function log() {
    if ($('page-help').hidden || document.hidden) return;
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
  setInterval(log, 1000);
  const TABS = ['tvs', 'phones', 'status', 'updates', 'help'];
  function tab(name) {
    for (const t of TABS) {
      $('page-' + t).hidden = t !== name;
      $('tab-' + t).setAttribute('aria-selected', t === name);
      $('tab-' + t).tabIndex = t === name ? 0 : -1;
    }
    if (name === 'help') log();
    if (name === 'status' && s) drawConnections();
  }
  async function scan() {
    tab('tvs');
    $('scan').disabled = true;
    say('Searching…');
    try {
      const r = await manage({ do: 'scan' });
      say(r.count ? '' : 'No Apple TV found. Is it switched on, and on the same network as this PC?');
    } catch (e) {
      say(e.message);
    }
    $('scan').disabled = false;
  }

  // -- buttons ----------------------------------------------------------------
  const close = () => {
    if (sheet === 'qr') manage({ do: 'cancel_invite' }).catch(() => {});
    openSheet('');
  };
  $('toggle').onclick = () => control({ do: s.now.state === 'paused' ? 'play' : 'pause' });
  $('stop').onclick = () => control({ do: 'stop' });
  $('reload').onclick = () => control({ do: 'reload' });
  $('console').onclick = () => manage({ do: 'console', on: !s.console }).catch((e) => say(e.message));
  // The app opens again the way it was left.
  let sized = 0;
  addEventListener('resize', () => {
    clearTimeout(sized);
    sized = setTimeout(() => {
      if (innerHeight >= screen.height) return;
      manage({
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
      text('looked', (await manage({ do: 'look' })).text);
    } catch (e) {
      text('looked', e.message);
    }
    $('look').disabled = false;
  };
  $('shade').onclick = () => {
    if (!s || s.updating === null) close();
  };
  document.querySelectorAll('.close').forEach((b) => {
    b.onclick = close;
  });
  $('updateOpen').onclick = () => {
    asked = true;
    openSheet('update', '#updateYes');
  };
  $('updateNo').onclick = close;
  $('updateIgnore').onclick = () => {
    manage({ do: 'ignore_update' }).catch((e) => say(e.message));
    close();
  };
  $('updateYes').onclick = () => {
    text('updateError', '');
    manage({ do: 'update', stop: true }).catch((e) => {
      if (s) text('updateError', 'The update did not work: ' + e.message);
    });
  };
  $('setupOpen').onclick = () => openSheet('setup', '#setupYes');
  $('setupNo').onclick = () => {
    manage({ do: 'no_setup' }).catch((e) => say(e.message));
    close();
  };
  $('setupYes').onclick = () => {
    text('setupError', '');
    manage({ do: 'update', stop: true, setup: true }).catch((e) => {
      if (s) text('setupError', 'The installer did not start: ' + e.message);
    });
  };
  $('icon').onclick = () => manage({ do: 'icon', on: !s.icon }).catch((e) => say(e.message));
  let before = 0;
  $('invite').onclick = async () => {
    try {
      const q = await manage({ do: 'invite' });
      $('qrCode').innerHTML = q.svg;
      $('qrCode').firstChild.setAttribute('role', 'img');
      $('qrCode').firstChild.setAttribute('aria-label', 'QR code');
      before = s.phones.length;
      $('qrCode').hidden = false;
      text('qrTitle', 'Connect a phone');
      text('qrText', 'Scan this with the phone’s camera, on the same Wi-Fi as this PC. The code works once, for 10 minutes.');
      openSheet('qr');
    } catch (e) {
      text('inviteError', e.message);
    }
  };
  $('scan').onclick = scan;
  $('copy').onclick = () =>
    navigator.clipboard.writeText($('log').textContent).then(() => {
      text('copy', 'Copied');
      setTimeout(() => text('copy', 'Copy text'), 1500);
    });
  // The one button of the message
  $('main').onclick = async () => {
    const what = s.message.do;
    if (what === 'scan') return scan();
    $('main').disabled = true;
    try {
      await manage({ do: 'fix', what });
    } catch (e) {
      text('more', e.message);
    }
    $('main').disabled = false;
  };
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && (!s || s.updating === null)) close();
  });

  let restarting = false;
  // The app also uses this connection to see that its window is open.
  connect(
    (status) => {
      if (status.closing) return window.close();
      s = status;
      update();
      draw();
    },
    () => {
      if (s) {
        restarting = s.updating !== null;
        s = null;
        drawn = {};
        openSheet('');
      }
      $('main').hidden = true;
      $('cast').hidden = true;
      text('big', restarting ? 'Starting the new version…' : 'The app has stopped');
      text('more', restarting ? 'This can take a few seconds.' : 'It closes together with Stremio. You can close this window.');
    },
  );
}
