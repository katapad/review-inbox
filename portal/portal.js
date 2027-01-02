// 全部の質問箱をまとめるページ。左の列に質問箱を並べ、押した質問箱を右に開く。「全案件」の表は tasks.html を同じように右に開く。
// 一覧と、通知を押したときに開く質問箱は、portal.py の /api/state から 3 秒ごとに読む
(function () {
  'use strict';
  var EVERY = 3000;
  var HOME = 'home'; // 「全案件」の表。質問箱の ID はファイルのパスなので、重ならない
  var looks = window.PortalLooks;
  var FRESH = 20;
  var list = document.querySelector('.pt-list');
  var main = document.querySelector('.pt-main');
  var stopped = document.querySelector('.pt-stopped');
  var pick = document.querySelector('.pt-pick');
  var empty = document.querySelector('.pt-empty');
  var totalEl = document.querySelector('.pt-total');
  var homeBtn = document.querySelector('.pt-home');
  var table = document.querySelector('.pt-table');
  var keys = document.querySelector('.pt-keys');
  var pages = [];
  var order = [];
  var current = load('current');
  var frames = {};
  var ready = {}; // 読み込みが済んで、キーを受けられる質問箱
  var wanted = {}; // 質問箱ごとの、次に開く URL。サーバーが止まっているあいだは取っておく
  var lastFocus = null;
  var dragId = null;
  var eyes = null; // 表で隠している案件。表が伝えてくる。{ ids: 隠している案件の ID, only: 一部の案件だけを出しているか }
  var EYE = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M1.8 10S4.8 4.5 10 4.5 18.2 10 18.2 10 15.2 15.5 10 15.5 1.8 10 1.8 10Z"/><circle cx="10" cy="10" r="2.5"/><path class="pt-slash" d="M3.5 16.5 16.5 3.5"/></svg>';

  function load(k) { try { return localStorage.getItem('portal-' + k); } catch (e) { return null; } }
  function store(k, v) { try { localStorage.setItem('portal-' + k, v); } catch (e) { /* 残せなくても動く */ } }

  function sorted() {
    var rank = {};
    order.forEach(function (id, i) { rank[id] = i; });
    return pages.slice().sort(function (a, b) {
      var ra = rank[a.id], rb = rank[b.id];
      if (ra != null && rb != null) return ra - rb;
      if (ra != null) return -1;
      if (rb != null) return 1;
      // 並べ替えていない質問箱は、まだ答えていないカードがあるものを先に出す
      if (!a.left !== !b.left) return a.left ? -1 : 1;
      return a.name.localeCompare(b.name, 'ja');
    });
  }
  function byId(id) { return pages.filter(function (p) { return p.id === id; })[0]; }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function remember(id, d) {
    if (!looks.remember(id, d)) return;
    if (frames[id]) frames[id].title = d.name;
    render();
  }

  function render() {
    var rows = sorted();
    // 同じ名前の質問箱が 2 つあるときだけ、フォルダの名前を添えて見分ける
    var seen = {};
    rows.forEach(function (p) { var n = looks.of(p).name; seen[n] = (seen[n] || 0) + 1; });
    var a = document.activeElement, eyeAt = a && a.classList.contains('pt-eye') ? a.parentNode.dataset.id : null;
    list.textContent = '';
    rows.forEach(function (p, i) {
      var li = el('li', 'pt-item' + (p.left ? '' : ' pt-done'));
      // 上から 9 個までは ⌘ と数字で開けるので、その数字を行の右に出す
      if (i < 9) li.dataset.key = '⌘' + (i + 1);
      li.draggable = true;
      li.dataset.id = p.id;
      li.title = looks.of(p).name + '\n' + p.root + '/' + p.page;
      li.setAttribute('aria-current', p.id === current ? 'true' : 'false');
      var look = looks.of(p);
      var mark = el('span', 'pt-mark', look.initials);
      mark.style.background = look.color;
      var name = el('span', 'pt-name', look.name);
      // 同じ名前が 2 つあるときは、フォルダの名前とページのファイル名を添える
      if (seen[look.name] > 1) name.appendChild(el('span', 'pt-sub', p.root.split('/').slice(-2).join('/') + '/' + p.page));
      li.appendChild(mark);
      li.appendChild(name);
      if (current === HOME && eyes) addEye(li, look.name);
      if (!p.alive) li.appendChild(el('span', 'pt-off', '停止中'));
      else if (p.broken) li.appendChild(el('span', 'pt-off', '読めません'));
      else if (p.left) li.appendChild(el('span', 'pt-n' + (p.urgent ? ' pt-urgent' : ''), String(p.left)));
      list.appendChild(li);
    });
    // 一覧を作り直しても、キーの入っている所が変わらないようにする
    var again = eyeAt && list.querySelector('[data-id="' + CSS.escape(eyeAt) + '"] .pt-eye');
    if (again) again.focus({ preventScroll: true });
    homeBtn.setAttribute('aria-current', String(current === HOME));
    empty.hidden = rows.length > 0;
    var total = pages.reduce(function (n, p) { return n + (p.alive ? p.left : 0); }, 0);
    totalEl.hidden = !total;
    totalEl.textContent = '未回答 ' + total + ' 件';
    // タブの幅が狭くても件数が見えるよう、件数を先に出す
    document.title = total ? '(' + total + ') Review Inbox Portal' : 'Review Inbox Portal';
    if (navigator.setAppBadge) {
      (total ? navigator.setAppBadge(total) : navigator.clearAppBadge()).catch(function () { /* インストール前は出せない */ });
    }
    show();
  }

  // 目のアイコン。表を開いているあいだだけ、マウスを重ねた行に出す。いつも出しておくのは、隠した案件だけにする。
  // 一部の案件だけを出しているときは、逆に、出している案件だけにする。斜線の目が何行も並ばないように
  function addEye(li, name) {
    var hidden = eyes.ids.indexOf(li.dataset.id) >= 0;
    var b = el('button', 'pt-eye' + (hidden !== eyes.only ? ' pt-stay' : ''));
    b.type = 'button';
    b.innerHTML = EYE;
    b.setAttribute('aria-pressed', String(!hidden));
    b.setAttribute('aria-label', name + 'を全案件の表に出す');
    b.title = (hidden ? '表に出す' : '表から隠す') + '　⌥ クリックで、この案件だけ';
    li.classList.toggle('pt-hidden', hidden);
    li.appendChild(b);
  }

  function show() {
    table.hidden = current !== HOME;
    if (current === HOME && !table.src) {
      table.src = 'tasks.html';
    }
    var p = byId(current);
    Object.keys(frames).forEach(function (id) { frames[id].hidden = !(p && id === p.id && p.alive); });
    stopped.hidden = !(p && !p.alive);
    pick.hidden = !!p || current === HOME;
    if (p && p.alive) openFrame(p);
    // ポータルを読み直したあとや、止まっていた質問箱が動き出したあとも、すぐにキーを使えるようにする
    takeKeys();
  }

  function takeKeys() {
    if (document.activeElement === document.body && keys.hidden) enter();
  }

  function openFrame(p) {
    if (!frames[p.id]) {
      var f = document.createElement('iframe');
      f.src = wanted[p.id] || p.url;
      f.title = looks.of(p).name;
      // 質問箱は別のポートで、iframe の外の住所になる。許可が無いと、カードの動画を全画面にできない
      f.allow = 'fullscreen';
      main.appendChild(f);
      frames[p.id] = f;
    } else if (wanted[p.id]) frames[p.id].src = wanted[p.id];
    delete wanted[p.id];
  }

  // キーの入力先を、右に開いているページにする。J・K や D は、ページの中にフォーカスがあるときだけ使える。
  // 質問箱は、読み込みが済むまで入力先にしない。読み込み中のページは ⌘0 などをポータルへ渡せない
  function enter() {
    var f = current === HOME ? table : ready[current] && frames[current];
    if (f && !f.hidden) f.focus({ preventScroll: true });
    else if (document.activeElement.tagName === 'IFRAME') document.activeElement.blur();
  }

  function select(id) {
    current = id;
    store('current', id);
    render();
    toggleKeys(false);
    enter();
  }

  function sameDoc(a, b) {
    try {
      var x = new URL(a), y = new URL(b);
      var px = x.pathname === '/' ? '/index.html' : x.pathname, py = y.pathname === '/' ? '/index.html' : y.pathname;
      return x.port === y.port && px === py;
    } catch (e) { return false; }
  }

  function applyFocus(focus) {
    if (!focus) return;
    // 開いた直後は、前からある頼みでは切り替えない。ただし、アプリが閉じていて通知で開いたときのために、
    // 受けてから FRESH 秒以内の頼みは使う
    if (lastFocus === null && !(focus.age != null && focus.age < FRESH)) { lastFocus = focus.seq; return; }
    if (focus.seq === lastFocus) return;
    lastFocus = focus.seq;
    var p = pages.filter(function (q) { return sameDoc(q.url, focus.url); })[0];
    if (p) openAt(p.id, focus.url);
  }
  // 質問箱を、URL の # が指すカードの所で開く
  function openAt(id, url) {
    wanted[id] = url;
    select(id);
  }

  function refresh() {
    return fetch('api/state', { cache: 'no-store' }).then(function (r) { return r.json(); }).then(function (s) {
      pages = s.pages || [];
      order = s.order || [];
      applyFocus(s.focus);
      if (current !== HOME && !byId(current) && pages.length) current = sorted()[0].id;
      // ドラッグしているあいだに列を作り直すと、つかんだ行が消えるので待つ
      if (!dragId) render();
    }).catch(function () { /* サーバーが起動し直しているあいだは、前の一覧のまま */ });
  }

  function saveOrder() {
    order = Array.prototype.map.call(list.children, function (li) { return li.dataset.id; });
    fetch('api/order', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ order: order }) });
  }

  homeBtn.addEventListener('click', function () { select(HOME); });
  list.addEventListener('click', function (e) {
    var eye = e.target.closest('.pt-eye');
    if (eye) {
      table.contentWindow.postMessage({ type: 'review-inbox-portal-eye', id: eye.parentNode.dataset.id, only: e.altKey }, location.origin);
      // マウスで押したときは、続けて J・K を使えるように、キーを表に戻す
      if (e.detail) enter();
      return;
    }
    var li = e.target.closest('.pt-item');
    if (li) select(li.dataset.id);
  });
  list.addEventListener('dragstart', function (e) {
    var li = e.target.closest('.pt-item');
    if (!li) return;
    dragId = li.dataset.id;
    li.classList.add('pt-drag');
    e.dataTransfer.effectAllowed = 'move';
  });
  list.addEventListener('dragover', function (e) {
    var li = e.target.closest('.pt-item');
    if (!li || !dragId) return;
    e.preventDefault();
    var after = below(e, li);
    Array.prototype.forEach.call(list.children, function (x) {
      x.classList.toggle('pt-over', x === li && !after);
      x.classList.toggle('pt-over-after', x === li && after);
    });
  });
  // 行の下半分に落としたら、その行のあとへ入れる。いちばん下へも動かせるように
  function below(e, li) {
    var r = li.getBoundingClientRect();
    return e.clientY > r.top + r.height / 2;
  }
  list.addEventListener('drop', function (e) {
    var li = e.target.closest('.pt-item');
    var from = list.querySelector('[data-id="' + CSS.escape(dragId || '') + '"]');
    if (li && from && li !== from) {
      e.preventDefault();
      list.insertBefore(from, below(e, li) ? li.nextSibling : li);
      saveOrder();
    }
  });
  // 落とし終えたら列を作り直す。ドラッグ中の印もここで消える
  list.addEventListener('dragend', function () {
    dragId = null;
    render();
  });
  // ⌘0 で全案件を、⌘1〜⌘9 で左の列の上から N 番目を開き、Option+↑・↓ で 1 つ上・下を開く。開けたら true
  function keyAction(key, withCmd) {
    if (withCmd && key === '\\') { fold(); return true; }
    if (withCmd && key === '0') { select(HOME); return true; }
    var rows = sorted();
    if (withCmd && /^[1-9]$/.test(key)) {
      var p = rows[Number(key) - 1];
      if (p) select(p.id);
      return !!p;
    }
    if (key !== 'ArrowUp' && key !== 'ArrowDown') return false;
    var ids = [HOME].concat(rows.map(function (q) { return q.id; }));
    select(ids[(ids.indexOf(current) + (key === 'ArrowDown' ? 1 : -1) + ids.length) % ids.length]);
    return true;
  }
  // キー操作の一覧。左の列の下の ? のボタンか ? キーで開き、Esc かもう一度 ? で閉じる
  var keysBtn = document.querySelector('.pt-keys-btn');
  function toggleKeys(open) {
    if (open === undefined) open = keys.hidden;
    if (open === !keys.hidden) return;
    keys.hidden = !open;
    keysBtn.setAttribute('aria-expanded', String(open));
    if (!open) enter();
  }
  keysBtn.addEventListener('click', function () { toggleKeys(); });
  document.addEventListener('click', function (e) {
    if (!keys.hidden && !keys.contains(e.target) && !keysBtn.contains(e.target)) toggleKeys(false);
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === '?' && !e.metaKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); toggleKeys(); return; }
    if (e.key === 'Escape' && !keys.hidden) { e.preventDefault(); toggleKeys(false); return; }
    var cmd = (e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && /^[0-9\\]$/.test(e.key);
    var arrow = e.altKey && !e.metaKey && !e.ctrlKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown');
    if ((cmd || arrow) && keyAction(e.key, cmd)) e.preventDefault();
  });
  // 右の質問箱か表を押したあとは、キーがそのページに入る。review-hub.js と tasks.js がポータルへ渡してくるキーを受ける
  window.addEventListener('message', function (e) {
    var d = e.data;
    if (d && e.source === table.contentWindow) {
      if (d.type === 'review-inbox-portal-key') keyAction(d.key, /^[0-9\\]$/.test(d.key));
      if (d.type === 'review-inbox-portal-hidden') { eyes = d; if (!dragId) render(); }
      var p = d.type === 'review-inbox-portal-open' && byId(d.id);
      if (p) openAt(p.id, p.url + d.hash);
      return;
    }
    if (!d || (d.type !== 'review-inbox-portal-key' && d.type !== 'review-inbox-portal-project')) return;
    var from = Object.keys(frames).filter(function (id) { return frames[id].contentWindow === e.source; })[0];
    if (!from) return;
    if (d.type === 'review-inbox-portal-key') { keyAction(d.key, /^[0-9\\]$/.test(d.key)); return; }
    remember(from, d);
    ready[from] = true;
    takeKeys();
  });

  // 左の列を閉じると、質問箱のアイコンだけの細い列にする。開閉と幅は、このブラウザに残す
  var foldBtn = document.querySelector('.pt-fold');
  function fold(mini) {
    if (mini === undefined) mini = !document.body.classList.contains('pt-mini');
    document.body.classList.toggle('pt-mini', mini);
    foldBtn.setAttribute('aria-expanded', String(!mini));
    var label = mini ? '左の列を開く' : '左の列を閉じる';
    foldBtn.setAttribute('aria-label', label);
    foldBtn.title = label + '　⌘\\';
    store('mini', mini ? '1' : '0');
  }
  foldBtn.addEventListener('click', function (e) {
    fold();
    if (e.detail) enter();
  });
  fold(load('mini') === '1');

  // 左の列の幅は、境のハンドルをドラッグして変える。ダブルクリックでデフォルトの幅（270 px）に戻す。フォーカスして ← → でも変えられる
  var SIDE_MIN = 180, SIDE_MAX = 480, SIDE_DEFAULT = 270;
  var handle = document.querySelector('.pt-handle');
  function setSide(w, save) {
    w = Math.max(SIDE_MIN, Math.min(SIDE_MAX, Math.round(w)));
    document.documentElement.style.setProperty('--pt-side-w', w + 'px');
    handle.setAttribute('aria-valuenow', String(w));
    if (save) store('side-w', String(w));
    return w;
  }
  setSide(Number(load('side-w')) || SIDE_DEFAULT, false);
  handle.setAttribute('aria-valuemin', String(SIDE_MIN));
  handle.setAttribute('aria-valuemax', String(SIDE_MAX));
  function resizing(on) { document.body.classList.toggle('pt-resizing', on); }
  handle.addEventListener('pointerdown', function (e) {
    if (e.button !== 0) return;
    e.preventDefault();
    handle.setPointerCapture(e.pointerId);
    resizing(true);
  });
  handle.addEventListener('pointermove', function (e) {
    if (document.body.classList.contains('pt-resizing')) setSide(e.clientX, false);
  });
  function endResize(e) {
    if (!document.body.classList.contains('pt-resizing')) return;
    resizing(false);
    setSide(e.clientX, true);
  }
  handle.addEventListener('pointerup', endResize);
  handle.addEventListener('pointercancel', endResize);
  handle.addEventListener('dblclick', function () { setSide(SIDE_DEFAULT, true); });
  handle.addEventListener('keydown', function (e) {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    e.preventDefault();
    var now = Number(handle.getAttribute('aria-valuenow')) || SIDE_DEFAULT;
    setSide(now + (e.key === 'ArrowRight' ? 16 : -16), true);
  });

  refresh();
  setInterval(refresh, EVERY);
})();
