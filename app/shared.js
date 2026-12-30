// What the window on this PC and the page of the phones both need.
const $ = (id) => document.getElementById(id);
const text = (id, value) => {
  if ($(id).textContent !== value) $(id).textContent = value;
};
const el = (tag, content, props) => {
  const e = Object.assign(document.createElement(tag), props);
  if (content) e.append(...[].concat(content));
  return e;
};
const post = (path, body) =>
  fetch(path, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) }).then(async (r) => {
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign(new Error(d.error || 'That did not work'), d);
    return d;
  });
const VLC = { off: 'VLC is closed', idle: 'VLC is open', loading: 'Loading a video', playing: 'Playing', paused: 'Paused' };

// Whether this differs from the last time, so that only what changed is drawn again
let drawn = {};
const changed = (key, value) => {
  const j = JSON.stringify(value);
  if (drawn[key] === j) return false;
  drawn[key] = j;
  return true;
};

// The buttons to pick a TV, a phone or this PC
function drawTvs(s, choose) {
  if (!changed('tvs', [s.tvs, s.target])) return;
  const all = s.tvs.length ? [...s.tvs, { id: 'pc', name: 'This PC', vlc: null }] : [];
  $('tvs').replaceChildren(
    ...all.map((t) => {
      const dot = t.vlc !== null && t.id === s.target ? [el('b', '', { className: t.vlc === 'off' ? 'off' : '', title: VLC[t.vlc] })] : [];
      const b = el('button', [...dot, t.name], { onclick: () => choose(t.id) });
      b.setAttribute('aria-pressed', t.id === s.target);
      return b;
    }),
  );
}

// One panel at a time, over the page
let sheet = '',
  opener = null;
function openSheet(name, focus) {
  if (!sheet) opener = document.activeElement;
  sheet = name;
  document.querySelectorAll('.sheet').forEach((e) => {
    e.hidden = e.id !== name;
  });
  $('shade').hidden = !name;
  if (name) $(name).querySelector(focus || '.close').focus();
  else if (opener) opener.focus();
}

// Hear from the app what goes on
let link = null;
function connect(heard, failed, page = '') {
  if (link) link.close();
  link = new EventSource('window' + (page && '?page=' + page));
  link.onmessage = (e) => heard(JSON.parse(e.data));
  link.onerror = failed;
}

document.querySelectorAll('.close').forEach((e) => {
  e.innerHTML = ICONS.close;
});
