// The film on the phone itself. The PC says what should play (the task), and follow() makes that true. Whatever someone does
// with the phone's own buttons goes to the PC as a normal command, so that Stremio, the window and the phone agree.
// phone.js uses this through `watch`.
const watch = (() => {
  const video = $('video'),
    app = document.querySelector('.app'),
    page = Math.random().toString(36).slice(2), // each open page has its own word, so that only the newest one plays
    remember = (name, value) => {
      try {
        if (value === undefined) return localStorage.getItem(name) || '';
        localStorage.setItem(name, value);
      } catch {
        return ''; // a private window
      }
    };
  let task = null,
    command = () => Promise.resolve(),
    number = 0, // of the film that the element has
    jumped = 0,
    start = null, // where it has to begin, until the element knows its length
    blocked = false, // the browser wants a tap first
    failed = false,
    pausing = false, // we paused it ourselves
    hold = 0, // until then, someone's own tap counts more than the task, because the PC may not know it yet
    unlocked = 0, // when a button of ours let it play, which the PC hears already
    playing = false, // we let it play ourselves
    pressed = 0, // when it last paused or went on without us
    empty = 0; // since when it plays without a picture

  // -- what this phone can play ---------------------------------------------------
  const plays = (type) => !!video.canPlayType(type),
    apple = typeof video.webkitEnterFullscreen === 'function' && !window.chrome;
  const can = [
    ['hevc', plays('video/mp4; codecs="hvc1.1.6.L150.B0"')],
    ['vp9', !apple && plays('video/mp4; codecs="vp09.00.10.08"')],
    ['ac3', plays('audio/mp4; codecs="ac-3"')],
    ['eac3', plays('audio/mp4; codecs="ec-3"')],
  ]
    .filter(([, yes]) => yes)
    .map(([name]) => name);

  // -- telling the PC -------------------------------------------------------------
  function state() {
    if (!task) return '';
    if (failed) return 'failed';
    if (blocked) return 'tap';
    if (video.ended) return 'ended';
    if (start !== null) return 'loading';
    if (video.paused) return 'paused';
    return video.seeking || video.readyState < 3 ? 'loading' : 'playing';
  }
  let told = 0;
  const say = () => {
    told = Date.now();
    const time = start !== null ? start : Math.round((video.currentTime || 0) * 1000);
    return post('playing', { page, number: task ? number : 0, state: state(), time, jump: jumped, best: watch.best, can }).catch(() => {});
  };
  setInterval(() => {
    // Sound without a picture is no film. Then the PC makes the picture in another way.
    const dark = task && !video.paused && video.readyState > 2 && !video.videoWidth;
    empty = dark ? empty || Date.now() : 0;
    if (empty && Date.now() - empty > 3000 && !failed) failed = true;
    if (task) follow(task); // also when nothing new came from the PC, for example after it refused a pause
    if (Date.now() - told > (task && !video.paused ? 900 : 3900)) say();
  }, 500);

  // -- making the task true ---------------------------------------------------------
  function load(t) {
    number = t.number;
    jumped = t.jump.number;
    start = jumped ? t.jump.to : t.at;
    blocked = failed = false;
    empty = hold = pressed = 0;
    pausing = true; // another film pauses the element
    video.src = t.video;
    video.load();
    captions('');
  }
  function begin() {
    if (start === null) return;
    if (start > 1000) video.currentTime = start / 1000;
    start = null;
    applesOwn();
    say();
  }
  // Always the same element: a phone only lets one play by itself that was tapped before.
  function captions(address) {
    if (captions.now === address) return;
    captions.now = address;
    video.querySelectorAll('track').forEach((t) => t.remove());
    if (!address) return;
    const track = el('track', '', { kind: 'subtitles', label: 'Stremio', src: address, default: true });
    video.append(track);
    track.track.mode = 'showing';
  }
  function play() {
    const now = number;
    pausing = false;
    playing = true;
    const answer = video.play();
    if (!answer) return;
    answer.then(
      () => {
        if (blocked) {
          blocked = false;
          say();
        }
      },
      (e) => {
        playing = false;
        if (e.name !== 'NotAllowedError' || now !== number) return; // replaced by another film, or by a pause
        blocked = true;
        say();
        show();
      },
    );
  }
  function pause() {
    pausing = true;
    video.pause();
  }
  function stop() {
    if (!number) return;
    pause();
    captions('');
    number = 0;
    start = null;
    blocked = failed = false;
    show();
    leaveLater();
  }
  function follow(next) {
    task = next && next.page === page ? next : null;
    app.classList.toggle('watching', visible());
    if (!task) return stop();
    clearTimeout(leaving);
    if (task.number !== number) load(task);
    captions(task.subs);
    if (task.jump.number > jumped) {
      jumped = task.jump.number;
      if (start !== null) start = task.jump.to;
      else video.currentTime = task.jump.to / 1000;
      say();
    }
    if (video.paused === task.paused) hold = 0;
    // Someone who just pressed a button of the phone goes first: the PC hears that in a moment.
    if (Date.now() > hold && !failed && Date.now() - pressed > 600) {
      if (task.paused && !video.paused) pause();
      if (!task.paused && video.paused && !blocked && !video.ended && !document.hidden) play();
    }
    show();
  }
  function show() {
    $('tap').hidden = !blocked;
    $('wait').hidden = !task || blocked || task.paused || state() !== 'loading';
  }

  // -- what someone does with the phone's own buttons ----------------------------------
  const person = (does) => {
    hold = Date.now() + 3000;
    command({ do: does }).then(() => {
      if (hold) hold = Math.min(hold, Date.now() + 1000);
    });
  };
  video.addEventListener('loadedmetadata', begin);
  // Whether the film stands still although it should play, and nothing else explains that.
  const stopped = () => task && !task.paused && video.paused && start === null && !video.ended && !failed && !blocked && video.readyState > 1;
  video.addEventListener('pause', () => {
    const film = number,
      ours = pausing;
    pausing = false;
    if (!ours) pressed = Date.now();
    say();
    // Another film, a skip and the end pause it for a moment too, so look again.
    if (!ours) setTimeout(() => film === number && stopped() && person('pause'), 250);
  });
  video.addEventListener('play', () => {
    const film = number,
      ours = playing || Date.now() - unlocked < 500;
    pausing = playing = false;
    if (ours) return;
    pressed = Date.now();
    // The PC may have paused it just now, and this page may not know that yet. So look a moment later.
    setTimeout(() => film === number && task && task.paused && !video.paused && person('play'), 300);
  });
  for (const kind of ['playing', 'waiting', 'seeking', 'seeked', 'ended'])
    video.addEventListener(kind, () => {
      say();
      show();
    });
  video.addEventListener('error', () => {
    if (!task || !video.getAttribute('src')) return;
    failed = true;
    say();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) return say();
    // It was locked. If nobody could tell the PC that the film stopped, do that now, or it would jump into play.
    if (stopped()) person('pause');
    say();
  });
  addEventListener('pagehide', () => {
    const last = { page, number: 0, state: '', time: 0, jump: 0, best: false, can: [], bye: true };
    navigator.sendBeacon('playing', JSON.stringify(last));
  });
  addEventListener('pageshow', () => say());

  // -- full screen, and the small window --------------------------------------------------
  let leaving = 0,
    filled = false, // the film fills the page, because the phone didn't give the real full screen
    wanted = 0; // until then, full screen may still come by itself once the film is there
  const ours = () => document.fullscreenElement === app || filled; // full screen with our own buttons
  // An iPhone also calls the small window full screen, so ask for the mode.
  const apples = () => (video.webkitPresentationMode ? video.webkitPresentationMode === 'fullscreen' : !!video.webkitDisplayingFullscreen);
  const full = () => ours() || apples();
  const leave = () => {
    wanted = 0;
    fill(false);
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    else if (apples()) video.webkitExitFullscreen();
  };
  function fill(yes) {
    filled = yes;
    app.classList.toggle('filled', yes);
    drawFull();
  }
  // The next episode follows a moment after the last one, and stays in full screen.
  const visible = () => !!task || full();
  const leaveLater = () => {
    clearTimeout(leaving);
    leaving = setTimeout(() => {
      if (task) return;
      leave();
      video.removeAttribute('src');
      video.load(); // gives the memory back
    }, 8000);
  };
  // The button always does something: a phone that refuses gets the film over the whole page.
  function enter() {
    if (app.requestFullscreen && document.fullscreenEnabled) return app.requestFullscreen({ navigationUI: 'hide' }).then(turn, () => fill(true));
    fill(true);
    wanted = Date.now() + 5000;
    applesOwn();
    if (!task) leaveLater(); // no film may come
  }
  // An iPhone only knows full screen for the film itself, with Apple's own buttons. It refuses that while a film loads,
  // too long after a tap, and while it is still busy with the last time. A film that is on its way out doesn't count.
  function applesOwn() {
    if (Date.now() > wanted || !number || start !== null || !video.webkitEnterFullscreen) return;
    try {
      if (video.webkitPresentationMode === 'picture-in-picture') video.webkitSetPresentationMode('fullscreen');
      else video.webkitEnterFullscreen();
    } catch {
      /* the film fills the page already */
    }
  }
  video.addEventListener('webkitbeginfullscreen', () => {
    wanted = 0;
    fill(false); // or it would still be there after Apple's own
  });
  const turn = () => screen.orientation && screen.orientation.lock && screen.orientation.lock('landscape').catch(() => {});
  function drawFull() {
    app.classList.toggle('full', ours());
    $('full').innerHTML = ours() ? ICONS.leaveFullScreen : ICONS.fullScreen;
    wake();
  }
  document.addEventListener('fullscreenchange', drawFull);
  // On an iPhone, a page on the home screen says that it has the small window, but only this answer is right there.
  const small = video.webkitSupportsPresentationMode ? video.webkitSupportsPresentationMode('picture-in-picture') : document.pictureInPictureEnabled;
  $('small').hidden = !small;
  $('small').innerHTML = ICONS.small;
  $('full').innerHTML = ICONS.fullScreen;
  $('small').onclick = () => {
    if (document.pictureInPictureElement) document.exitPictureInPicture();
    else if (video.requestPictureInPicture) video.requestPictureInPicture().catch(() => {});
    else video.webkitSetPresentationMode(video.webkitPresentationMode === 'picture-in-picture' ? 'inline' : 'picture-in-picture');
  };
  $('full').onclick = () => (ours() ? leave() : enter()); // whoever can press it doesn't have Apple's full screen
  // In full screen the buttons go away after 3 seconds, and come back with a tap.
  let quiet = 0;
  function wake() {
    app.classList.remove('quiet');
    clearTimeout(quiet);
    quiet = setTimeout(() => app.classList.toggle('quiet', !!task && !video.paused && !sheet), 3000);
  }

  // One tap shows or hides the buttons, two at the side skip 10 seconds.
  let tapped = 0,
    once = 0;
  $('film').onclick = (e) => {
    if (e.target.closest('button')) return;
    const area = $('film').getBoundingClientRect(),
      part = (e.clientX - area.left) / area.width,
      side = part < 0.35 ? -1 : part > 0.65 ? 1 : 0;
    clearTimeout(once);
    if (side && Date.now() - tapped < 350) {
      command({ do: 'skip', by: side * 10000 });
      const mark = $(side < 0 ? 'ten-back' : 'ten-on');
      mark.classList.remove('now');
      void mark.offsetWidth; // so that it plays again
      mark.classList.add('now');
      tapped = Date.now();
      return wake();
    }
    tapped = Date.now();
    once = setTimeout(() => (app.classList.contains('quiet') ? wake() : ours() && app.classList.add('quiet')), 350);
  };
  app.addEventListener('pointerdown', (e) => e.target.closest('button, input') && wake());

  // This tap is what the browser waited for.
  $('tap').onclick = () => {
    blocked = false;
    show();
    play();
    enter();
  };

  // The phone's lock screen and headphones
  function name(info, picture) {
    if (!navigator.mediaSession || !window.MediaMetadata) return;
    navigator.mediaSession.metadata = new MediaMetadata({ title: info.name || '', artist: numberOf(info), artwork: picture ? [{ src: new URL(picture, location.href).href }] : [] });
  }
  if (navigator.mediaSession)
    for (const [kind, by] of [['seekbackward', -10000], ['seekforward', 10000]])
      try {
        navigator.mediaSession.setActionHandler(kind, () => command({ do: 'skip', by }));
      } catch {
        /* this browser doesn't have that button */
      }

  const size = (value) => {
    if (value) remember('subtitles', value);
    const now = value || remember('subtitles') || 'normal';
    $('film').dataset.size = now;
    return now;
  };
  size();

  return {
    page,
    best: remember('picture') === 'best',
    follow,
    name,
    size,
    say,
    is: () => !!task,
    visible, // the film stays in full screen for a moment between two episodes
    /** Someone picked this phone with a tap. Use it to unlock the element, and for full screen when a film is coming. */
    unlock(coming) {
      unlocked = Date.now();
      const answer = video.play();
      if (answer) answer.catch(() => {});
      if (coming) enter();
    },
    use(how) {
      command = how;
    },
    picture(best) {
      this.best = best;
      remember('picture', best ? 'best' : 'smooth');
      say();
    },
  };
})();
