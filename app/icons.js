// The icons, the drawn picture of the lighthouse, and the words for an episode. The window, the phone page and the controls
// inside Stremio share them.
const numberOf = (v) => (v.season != null && v.episode != null ? 'Season ' + v.season + ', episode ' + v.episode : '');
const icon = (shapes) => `<svg class="i" viewBox="0 0 24 24">${shapes}</svg>`;
const ICONS = {
  settings: icon('<path d="M4 7h9M19 7h1M4 17h1M11 17h9"/><circle cx="16" cy="7" r="2.6"/><circle cx="8" cy="17" r="2.6"/>'),
  back: icon('<path d="M12 4.5a7.7 7.7 0 1 1-7.4 5.6"/><path d="M12 1.6 8.7 4.5 12 7.4"/>'),
  forward: icon('<path d="M12 4.5a7.7 7.7 0 1 0 7.4 5.6"/><path d="M12 1.6l3.3 2.9L12 7.4"/>'),
  pause: icon('<rect x="6" y="5" width="4.2" height="14" rx="1.2"/><rect x="13.8" y="5" width="4.2" height="14" rx="1.2"/>'),
  play: icon('<path d="M8 5.2c0-.8.9-1.3 1.6-.8l9.6 6.8c.6.4.6 1.2 0 1.6l-9.6 6.8c-.7.5-1.6 0-1.6-.8z"/>'),
  stop: icon('<rect x="6.5" y="6.5" width="11" height="11" rx="2" fill="currentColor"/>'),
  next: icon('<path d="M6 5.5v13l9.5-6.5z" fill="currentColor"/><path d="M18.5 5.5v13"/>'),
  subtitles: icon('<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M7 11h4M14 11h3M7 15h7"/>'),
  audio: icon('<path d="M4 10v4M8 6.5v11M12 9v6M16 4.5v15M20 10v4"/>'),
  tv: icon('<rect x="3" y="5" width="18" height="12" rx="2.5"/><path d="M9 20.5h6"/>'),
  phone: icon('<rect x="7" y="3" width="10" height="18" rx="2.5"/><path d="M11 17.8h2"/>'),
  small: icon('<path d="M20 11V7.5A2.5 2.5 0 0 0 17.5 5h-11A2.5 2.5 0 0 0 4 7.5v8A2.5 2.5 0 0 0 6.5 18H9"/><rect x="12" y="13" width="9" height="6.5" rx="1.5" fill="currentColor"/>'),
  picture: icon('<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M7 15V9M7 12h3M10 9v6M14 9v6h1a3 3 0 0 0 0-6z"/>'),
  close: icon('<path d="M6 6l12 12M18 6 6 18"/>'),
  fullScreen: icon('<path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5"/>'),
  leaveFullScreen: icon('<path d="M4 9h5V4M20 9h-5V4M4 15h5v5M20 15h-5v5"/>'),
};

// Shown when a film has no picture of its own. The id has to differ between two of them on one page.
const DUSK = ['#2b1f55', '#c0587a', '#ffb27a', '#6d3a72', '#4a2a5e', '#241636', '#3a2150'];
const NIGHT = ['#0e1a3c', '#37508c', '#8fa3cf', '#2b3f74', '#1a2852', '#0d1430', '#17224a'];
const scene = (id, c) => `<svg viewBox="0 0 520 500" preserveAspectRatio="xMidYMid slice"><defs><linearGradient id="k${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${c[0]}"/><stop offset=".62" stop-color="${c[1]}"/><stop offset="1" stop-color="${c[2]}"/></linearGradient><linearGradient id="b${id}"><stop offset="0" stop-color="#ffe9b8" stop-opacity=".85"/><stop offset="1" stop-color="#ffe9b8" stop-opacity="0"/></linearGradient></defs>
<rect width="520" height="330" fill="url(#k${id})"/><circle cx="118" cy="262" r="46" fill="#ffd9a0"/>
<path d="M0 268c70-26 120-10 190-22s110-34 190-14 110 6 140-4v110H0z" fill="${c[3]}" opacity=".55"/>
<path d="M0 312h520v188H0z" fill="${c[4]}"/><path d="M62 322h112M84 336h72M44 352h140M98 370h50" stroke="#ffcf97" stroke-width="5" stroke-linecap="round" opacity=".75"/>
<path d="M368 128 0 60v104z" fill="url(#b${id})" transform="matrix(-1 0 0 1 736 0)" opacity=".5"/><path d="M368 128 0 40v120z" fill="#ffe9b8" opacity=".17"/>
<path d="M250 500c14-70 26-116 64-148 22-18 34-40 68-46 40-8 66 12 92 8 20-3 34-14 46-20v206z" fill="${c[5]}"/><path d="M250 500c14-70 26-116 64-148 22-18 34-40 68-46-22 30-26 60-52 92s-34 66-36 102z" fill="${c[6]}"/>
<path d="M348 308l9-150h26l10 150z" fill="#f4e4da"/><path d="M372 158h11l10 150h-17z" fill="#b99bb0"/><path d="M355 192h31l2 34h-35zM351 258h39l2 32h-43z" fill="#c9465a"/><path d="M373 192h13l2 34h-13zM375 258h15l2 32h-15z" fill="#8a2c4a"/>
<path d="M352 152h36v8h-36z" fill="#2a1836"/><path d="M359 118h22v34h-22z" fill="#fff0c4"/><path d="M355 118l15-18 15 18z" fill="#c9465a"/><path d="M359 118v34M370 118v34M381 118v34" stroke="#2a1836" stroke-width="2"/>
<path d="M404 308v-30l22-16 22 16v32z" fill="#e8cfc8"/><path d="M400 280l26-20 26 20-4 4-22-16-22 16z" fill="#5a2446"/><path d="M420 288h10v12h-10z" fill="#ffd27a"/></svg>`;
