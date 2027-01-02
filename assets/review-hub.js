/*
 * 案を並べて選んでもらうページの部品（review-hub 2）
 *
 * 使い方:
 *   <link rel="stylesheet" href="_review/review-hub.css">
 *   <link rel="stylesheet" href="_review/theme.css">   … 見た目を変えるときだけ（docs/dom-contract.md）
 *   <script src="_review/review-hub.js" defer></script>
 *
 * ページの書き方（1 回目と同じ。書き換えなしで動く）:
 *   <html data-review-key="...">          … 保存のキー。無ければページのパス
 *   案ごとの要素に data-review-id="一意の ID"
 *     data-review-name   … JSON に出す案の名前。無ければ要素の中の最初の見出しの文字
 *     data-review-latest … いまの最新・決定の案
 *     data-review-live   … 動く見本の URL。無ければ .rh-links a の最初のもの
 *   .rh-shots figure（figcaption と img） … 画面写真。押すと見る画面が開く
 *   <details data-review-past>            … 過去の案。数えない
 *   data-review-bar                       … 操作の帯を入れる場所。無ければページの先頭
 *   data-review-slot                      … 判断の欄を入れる場所。無ければ案の末尾
 *
 * 保存: この JS と同じフォルダの api/（serve.py）があれば、変わるたびに 600ms 待ってまとめて送る。
 * 無いときは localStorage にだけ残し、「コメントを JSON でコピー」を目立たせる。
 * localStorage のキーは 1 回目と同じ review-hub:<key>:entries（中身に pins が増えただけ）。
 */
(function () {
  'use strict';

  var CHOICES = [
    { key: 'ok', label: 'OK', hot: '1' },
    { key: 'fix', label: '直す', hot: '2' },
    { key: 'hold', label: '保留', hot: '3' },
    { key: 'reject', label: '却下', hot: '4' }
  ];
  // serve.py の URGENT と同じ。答えが残っていても待たずに知らせる
  var LABEL = { ok: 'OK', fix: '直す', hold: '保留', reject: '却下', go: '進めて', wait: '待って', seen: '見た', other: 'ほか', ask: '聞きたい' };
  var FROM_LABEL = { 'OK': 'ok', '直す': 'fix', '保留': 'hold', '却下': 'reject', '進めて': 'go', '待って': 'wait', '見た': 'seen', 'ほか': 'other', '聞きたい': 'ask' };
  // 「聞きたい」は問いが分からない・判断に足りないことがあるときの返し方。答えた扱いにはしない（カードの題の横から送る）
  // 理由を書かなくても決まる判断。見る画面ではそのまま次の未選択へ進む
  // 待って は理由を書いてもらうので入れない。進めて は 2 回押しで確定するので別に扱う
  var SETTLED = { ok: true, reject: true, seen: true };
  function isSettled(k) { return !!k && (SETTLED[k] || /^opt-/.test(k)); }
  // 「Codex は」「担当エージェントは」: 英字の名前のあとだけ空白を入れる
  function nameJoin(n) { return /[A-Za-z0-9]$/.test(n || '') ? n + ' ' : (n || ''); }
  // 文の途中に名前を入れるとき、英数字で始まる名前の前にだけ空白を入れる
  function lead(n) { return /^[A-Za-z0-9]/.test(n || '') ? ' ' : ''; }
  // 呼び名。見た目を選ぶカードだけのページ（案の一覧）では「案」と「未選択」、型が混ざる質問箱では「カード」と「未回答」
  function noun() { return lookOnly ? '案' : 'カード'; }
  function notYet() { return lookOnly ? '未選択' : '未回答'; }
  function isChoiceKey(k) { return typeof k === 'string' && (has(LABEL, k) || /^opt-.{1,10}$/.test(k)); }
  function labelOf(k) { return !k ? '' : /^opt-/.test(k) ? k.slice(4) : (LABEL[k] || ''); }
  // カードの型。質問箱では、見た目を選ぶ・決めること・進めてよいか・報告だけ を 1 つのページに並べる
  var KIND_LABEL = { look: '見た目を選ぶ', decide: '決めること', approve: '進めてよいか', report: '報告だけ' };
  function choicesFor(rec) {
    var kind = rec ? rec.kind : 'look';
    if (kind === 'decide') {
      var list = rec.options.map(function (o, i) { return { key: 'opt-' + o.letter, label: o.letter, text: o.text, rec: o.rec, hot: String(i + 1) }; });
      list.push({ key: 'other', label: 'ほか', text: '別の内容を書いて送る', hot: String(list.length + 1) });
      return list;
    }
    if (kind === 'approve') return [{ key: 'go', label: '進めて', hot: '1' }, { key: 'wait', label: '待って', hot: '2' }];
    if (kind === 'report') return [{ key: 'seen', label: '見た', hot: '1' }];
    return CHOICES;
  }
  var MAX_COMPARE = 4;
  var SAVE_DELAY = 600;
  var CONFIRM_DELAY = 500;
  // すべて答えたときの案内。通知先が登録されていれば、担当のエージェントへ自動で通知が届く
  // 案内を出す時点では、保存がまだ始まっていないことがある。そのため、保存した、とは言い切らない
  function doneText() {
    if (serverDown()) return 'サーバーが止まっているため、答えはこのブラウザに保存しました。サーバーが再起動したら自動で送ります';
    if (mode === 'local') return '「コメントを JSON でコピー」を押して、チャットに貼ってください';
    if (mode === 'checking') return 'サーバーへの接続を確認しています';
    if (saveState === 'error' || saveState === 'rejected') return '保存できていない答えがあります。ツールバーの保存状態を確認してください';
    var lost = actives().some(function (r) { return r.kind !== 'report' && (!r.owner || !(agentStatus[r.owner] || {}).registered); });
    return lost ? '答えは自動で保存されます。担当のエージェントのチャットで「' + SAY + '」と伝えてください'
      : '答えは自動で保存され、担当のエージェントに通知されます';
  }

  var html = document.documentElement;
  // どのページでも同じ作りで動く。案（見た目を選ぶカード）だけのページでは、帯とキー操作の一覧の言葉を案向けにする
  var lookOnly; // 見た目を選ぶカードだけのページか。init で collect() のあとに決まる
  var script = document.currentScript;
  var RAW_KEY = html.dataset.reviewKey || location.pathname;
  var BASE = 'review-hub:' + RAW_KEY;
  var KEY = RAW_KEY.replace(/[^A-Za-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 100) || 'page';
  var API = html.dataset.reviewApi || (script && script.src ? new URL('api/', script.src).href : '');
  if (API && API.slice(-1) !== '/') API += '/';
  var motion = matchMedia('(prefers-reduced-motion: reduce)');
  function reduced() { return motion.matches; }
  function noop() {}

  // ---- 小さな道具 ----
  function el(tag, attrs, children) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === 'text') n.textContent = attrs[k];
      else if (k === 'className') n.className = attrs[k];
      else n.setAttribute(k, attrs[k]);
    });
    (children || []).forEach(function (c) {
      if (c == null) return;
      n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
    });
    return n;
  }
  var ICONS = {
    close: '<path d="M6 6l12 12M18 6L6 18"/>',
    prev: '<path d="M15 5l-7 7 7 7"/>',
    next: '<path d="M9 5l7 7-7 7"/>',
    up: '<path d="M5 15l7-7 7 7"/>',
    down: '<path d="M5 9l7 7 7-7"/>',
    zoom: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5M11 8v6M8 11h6"/>',
    play: '<path d="M8 5.5v13l10.5-6.5z"/>',
    keys: '<rect x="2.5" y="6" width="19" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>'
  };
  function icon(name) {
    var s = el('span', { className: 'rh-icon', 'aria-hidden': 'true' });
    s.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' + ICONS[name] + '</svg>';
    return s;
  }
  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
  function hhmm(d) { return ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2); }
  function round(v) { return Math.round(v * 10000) / 10000; }
  function inField(t) { return !!(t && t.closest && t.closest('textarea, input, select, [contenteditable=""], [contenteditable="true"]')); }
  function composing(e) { return e.isComposing || e.keyCode === 229; }
  function cssVar(name) { return getComputedStyle(html).getPropertyValue(name).trim(); }

  // ---- 手元の控え（localStorage） ----
  var canStore = true;
  function load(key, fallback) {
    try {
      var v = localStorage.getItem(BASE + ':' + key);
      return v == null ? fallback : JSON.parse(v);
    } catch (e) {
      canStore = false;
      return fallback;
    }
  }
  function store(key, value) {
    if (!canStore) return;
    try { localStorage.setItem(BASE + ':' + key, JSON.stringify(value)); } catch (e) { canStore = false; }
  }

  // ---- 入力のデータ ----
  // data[id] = { choice: 'ok'|'fix'|'hold'|'reject'|null, note, time, pins: [{ n, src, cap, x, y, text }] }
  function cleanPin(p) {
    return {
      n: +p.n || 0, src: String(p.src || ''), cap: String(p.cap || ''),
      x: clamp(+p.x || 0, 0, 1), y: clamp(+p.y || 0, 0, 1), text: String(p.text || '')
    };
  }
  function normalize(e) {
    e = e || {};
    return {
      choice: isChoiceKey(e.choice) ? e.choice : null,
      note: typeof e.note === 'string' ? e.note : '',
      time: e.time || null,
      pins: Array.isArray(e.pins) ? e.pins.filter(function (p) { return p && p.src; }).map(cleanPin) : []
    };
  }
  // 案の ID を鍵にする表は、toString などの組み込みの名前とぶつからないよう、プロトタイプの無い表にする
  function dict() { return Object.create(null); }
  // 手で貼った URL の壊れた % で止まらないように
  function safeDecode(x) { try { return decodeURIComponent(x); } catch (e) { return null; } }
  // ピンと写真を結ぶときは、書き方の違い（sample/a.svg と ./sample/a.svg）を吸収して比べる
  function sameSrc(a, b) {
    if (a === b) return true;
    try { return new URL(a, location.href).pathname === new URL(b, location.href).pathname; } catch (e) { return false; }
  }
  function has(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }
  function normalizeAll(obj) {
    var out = dict();
    Object.keys(obj && typeof obj === 'object' ? obj : {}).forEach(function (id) { out[id] = normalize(obj[id]); });
    return out;
  }
  var data = normalizeAll(load('entries', {}));
  var orphans = []; // 保存先にあってページに無い案。消さずに送り返す
  function entry(id) { return has(data, id) ? data[id] : normalize(null); }
  function ensure(id) { return has(data, id) ? data[id] : (data[id] = normalize(null)); }
  function hasInput(e) { return !!(e && (e.choice || e.note || e.pins.length)); }

  // ---- 案の一覧 ----
  var recs = [];
  var dupIds = [];
  var byId = dict();
  // 番号と進み具合のバーの並び。棚上げしても番号が変わらないよう、棚上げ中のカードも入れる
  function numbered() { return recs.filter(function (r) { return !r.past; }); }
  function actives() { return recs.filter(function (r) { return !r.past && !r.shelved; }); }
  function pasts() { return recs.filter(function (r) { return r.past; }); }
  // 答えたか。聞きたいは答えではない。ほか はひと言が中身なので、空なら答えていない扱い（serve.py の _answered と同じ決まり）
  function isAnswered(e) {
    var c = e.choice;
    return !!c && c !== 'ask' && !(c === 'other' && !e.note.trim());
  }
  // 報告だけのカードは答えなくてもよいので、まだ答えていない数に入れない
  function unchosen() {
    return actives().filter(function (r) { return r.kind !== 'report' && !isAnswered(entry(r.id)); });
  }
  function seqFor(rec) {
    if (rec.past) return pasts();
    return rec.shelved ? inTopic(rec.topic) : actives();
  }

  var TEXT_FILE = /\.(md|markdown|txt|text|log|csv|tsv)([?#]|$)/i;
  function textOf(n) { return n ? n.textContent.replace(/\s+/g, ' ').trim() : ''; }
  function collect() {
    Array.prototype.forEach.call(document.querySelectorAll('[data-review-id]'), function (node) {
      var id = node.dataset.reviewId;
      if (!id) return;
      if (has(byId, id)) {
        // 同じ ID が 2 つあると 2 つ目には欄を付けられない。作った側が気づけるように知らせる
        var dup = 'ID ' + id + ' が重複しています';
        if (dupIds.indexOf(dup) < 0) dupIds.push(dup);
        console.warn('review-hub: data-review-id が重なっています: ' + id);
        return;
      }
      var h = node.querySelector('h1, h2, h3, h4');
      var title = '';
      if (h) {
        var c = h.cloneNode(true);
        Array.prototype.forEach.call(c.querySelectorAll('.rh-screen, .rh-badge'), function (x) { x.remove(); });
        title = textOf(c);
      }
      var rec = {
        id: id, el: node, past: !!node.closest('[data-review-past]'),
        name: node.dataset.reviewName || textOf(h) || id,
        title: title || node.dataset.reviewName || id,
        screen: textOf(node.querySelector('.rh-screen')),
        kind: has(KIND_LABEL, node.dataset.reviewKind || '') ? node.dataset.reviewKind : 'look',
        tags: (node.dataset.reviewTags || '').split('|').map(function (t) { return t.trim(); }).filter(Boolean),
        defaultOpt: node.dataset.reviewDefault || '',
        // カードを入れたエージェントの識別子。見張りが自分のカードの答えだけを拾えるように保存へ入れる
        owner: node.dataset.reviewOwner || '',
        agent: node.dataset.reviewAgent || 'other',
        agentName: node.dataset.reviewAgentName || ({claude: 'Claude', codex: 'Codex'}[node.dataset.reviewAgent] || '担当のエージェント'),
        dueAt: node.dataset.reviewDueAt || '',
        options: Array.prototype.map.call(node.querySelectorAll('.rh-options > li[data-option]'), function (li) {
          return { letter: li.dataset.option, text: textOf(li), rec: li.hasAttribute('data-recommended') };
        }),
        badges: Array.prototype.map.call(node.querySelectorAll('.rh-badge'), textOf),
        // 状況の欄（何の・どこの話か）があれば、見る画面ではそれを説明として出す
        descEl: node.querySelector(':scope > .rh-context') || node.querySelector(':scope > p'),
        section: node.closest('section, .rh-section'),
        shots: [], live: [], views: []
      };
      // どの画面の案かを見る画面・比べる画面で示すため、節の見出しと説明を持つ
      if (rec.section) {
        rec.sectionTitle = textOf(rec.section.querySelector(':scope > h2, :scope > h1'));
        rec.sectionDesc = textOf(rec.section.querySelector(':scope > p'));
      }
      // 棚上げの単位になる話題の名前。serve.py の _Cards.topic と同じ決め方にする
      var topicEl = node.closest('[data-review-topic]');
      rec.topic = topicEl && topicEl.dataset.reviewTopic.trim() || shortSection(rec.sectionTitle).trim();
      // 片付けた欄から出したカードは、ページのファイルでは欄の中のままで、サーバーは話題に数えない
      if (node.closest('.rh-lifted')) rec.topic = '';
      rec.ownTopic = rec.topic;
      Array.prototype.forEach.call(node.querySelectorAll('.rh-shots figure'), function (fig) {
        var img = fig.querySelector('img');
        if (!img) return;
        var a = img.closest('a');
        if (a && !fig.contains(a)) a = null;
        var href = a ? a.getAttribute('href') || '' : '';
        rec.shots.push({
          fig: fig, img: img, a: a,
          src: img.getAttribute('src'),
          cap: textOf(fig.querySelector('figcaption')) || img.alt || '写真 ' + (rec.shots.length + 1),
          phone: fig.classList.contains('rh-phone'),
          // 包んでいるリンクが画像なら、そちらを大きい版として使う
          url: a && /\.(png|jpe?g|gif|webp|avif|svg)([?#]|$)/i.test(href) ? a.href : img.src
        });
      });
      // .rh-shots の外に置いた写真（状況の欄の img など）も、押せば見る画面で大きく見られるようにする。
      // リンクやボタンの中の画像は、そちらの動きに任せる
      Array.prototype.forEach.call(node.querySelectorAll('img'), function (img) {
        if (img.closest('.rh-shots, a, button')) return;
        rec.shots.push({
          fig: null, img: img, a: null, loose: true,
          src: img.getAttribute('src'),
          cap: img.alt || '写真 ' + (rec.shots.length + 1),
          phone: false, url: img.src
        });
      });
      var seen = {};
      var addLive = function (href, label, a) {
        // iframe と「別タブで開く」に入れるので、http と https 以外（javascript: など）は使わない
        if (!/^https?:/i.test(href || '')) return;
        // 同じ URL の 2 つ目のリンクも押されたら見る画面で開くよう、既にある項目に結び付ける
        if (seen[href]) { if (a && !seen[href].a) seen[href].a = a; else if (a) (seen[href].more = seen[href].more || []).push(a); return; }
        seen[href] = { url: href, label: label, a: a };
        rec.live.push(seen[href]);
      };
      if (node.dataset.reviewLive) addLive(new URL(node.dataset.reviewLive, location.href).href, '動かす', null);
      Array.prototype.forEach.call(node.querySelectorAll('.rh-links a[href]'), function (a) {
        addLive(a.href, rec.live.length ? (textOf(a) || 'サンプル') : '動かす', a);
      });
      rec.views = rec.shots.map(function (s) {
        return { kind: 'image', shot: s, src: s.src, url: s.url, cap: s.cap, phone: s.phone };
      }).concat(rec.live.map(function (l) {
        // 文字だけのファイルは白地の iframe で出すとまぶしいので、見る画面の色で読む
        return { kind: TEXT_FILE.test(l.url) ? 'text' : 'live', url: l.url, cap: l.label };
      }));
      recs.push(rec);
      byId[id] = rec;
    });
  }
  function orderOf(rec) { return recs.indexOf(rec); }

  // ---- 保存 ----
  var mode = 'checking'; // checking | api | local
  var saveState = 'idle'; // idle | pending | saving | saved | error
  var lastSaved = null;
  var saveTimer = 0;
  var inflight = false;
  var again = false;
  var tries = 0;
  var saveEls = [];
  // 保存が止まるのを待って、まとめて送ろうとしている通知（サーバーの status の pushAt）。ヘッダーに残りの秒数と「今すぐ送る」を出す
  var pushEls = [];
  var pushAt = null, pushTick = null, pushPoll = null;
  function renderPush() {
    var left = pushAt ? Math.ceil((pushAt - Date.now()) / 1000) : 0;
    pushEls.forEach(function (box) {
      box.hidden = left <= 0;
      if (left > 0) box.querySelector('.rh-push-left').textContent = '通知まで ' + left + ' 秒';
    });
    clearTimeout(pushTick);
    if (left > 0) pushTick = setTimeout(renderPush, 250);
  }
  function pushNow() {
    pushAt = null;
    renderPush();
    timedFetch(API + 'push?key=' + encodeURIComponent(KEY), { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: '{}' }, 5000)
      .catch(noop).then(function () { setTimeout(pollStatus, 800); });
  }
  function pushBox() {
    var box = el('span', { className: 'rh-push', hidden: '' }, [
      el('span', { className: 'rh-push-left', role: 'timer', 'aria-live': 'off' }),
      el('button', { type: 'button', className: 'rh-push-now', text: '今すぐ送る', title: '「通知まで」の秒数を待たずに、担当のエージェントへ今すぐ通知します' })
    ]);
    box.querySelector('.rh-push-now').addEventListener('click', pushNow);
    pushEls.push(box);
    return box;
  }

  function itemOut(id) {
    var e = entry(id);
    var r = has(byId, id) ? byId[id] : null;
    var out = {
      id: id, '番号': r && r.no || '', '型': r ? KIND_LABEL[r.kind] : '', '持ち主': r ? r.owner : '', 'エージェント': r ? r.agent : 'other', '案': r ? r.name : id, '判断': labelOf(e.choice),
      '選んだ': r && /^opt-/.test(e.choice || '') ? (r.options.filter(function (o) { return 'opt-' + o.letter === e.choice; })[0] || {}).text || '' : '',
      'コメント': e.note || '', '時刻': e.time || '',
      'ピン': e.pins.map(function (p) {
        return { n: p.n, '画像': p.cap, src: p.src, x: round(p.x), y: round(p.y), '文': p.text };
      })
    };
    // コメントの欄で文を打っている途中の保存。サーバーは、欄から離れるまで担当のエージェントへの通知を待つ
    if (typing[id]) out['書いている'] = true;
    return out;
  }
  // コメントの欄で文を打っているカード。欄から離れたら外し、その時点の文を保存し直す。
  // 打つたびの保存で、書きかけの文が担当のエージェントに通知されないようにする（2026-12-11 の依頼者の決定）
  var typing = dict();
  function typingStart(id) { if (id) typing[id] = true; }
  function typingEnd(id) {
    if (!id || !typing[id]) return;
    delete typing[id];
    changed(id);
  }
  // JSON でコピー（予備の返し方）は、判断・コメント・ピンのどれかがある案だけ
  function itemsOut() {
    var out = [];
    recs.forEach(function (r) { if (hasInput(data[r.id])) out.push(itemOut(r.id)); });
    return out.concat(orphans);
  }
  function docOut(ids) {
    return {
      page: document.title || textOf(document.querySelector('h1')), key: KEY, updated: new Date().toISOString(),
      items: ids ? ids.map(itemOut) : itemsOut()
    };
  }
  function fromItem(it) {
    return normalize({
      choice: FROM_LABEL[it['判断']] || (typeof it['判断'] === 'string' && it['判断'] && it['判断'].length <= 10 ? 'opt-' + it['判断'] : null),
      note: typeof it['コメント'] === 'string' ? it['コメント'] : '',
      time: typeof it['時刻'] === 'string' && it['時刻'] ? it['時刻'] : null,
      pins: (Array.isArray(it['ピン']) ? it['ピン'] : []).filter(function (p) { return p && typeof p === 'object'; }).map(function (p) {
        return { n: p.n, src: p.src, cap: p['画像'], x: p.x, y: p.y, text: p['文'] };
      })
    });
  }
  function feedbackUrl() { return API + 'feedback?key=' + encodeURIComponent(KEY); }
  function timedFetch(url, opts, ms) {
    var ctl = window.AbortController ? new AbortController() : null;
    var t = setTimeout(function () { if (ctl) ctl.abort(); }, ms);
    return fetch(url, Object.assign({ cache: 'no-store', signal: ctl ? ctl.signal : undefined }, opts || {}))
      .then(function (r) { clearTimeout(t); return r; }, function (e) { clearTimeout(t); throw e; });
  }

  // まだ保存先に届いていない案。閉じても次に開いたとき送れるよう、控えに残す
  var dirty = dict();
  (load('unsent', []) || []).forEach(function (id) { if (typeof id === 'string') dirty[id] = true; });
  function storeDirty() { store('unsent', Object.keys(dirty)); }
  function newer(a, b) { return (a && a.time || '') > (b && b.time || ''); }

  // 保存先の 1 件を手元に合わせる。時刻の新しいほうを採る（2 つのタブ・端末で消し合わないように）
  function mergeItem(it) {
    if (!it || typeof it !== 'object' || typeof it.id !== 'string') return false;
    if (!has(byId, it.id)) return false;
    var e;
    try { e = fromItem(it); } catch (err) { return false; }
    if (!has(data, it.id) || newer(e, data[it.id])) { data[it.id] = e; delete dirty[it.id]; return true; }
    if (newer(data[it.id], e)) dirty[it.id] = true;
    return true;
  }
  var docUpdated = '';
  function applyDoc(doc) {
    var list = doc && Array.isArray(doc.items) ? doc.items : [];
    orphans = [];
    var seen = dict();
    list.forEach(function (it) {
      if (mergeItem(it)) seen[it.id] = true;
      else if (it && typeof it === 'object') orphans.push(it); // ページに無い案・読めない項目は、消さずに残す
    });
    // 手元にだけある入力（保存先に無い・止まっている間に書いた）は送る
    Object.keys(data).forEach(function (id) { if (has(byId, id) && !seen[id] && data[id].time) dirty[id] = true; });
    if (doc && doc.updated) lastSaved = new Date(doc.updated);
    docUpdated = doc && doc.updated || '';
    store('entries', data);
    storeDirty();
  }

  // 判断・コメント・ピンが変わるたびに呼ぶ
  function changed(id) {
    if (id) {
      ensure(id).time = new Date().toISOString();
      dirty[id] = true;
    }
    store('entries', data);
    storeDirty();
    if (mode === 'api') {
      clearTimeout(saveTimer);
      if (saveState !== 'error') saveState = 'pending';
      saveTimer = setTimeout(flush, SAVE_DELAY);
    }
    renderSave();
  }
  function flush() {
    clearTimeout(saveTimer);
    saveTimer = 0;
    if (mode !== 'api') return;
    if (inflight) { again = true; return; }
    var ids = Object.keys(dirty).filter(function (id) { return has(byId, id); });
    if (!ids.length) { if (saveState !== 'error') saveState = lastSaved ? 'saved' : 'idle'; renderSave(); return; }
    var sent = dict();
    ids.forEach(function (id) { sent[id] = entry(id).time; });
    var out = docOut(ids);
    inflight = true;
    saveState = 'saving';
    renderSave();
    timedFetch(feedbackUrl(), {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(out)
    }, 8000).then(function (r) {
      if (r.status === 400 || r.status === 413) { var bad = new Error('rejected'); bad.rejected = r.status; throw bad; }
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json().catch(function () { return null; });
    }).then(function (doc) {
      inflight = false;
      tries = 0;
      // 送ったあとに変わっていない案だけ、届いた印を付ける
      ids.forEach(function (id) { if (entry(id).time === sent[id]) delete dirty[id]; });
      // 保存先が返した全体（ほかのタブの入力も入っている）を手元に合わせる
      if (doc && Array.isArray(doc.items)) {
        applyDoc(doc);
        repaintAll();
      }
      else ids.forEach(function (id) { if (has(byId, id)) repaint(byId[id]); }); // 「✓ 保存しました」に替える
      storeDirty();
      lastSaved = new Date();
      saveState = 'saved';
      renderSave();
      // サーバーは保存の 3 秒後に、通知を送るか待つかを決める。そのすぐあとに読み、ヘッダーの残りの秒数を早く出す
      clearTimeout(pushPoll);
      pushPoll = setTimeout(pollStatus, 3400);
      if (again || Object.keys(dirty).length) { again = false; flush(); }
    }).catch(function (err) {
      inflight = false;
      again = false;
      if (err && err.rejected) {
        // 大きすぎる・形が合わない。送り直しても通らないので止めて知らせる
        saveState = 'rejected';
        rejectedStatus = err.rejected;
        renderSave();
        return;
      }
      tries += 1;
      saveState = 'error';
      renderSave();
      // 失敗したら間を空けて送り直す（1.5 秒から倍々、最大 15 秒）
      saveTimer = setTimeout(flush, Math.min(15000, 1500 * Math.pow(2, tries - 1)));
    });
  }
  // 閉じる直前・隠れる直前に、届いていない分だけを送る。送り直しの予約は消さない（画面に戻ったら続ける）
  function flushOnLeave() {
    if (mode !== 'api') return;
    var ids = Object.keys(dirty).filter(function (id) { return has(byId, id); });
    if (!ids.length) return;
    var body = JSON.stringify(docOut(ids));
    // keepalive の本文は合計 64KiB まで。超えるなら控えに任せ、次に開いたとき送る
    if (body.length > 60000) return;
    try {
      fetch(feedbackUrl(), { method: 'PUT', keepalive: true, headers: { 'Content-Type': 'application/json' }, body: body }).catch(noop);
    } catch (e) { /* 控えは localStorage に残っている */ }
  }
  function onVisible() {
    if (document.visibilityState !== 'visible' || mode !== 'api' || inflight || saveTimer) return;
    if (Object.keys(dirty).length) flush();
  }

  // ---- 質問箱の「聞きたい」への答え ----
  // エージェントは scripts/reply.py で feedback/<key>.replies.json に { id: { text, time } } を書く。
  // ページは聞きたいが残っている間だけ数秒おきに読み、答えが届いたら選べる状態に戻す
  var replies = dict();
  var replyTimer = 0;
  function renderReply(rec) {
    var r = has(replies, rec.id) ? replies[rec.id] : null;
    if (!r || !r.text || (entry(rec.id).choice === 'ask' && r.time <= entry(rec.id).time)) { if (rec.replyEl) rec.replyEl.hidden = true; return; }
    if (!rec.replyEl) {
      rec.replyEl = el('div', { className: 'rh-reply', role: 'status', 'data-agent-label': nameJoin(rec.agentName) + 'の答え' });
      var after = rec.answerEl || rec.el.querySelector('h1, h2, h3, h4');
      after.parentNode.insertBefore(rec.replyEl, after.nextSibling);
    }
    rec.replyEl.textContent = '';
    var q = entry(rec.id).note;
    if (q) rec.replyEl.appendChild(el('span', { className: 'rh-reply-q', text: '質問: ' + q }));
    rec.replyEl.appendChild(el('span', { className: 'rh-reply-a', text: r.text }));
    rec.replyEl.hidden = false;
  }
  // Watcher output is notification, not proof that the model read or started work.
  var agentStatus = dict();
  var statusTimer = 0;
  function ownerStatus(rec) { return agentStatus[rec.owner] || {}; }
  // 知らせが届かなかった理由（serve.py の _reason）。依頼者が次に何をすればよいかが分かる言い方にする
  // 帯の行とカードに出す短い理由。帯の見出しで「何をするか」を言うので、ここには起きたことだけを書く
  var WHY = {
    gone: 'ターミナルが閉じています',
    prompt: 'チャットが許可の確認で止まっています',
    slow: '通知のコマンドが時間内に終わりませんでした',
    tool: '通知のコマンドが見つかりません',
    other: '通知のコマンドがエラーを返しました'
  };
  function whyText(st) { return WHY[st.reason] || WHY.other; }
  // どのチャットに伝えればよいか。登録したときの端末の名前、無ければ作業していたフォルダ
  function chatOf(rec) {
    var place = ownerStatus(rec).place || {};
    if (place.label) return '「' + place.label + '」のチャット';
    return (place.folder ? nameJoin(place.folder) + 'で作業している' + lead(rec.agentName) : '') + nameJoin(rec.agentName) + 'のチャット';
  }
  // 理由のあとに続ける、送り直すかの一言。帯の行とカードで同じにする（gone では serve.py が送り直さず retrying は false）
  function retryText(st) {
    // 確認で止まっているときは、伝えることは無い。確認に答えれば、次の送り直しで届く
    if (st.reason === 'prompt') return '。確認に答えれば、10 分以内に自動で再送します';
    return st.retrying ? '。あとで自動で再送します' : '';
  }
  // カードの文: 理由・送り直すか・伝える先
  function failHint(rec, st) {
    if (st.reason === 'prompt') return '。' + chatOf(rec) + 'が許可の確認で止まっています' + retryText(st);
    return '。' + whyText(st) + retryText(st) + '。' + chatOf(rec) + 'で「質問箱を見て」と伝えてください';
  }
  // 帯の 1 行に出す、伝える先の名前。登録したときの端末の名前、無ければ作業していたフォルダ
  function chatName(rec) {
    var place = ownerStatus(rec).place || {};
    return place.label || ((place.folder ? nameJoin(place.folder) + 'の' + lead(rec.agentName) : '') + rec.agentName);
  }
  var SAY = '質問箱を見て';
  // いまの答え（版）が、知らせを送ったのに届かなかったか
  function undelivered(rec) {
    var st = ownerStatus(rec), e = entry(rec.id);
    return mode === 'api' && !!e.time && !has(dirty, rec.id) && (st.failed || {})[rec.id] === e.time
      && (st.notified || {})[rec.id] !== e.time && ((st.read || {})[rec.id] || {}).version !== e.time;
  }
  // 手応えの短い文（text）と、詳しい説明（title）
  function receipt(rec) {
    if (mode !== 'api') return { text: canStore ? 'このブラウザに保存しました' : '保存できません' };
    if (has(dirty, rec.id)) return { text: '保存しています' };
    var status = ownerStatus(rec), version = entry(rec.id).time;
    var read = (status.read || {})[rec.id];
    if (read && read.version === version) return { text: '✓ 保存しました。' + nameJoin(rec.agentName) + 'が読みました' };
    if ((status.notified || {})[rec.id] === version) return { text: '✓ 保存しました。' + nameJoin(rec.agentName) + 'に通知しました' };
    return { text: '✓ 保存しました' };
  }
  function deadlineText(rec) {
    if (rec.kind === 'approve') return '返事が無ければ、' + nameJoin(rec.agentName) + 'は進めません';
    if (!rec.defaultOpt) return '';
    // 棚上げ中と、棚上げのあいだに過ぎた期限では、担当は進まない（deadlines.py と同じ）
    if (rec.shelved) return '棚上げ中なので、返事が無くても' + lead(rec.agentName) + nameJoin(rec.agentName) + 'は進めません';
    if (Date.parse(rec.dueAt) <= Date.parse(backOf(rec)))
      return '棚上げのあいだに期限が過ぎました。返事があるまで' + lead(rec.agentName) + nameJoin(rec.agentName) + 'は進めません';
    var valid = rec.kind === 'decide' && rec.options.some(function (o) { return o.letter === rec.defaultOpt; });
    var zoned = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(rec.dueAt);
    var day = rec.dueAt.slice(0, 10);
    var calendar = new Date(day + 'T00:00:00Z');
    var validDay = !isNaN(calendar.getTime()) && calendar.toISOString().slice(0, 10) === day && day.slice(0, 4) !== '0000';
    var due = zoned && validDay ? Date.parse(rec.dueAt) : NaN;
    var e = entry(rec.id);
    if (valid && isFinite(due) && Date.now() >= due && !e.choice && !e.note && !e.pins.length) {
      var started = (ownerStatus(rec).defaults || {})[rec.id];
      if (started && started.due === rec.dueAt && started.default === rec.defaultOpt && started.startedAt)
        return '期限が過ぎました。' + nameJoin(rec.agentName) + 'が ' + rec.defaultOpt + ' で進めています';
      return '期限が過ぎました。' + nameJoin(rec.agentName) + 'は ' + rec.defaultOpt + ' で進めてよい状態です。着手した記録はまだありません';
    }
    // 期限を読めないときと、候補が選択肢に無いときもここに来るので、理由は書かず、起きることだけを書く
    if (!valid || !isFinite(due)) return '返事があるまで' + lead(rec.agentName) + nameJoin(rec.agentName) + 'は進めません' + (valid ? '。返事が無いときの候補は ' + rec.defaultOpt + ' です' : '');
    return nameJoin(rec.due || rec.dueAt) + 'までに返事が無ければ、' + nameJoin(rec.agentName) + 'が ' + rec.defaultOpt + ' で進めます';
  }
  var statusSig = '';
  function pollStatus() {
    clearTimeout(statusTimer);
    if (mode !== 'api') return;
    timedFetch(API + 'status?key=' + encodeURIComponent(KEY), {}, 5000).then(function (r) {
      if (!r.ok) throw new Error('status unavailable');
      return r.json();
    }).then(function (doc) {
        pushAt = typeof doc.pushAt === 'number' ? doc.pushAt : null;
        renderPush();
        if (Array.isArray(doc.shelf)) setShelf(doc.shelf);
        return doc.owners || dict();
      })
      .catch(function () { return dict(); }).then(function (owners) {
        // 3 秒ごとに全部のカードを描き直すと重いので、担当の様子か期限の文が変わったときだけ描き直す
        var sig = JSON.stringify(owners);
        agentStatus = owners;
        paintUnrouted();
        if (sig !== statusSig || recs.some(function (r) { return r.defaultEl && r.defaultEl.textContent !== deadlineText(r); })) {
          statusSig = sig;
          repaintAll();
        }
        statusTimer = setTimeout(pollStatus, 3000);
      });
  }
  // 答えるカードの担当が知らせ先を登録していなければ、保存しても担当のセッションには届かない。黙って待たせないよう帯で伝える
  function paintUnrouted() {
    var note = bar && bar.querySelector('.rh-unrouted');
    if (!note) return;
    var cards = actives().filter(function (r) { return r.kind !== 'report'; });
    var lost = mode === 'api' ? cards.filter(function (r) { return !r.owner || !(agentStatus[r.owner] || {}).registered; }) : [];
    // 送ったのに届かなかった答え。伝える先（チャット）ごとに 1 行にまとめる
    var byChat = dict(), chats = [];
    var failedList = cards.filter(undelivered), failed = failedList.length;
    failedList.forEach(function (r) {
      var name = chatName(r);
      if (!byChat[name]) { byChat[name] = r; chats.push(name); }
    });
    // 通知は送れたが、一定時間たっても担当が読んでいない答え。送れたかだけでは、届いたかは分からない
    var unreadBy = dict(), unreadChats = [];
    var unreadList = cards.filter(function (r) {
      var e = entry(r.id);
      return mode === 'api' && !!e.time && !has(dirty, r.id) && !undelivered(r) && (ownerStatus(r).unread || {})[r.id] === e.time;
    }), unread = unreadList.length;
    unreadList.forEach(function (r) {
      var name = chatName(r);
      if (!unreadBy[name]) { unreadBy[name] = r; unreadChats.push(name); }
    });
    // 見出しで「何をするか」を 1 回だけ言い、行には伝える先・短い理由・コピーのボタンを並べる
    var blocks = [];
    if (unread) blocks.push({
      head: 'まだ読まれていない' + countText(unreadList) + 'あります。',
      sub: '担当のエージェントに通知は送りました。下のチャットで「' + SAY + '」と伝えてください。',
      rows: unreadChats.map(function (name) { return { name: name, why: '', copy: true }; })
    });
    // 送れなかった答えは、読まれていない答えより先に出す
    if (failed) blocks.unshift({
      head: '届いていない' + countText(failedList) + 'あります。',
      // 全部が許可の確認で止まっているなら、伝えることは無い。確認に答えてもらう
      sub: chats.every(function (name) { return ownerStatus(byChat[name]).reason === 'prompt'; })
        ? '下のチャットで許可の確認に答えてください。' : '下のチャットで「' + SAY + '」と伝えてください。',
      rows: chats.map(function (name) {
        var st = ownerStatus(byChat[name]);
        return { name: name, why: whyText(st) + retryText(st), copy: st.reason !== 'prompt' };
      })
    });
    // 登録が無いと、どのチャットかはカードに書かれた名前（data-review-agent-name）でしか分からない
    var lostNames = [];
    lost.forEach(function (r) { var n = nameJoin(r.agentName).trim(); if (lostNames.indexOf(n) < 0) lostNames.push(n); });
    if (lost.length) blocks.push({
      head: lost.length === cards.length ? '通知先が登録されていません。' : '通知先が登録されていないカードが ' + lost.length + ' 件あります。',
      sub: '答えても通知は届きません。答えたら、下のエージェントのチャットで「' + SAY + '」と伝えてください。',
      rows: lostNames.map(function (name) { return { name: name, why: '', copy: true }; })
    });
    // 3 秒ごとの描き直しで、変わっていない帯を作り直さない（読み上げとボタンのフォーカスを保つ）
    var sig = JSON.stringify(blocks);
    note.hidden = !blocks.length;
    note.toggleAttribute('data-alert', failed + unread > 0);
    if (note.getAttribute('data-sig') === sig) return;
    note.setAttribute('data-sig', sig);
    note.replaceChildren.apply(note, blocks.map(function (b) {
      return el('div', { className: 'rh-unrouted-block' }, [
        el('p', { className: 'rh-unrouted-head' }, [el('b', { text: b.head }), el('span', { className: 'rh-unrouted-sub', text: b.sub })])
      ].concat(b.rows.map(function (row) {
        return el('div', { className: 'rh-unrouted-row' }, [
          el('span', { className: 'rh-unrouted-name', text: row.name }),
          row.why ? el('span', { className: 'rh-unrouted-why', text: row.why }) : null,
          row.copy ? copyButton() : null
        ]);
      })));
    }));
  }
  // 「聞きたい」は答えではなく質問なので、分けて数える（serve.py の Mac の通知と同じ数え方）
  function countText(list) {
    var asks = list.filter(function (r) { return entry(r.id).choice === 'ask'; }).length, answers = list.length - asks;
    if (!asks) return '答えが ' + answers + ' 件';
    if (!answers) return '質問が ' + asks + ' 件';
    return '答え ' + answers + ' 件と質問 ' + asks + ' 件が';
  }
  function copyButton() {
    var b = el('button', { type: 'button', className: 'rh-unrouted-copy', text: 'コピー', title: '「' + SAY + '」をコピーします' });
    b.addEventListener('click', copySay);
    return b;
  }
  function copySay() {
    var done = function () { toast('「' + SAY + '」をコピーしました。チャットに貼ってください'); };
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(SAY).then(done, function () { fallbackCopy(SAY, done); });
    else fallbackCopy(SAY, done);
  }
  function asking() { return recs.some(function (r) { return entry(r.id).choice === 'ask'; }); }
  function pollReplies() {
    clearTimeout(replyTimer);
    replyTimer = 0;
    if (mode !== 'api') return;
    timedFetch(API + 'replies?key=' + encodeURIComponent(KEY), {}, 5000).then(function (r) {
      return r.ok ? r.json() : {};
    }).then(function (doc) {
      replies = dict();
      Object.keys(doc && typeof doc === 'object' ? doc : {}).forEach(function (id) {
        var v = doc[id];
        if (v && typeof v === 'object' && typeof v.text === 'string')
          replies[id] = { text: v.text, time: String(v.time || ''), options: v.options && typeof v.options === 'object' ? v.options : null };
      });
      recs.forEach(function (rec) {
        var e = entry(rec.id);
        var r = has(replies, rec.id) ? replies[rec.id] : null;
        var updated = applyOptionUpdates(rec, r);
        if (e.choice === 'ask' && r && r.time > (e.time || '')) {
          // 答えが届いた。聞きたいを外して、選び直せる状態に戻す
          e.choice = null;
          changed(rec.id);
          rec.el.setAttribute('data-open', '');
          toast(nameJoin(rec.agentName) + 'の答えが届きました' + (updated ? '。選択肢も変わりました' : '') + (rec.no ? '：' + rec.no : ''));
        } else if (updated) toast(nameJoin(rec.agentName) + 'が選択肢を変えました' + (rec.no ? '：' + rec.no : ''));
        repaint(rec);
      });
    }).catch(noop).then(function () {
      if (asking()) replyTimer = setTimeout(pollReplies, 4000);
    });
  }

  // 帯に「読み直す」を 1 つだけ出す
  function askReload(text) {
    if (stale) return;
    stale = true;
    var b = el('p', { className: 'rh-stale', role: 'status' }, [
      document.createTextNode(text),
      el('button', { type: 'button', className: 'rh-btn', text: '読み直す' })
    ]);
    b.querySelector('button').addEventListener('click', reloadPage);
    bar.appendChild(b);
  }
  // 片付けた欄の中のカードが、保存先を読んだあとで答えていないと分かった（ほかの端末で取り消した）。
  // 開いたときに欄から出せなかったので、読み直してもらう（読み直すと控えも新しくなり、欄から出る）
  function checkHidden() {
    if (pasts().some(function (r) { return r.el.closest('[data-review-tidied]') && !isAnswered(entry(r.id)); }))
      askReload('「片付けたカード」の中に、' + notYet() + 'の' + noun() + 'があります。');
  }
  // 担当がカードを足したら、手が止まっているときに自動で読み直す。
  // 書いている途中・保存の途中・見る画面や比べる画面（ピンの欄はこの中）を開いているあいだ・触ってから 5 秒は待つ
  var lastTouch = 0;
  function busy() {
    var a = document.activeElement;
    var typing = inField(a) && !/^(button|checkbox|radio|submit|reset|range|color|file)$/i.test(a.type || '');
    return typing || !!(shelfDialog && shelfDialog.open) || !!document.querySelector('[data-composing]') || !!overlay
      || !!saveTimer || inflight || tidyBusy || Object.keys(dirty).length > 0 || Date.now() - lastTouch < 5000;
  }
  function reloadWhenIdle() {
    if (busy()) setTimeout(reloadWhenIdle, 2000);
    else reloadPage();
  }
  // 読み直すときは、どこからでもこれを通す（送っていない答えを送り、見ていた所を控える）
  function reloadPage() {
    flushOnLeave();
    keepPlace();
    location.reload();
  }
  // 読み直しても同じ所を見ていられるよう、画面のいちばん上のカードと、その位置を控える。
  // 上にカードが増えても、そのカードの位置に戻す
  var PLACE = BASE + ':place';
  function keepPlace() {
    var top = barBottom();
    var mark = { y: window.scrollY };
    for (var i = 0; i < recs.length && !mark.id; i++) {
      var r = recs[i].el.offsetParent && recs[i].el.getBoundingClientRect();
      if (r && r.bottom > top) { mark.id = recs[i].id; mark.top = r.top; }
    }
    try {
      sessionStorage.setItem(PLACE, JSON.stringify(mark));
      history.scrollRestoration = 'manual';
    } catch (e) { /* 控えられなければ、ブラウザの戻し方に任せる */ }
  }
  function restorePlace() {
    var saved;
    try {
      saved = JSON.parse(sessionStorage.getItem(PLACE) || 'null');
      sessionStorage.removeItem(PLACE);
      history.scrollRestoration = 'auto';
    } catch (e) { saved = null; }
    // 見る画面などの URL で開いたときは、そちらの位置を優先する
    if (!saved || location.hash) return;
    // 目印のカードが無くなった・片付けの欄に入って隠れたときは、前と同じ高さに戻す
    var rec = has(byId, saved.id) && byId[saved.id].el.offsetParent ? byId[saved.id] : null;
    var put = function () { window.scrollTo(0, rec ? rec.el.getBoundingClientRect().top + window.scrollY - saved.top : saved.y || 0); };
    put();
    // カードの組み立てや写真の読み込みで高さが変わるので、描いたあとと読み込み終わりにも合わせる
    requestAnimationFrame(put);
    if (document.readyState === 'complete') setTimeout(put, 300);
    else window.addEventListener('load', put, { once: true });
  }
  ['keydown', 'pointerdown', 'input'].forEach(function (t) {
    document.addEventListener(t, function () { lastTouch = Date.now(); }, true);
  });

  // 開いたままにする使い方なので、ほかの端末の答えと、担当が足したカードを読み直す
  var refreshTimer = 0;
  var stale = false;
  var newCards = false;
  function refreshInbox() {
    clearTimeout(refreshTimer);
    if (document.visibilityState === 'visible' && mode === 'api' && !inflight) {
      timedFetch(feedbackUrl(), {}, 5000).then(function (r) { return r.ok ? r.json() : null; }).then(function (doc) {
        // 保存先が前に読んだときから変わっていなければ、描き直さない
        if (doc && !(doc.updated && doc.updated === docUpdated)) {
          applyDoc(doc); repaintAll(); checkHidden();
        }
        if (Object.keys(dirty).length) flush();
      }).catch(noop);
      if (!newCards) {
        timedFetch(location.pathname + location.search, {}, 5000).then(function (r) { return r.ok ? r.text() : ''; }).then(function (txt) {
          if (!txt) return;
          var ids = (txt.match(/data-review-id="[^"]*"/g) || []).length;
          if (ids !== document.querySelectorAll('[data-review-id]').length) {
            newCards = true;
            askReload('新しいカードがあります。操作が止まったら、自動で読み直します。');
            reloadWhenIdle();
          }
        }).catch(noop);
      }
    }
    refreshTimer = setTimeout(refreshInbox, 30000);
  }

  var retryTimer = 0;
  function hasApi() { return !!(API && window.fetch && location.protocol !== 'file:'); }
  // 保存先が答えるかを確かめ、保存してある内容を読む
  function fetchDoc() {
    return timedFetch(API + 'ping', {}, 3000).then(function (r) {
      if (!r.ok) throw new Error('no api');
      return r.json();
    }).then(function (j) {
      if (!j || j.ok !== true) throw new Error('no api');
      return timedFetch(feedbackUrl(), {}, 5000);
    }).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    });
  }
  // first: はじめに読みかけた内容（init が片付けた欄を確かめるために先に読む）。無ければ読み直す
  function connect(first) {
    if (!hasApi()) { setMode('local'); return; }
    clearTimeout(retryTimer);
    (first || fetchDoc()).then(function (doc) {
      applyDoc(doc);
      checkHidden();
      saveState = lastSaved ? 'saved' : 'idle';
      repaintAll();
      setMode('api');
      if (Object.keys(dirty).length) flush();
      pollReplies();
      pollStatus();
      if (!refreshTimer) refreshTimer = setTimeout(refreshInbox, 30000);
    }).catch(function () {
      // ページはサーバーから開いたのに保存先が答えない。サーバーが止まっている
      setMode('local', true);
      // 保存先が後から立ち上がったときのために、ときどき確かめ直す
      retryTimer = setTimeout(connect, 10000);
    });
  }
  var down = false; // local のうち、保存先が止まっているほう（保存先の無いページではない）
  function serverDown() { return mode === 'local' && down; }
  var LOCAL = 'サーバーから開いたページではないため、入力はこのブラウザにだけ保存されます。答え終わったら、「コメントを JSON でコピー」を押して、チャットに貼ってください。';
  var DOWN = '質問箱のサーバーが止まっています。答えはこのブラウザに保存し、サーバーが再起動したら自動で送ります。急ぐときは、担当のエージェントのチャットで、サーバーを起動するよう伝えてください。';
  function setMode(m, stopped) {
    mode = m;
    down = !!stopped;
    if (bar) bar.setAttribute('data-rh-mode', m);
    html.setAttribute('data-rh-save-mode', m);
    renderSave();
    paintTidy();
    paintShelf();
  }

  // ---- 棚上げ ----
  // 話題ごとに、まだ答えていない数・通知・期限から外す。カードは消さず、ページの下の「棚上げ中」から見られる。
  // 棚上げした話題はサーバーが持つ（<キー>.shelf.json）。開いた直後にちらつかないよう、手元にも控えを持つ
  var shelf = [];       // 棚上げ中の話題 { topic, reason, until, at }
  var backs = [];       // 棚上げから戻った話題
  var shelfSig = '';
  var shelfReady = false; // サーバーが棚上げに対応しているか。古い serve.py では、棚上げのボタンを出さない
  var peeking = dict(); // 棚上げ中のまま、カードを表示している話題
  var shelfBox = null, shelfJump = null, shelfDialog = null;
  function dayText(iso) {
    var m = /^(\d+)-(\d+)-(\d+)$/.exec(iso || '');
    if (!m) return '';
    return (+m[1] === new Date().getFullYear() ? '' : +m[1] + ' 年 ') + +m[2] + ' 月 ' + +m[3] + ' 日';
  }
  function untilText(s) { return s.until ? dayText(s.until) + 'に戻す' : '自分が戻すまで'; }
  function inTopic(topic) { return numbered().filter(function (r) { return r.topic === topic; }); }
  function waiting(list) { return list.filter(function (r) { return r.kind !== 'report' && !isAnswered(entry(r.id)); }); }
  function setShelf(list) {
    var sig = JSON.stringify(list);
    if (shelfReady && sig === shelfSig) return;
    var first = !shelfReady;
    shelfReady = true;
    shelfSig = sig;
    store('shelf', list);
    applyShelf(list);
    // 手元に控えが無いまま、棚上げ中のカードを指して開いたとき。開いたあとで棚上げ中だと分かっても、カードは出したままにする
    if (first && linked && linked.shelved && !peeking[linked.topic]) scrollToCard(linked, true);
  }
  // カードを止めている、棚上げ中の話題の名前。serve.py の _held_by と同じ決め方にする。
  // 見出しの言葉が変わっても止まったままになるよう、話題の名前より先に、棚上げしたときのカードの ID で見る
  function heldBy(r) {
    var s = shelf.filter(function (x) { return (x.cards || []).indexOf(r.id) >= 0; })[0] || shelf.filter(function (x) { return x.topic === r.ownTopic; })[0];
    return s ? s.topic : '';
  }
  // 棚上げから戻った時刻。棚上げしたことが無ければ空
  function backOf(r) {
    return backs.filter(function (x) { return x.topic === r.ownTopic || (x.cards || []).indexOf(r.id) >= 0; }).map(function (x) { return x.back; }).sort().pop() || '';
  }
  function applyShelf(list) {
    // カードを全部片付けた話題も出す。出さないと戻せず、あとから足したカードが気付かないうちに隠れる
    shelf = list.filter(function (s) { return !s.back; });
    backs = list.filter(function (s) { return s.back; });
    var on = dict();
    shelf.forEach(function (s) { on[s.topic] = true; });
    Object.keys(peeking).forEach(function (t) { if (!on[t]) delete peeking[t]; });
    recs.forEach(function (r) {
      var held = r.past ? '' : heldBy(r);
      r.topic = held || r.ownTopic;
      r.shelved = !!held;
    });
    repaintAll();
    paintShelf();
    updateInView();
    paintProgress();
  }
  function paintShelf() {
    var hidden = function (r) { return r.shelved && !peeking[r.topic]; };
    recs.forEach(function (r) { r.el.classList.toggle('rh-shelved', hidden(r)); });
    Array.prototype.forEach.call(document.querySelectorAll('section, .rh-section'), function (sec) {
      var mine = numbered().filter(function (r) { return r.section === sec; });
      if (!mine.length) return;
      sec.classList.toggle('rh-shelved', mine.every(hidden));
      paintShelfButtons(sec, mine);
    });
    progressEls.forEach(function (nav) {
      Array.prototype.forEach.call(nav.querySelectorAll('.rh-seg'), function (b) { b.hidden = byId[b.dataset.id].shelved; });
      Array.prototype.forEach.call(nav.querySelectorAll('.rh-pgroup'), function (g) {
        var left = g._recs.filter(function (r) { return !r.shelved; }).length;
        g.hidden = !left;
        g.style.setProperty('--rh-pgroup-n', String(left || 1));
      });
    });
    // 隠れたカードに数字キーで答えが入らないよう、「いまの案」から外す
    if (inView && hidden(inView)) inView = null;
    if (curRec && hidden(curRec)) { navAt = 0; setCurrent(null); }
    shelfJump.hidden = !shelf.length;
    shelfJump.textContent = '棚上げ ' + shelf.length + ' 件';
    paintShelfBox();
  }
  // 節の見出しの右に、話題ごとの「棚上げ」のボタンを出す
  function paintShelfButtons(sec, mine) {
    var h = sec.querySelector(':scope > h2, :scope > h1');
    if (!h) return;
    var topics = [];
    if (shelfReady && mode === 'api') waiting(mine).forEach(function (r) {
      if (!r.shelved && r.topic && topics.indexOf(r.topic) < 0) topics.push(r.topic);
    });
    var slot = h.querySelector('.rh-shelf-slot');
    if (!slot) {
      if (!topics.length) return;
      slot = h.appendChild(el('span', { className: 'rh-shelf-slot' }));
    }
    var sig = topics.join('\n');
    if (slot.getAttribute('data-sig') === sig) return;
    slot.setAttribute('data-sig', sig);
    slot.replaceChildren.apply(slot, topics.map(function (t) {
      var b = el('button', { type: 'button', className: 'rh-btn rh-shelf-btn', title: '「' + t + '」を棚上げする　Z', 'aria-label': '「' + t + '」を棚上げする',
        text: topics.length > 1 ? '「' + t + '」を棚上げ' : '棚上げ' });
      b.addEventListener('click', function () { openShelfDialog(t); });
      return b;
    }));
  }
  // ページの下の「棚上げ中」。最後の節の後ろに置く。section にすると、最初の節の見た目の指定（:first-of-type）がずれるので div にする
  function buildShelfBox() {
    shelfBox = el('div', { className: 'rh-shelf', id: 's-shelf', role: 'region', 'aria-label': '棚上げ中の話題', tabindex: '-1', hidden: '' });
    var last = numbered()[numbered().length - 1];
    var at = last && (last.section || last.el);
    if (at) at.parentNode.insertBefore(shelfBox, at.nextSibling);
    else document.body.appendChild(shelfBox);
  }
  function paintShelfBox() {
    // 画面を動かすたびに呼ばれるので、変わったときだけ作り直す（ボタンのフォーカスを保つ）
    var sig = JSON.stringify(shelf.map(function (s) { return [s, !!peeking[s.topic], inTopic(s.topic).length, waiting(inTopic(s.topic)).length]; }));
    if (shelfBox.getAttribute('data-sig') === sig) return;
    shelfBox.setAttribute('data-sig', sig);
    shelfBox.hidden = !shelf.length;
    shelfBox.replaceChildren.apply(shelfBox, [el('h2', { text: '棚上げ中' })].concat(shelf.map(function (s) {
      var button = function (text, cls, run) {
        var b = el('button', { type: 'button', className: 'rh-btn' + cls, text: text });
        b.addEventListener('click', run);
        return b;
      };
      return el('div', { className: 'rh-shelf-item', 'data-topic': s.topic }, [
        el('div', { className: 'rh-shelf-text' }, [
          el('p', { className: 'rh-shelf-topic' }, [
            el('b', { text: s.topic }),
            el('span', { text: notYet() + ' ' + waiting(inTopic(s.topic)).length + ' 件' }),
            el('span', { text: untilText(s) })
          ]),
          el('p', { className: 'rh-shelf-reason', text: s.reason || '' })
        ]),
        el('div', { className: 'rh-shelf-acts' }, [
          !inTopic(s.topic).length ? null : button(noun() + (peeking[s.topic] ? 'を隠す' : 'を表示'), '', function () {
            if (peeking[s.topic]) { delete peeking[s.topic]; paintShelf(); } else scrollToCard(inTopic(s.topic)[0], true);
          }),
          button('理由と日付を変更', '', function () { openShelfDialog(s.topic, s); }),
          button('今すぐ戻す', ' rh-shelf-go', function () {
            var first = inTopic(s.topic)[0];
            putShelf({ topic: s.topic, back: true }).then(function () {
              toast('「' + s.topic + '」を戻しました');
              if (first) scrollToCard(first, true);
            }, function () { toast('戻せませんでした。もう一度押してください'); });
          })
        ])
      ]);
    })));
  }
  function putShelf(body) {
    return timedFetch(API + 'shelf?key=' + encodeURIComponent(KEY), {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
    }, 8000).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    }).then(function (doc) { setShelf(doc.topics || []); });
  }
  function dayAfter(n) {
    var d = new Date();
    d.setDate(d.getDate() + n);
    return d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2);
  }
  // 棚上げする理由と戻す時期を書く窓。now があれば、棚上げ中の話題の理由と時期を変える
  function openShelfDialog(topic, now) {
    var reason = el('textarea', { rows: '2', required: '', maxlength: '500', placeholder: '例: 来月の試食会の準備を先にするため' });
    var byDate = el('input', { type: 'radio', name: 'rh-shelf-when' });
    var byHand = el('input', { type: 'radio', name: 'rh-shelf-when' });
    var date = el('input', { type: 'date', min: dayAfter(1), 'aria-label': '戻す日' });
    reason.value = now ? now.reason || '' : '';
    date.value = now && now.until || dayAfter(30);
    byDate.checked = !now || !!now.until;
    byHand.checked = !byDate.checked;
    var when = function () { date.disabled = byHand.checked; date.required = byDate.checked; };
    when();
    byDate.addEventListener('change', when);
    byHand.addEventListener('change', when);
    reason.addEventListener('input', function () { reason.setCustomValidity(''); });
    var cancel = el('button', { type: 'button', className: 'rh-btn', text: 'キャンセル' });
    cancel.addEventListener('click', function () { shelfDialog.close(); });
    var form = el('form', {}, [
      el('h2', { text: '「' + topic + '」を棚上げ' }),
      el('p', { className: 'rh-shelf-effect', text: notYet() + 'の ' + waiting(inTopic(topic)).length + ' 件を、件数・通知・期限から外します。' + noun() + 'は消えません。' }),
      el('label', { className: 'rh-shelf-field' }, ['理由', reason]),
      el('fieldset', { className: 'rh-shelf-field' }, [
        el('legend', { text: '戻す時期' }),
        el('div', { className: 'rh-shelf-when' }, [el('label', {}, [byDate, '日付を指定']), date]),
        el('label', { className: 'rh-shelf-when' }, [byHand, '自分が戻すまで'])
      ]),
      el('div', { className: 'rh-shelf-acts' }, [cancel, el('button', { type: 'submit', className: 'rh-btn rh-shelf-go', text: now ? '変更する' : '棚上げする' })])
    ]);
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      if (!reason.value.trim()) { reason.setCustomValidity('理由を入力してください'); reason.reportValidity(); return; }
      putShelf({ topic: topic, reason: reason.value.trim(), until: byDate.checked ? date.value : null }).then(function () {
        shelfDialog.close();
        toast(now ? '「' + topic + '」の理由と時期を変更しました' : '「' + topic + '」を棚上げしました。ページの下の「棚上げ中」から戻せます');
      }, function () { toast((now ? '変更' : '棚上げ') + 'できませんでした。もう一度押してください'); });
    });
    if (!shelfDialog) shelfDialog = document.body.appendChild(el('dialog', { className: 'rh-shelf-dialog' }));
    shelfDialog.replaceChildren(form);
    shelfDialog.showModal();
    reason.focus();
  }

  // ---- 片付け ----
  // 答えたカードを、serve.py がページの下の「片付けたカード」へ移す。担当のセッションが閉じていても片付く。
  // 押し間違えで並びが変わらないよう、3 秒以内に 2 回押して確定する
  var tidyArmed = 0;
  var tidyBusy = false;
  function tidyable() {
    return numbered().filter(function (r) { return isAnswered(entry(r.id)) && !r.el.hasAttribute('data-rh-lifted'); });
  }
  var tidyBtn = null;
  function paintTidy() {
    var b = tidyBtn;
    if (!b) return;
    var n = tidyable().length;
    b.hidden = mode !== 'api' || !n;
    b.disabled = tidyBusy;
    b.toggleAttribute('data-armed', !!tidyArmed);
    b.firstChild.textContent = tidyBusy ? '片付けています' : tidyArmed ? 'もう一度押すと片付けます' : '答えた ' + n + ' 件を片付ける';
  }
  function tidyClick() {
    if (tidyBusy) return;
    if (!tidyArmed) {
      tidyArmed = setTimeout(function () { tidyArmed = 0; paintTidy(); }, 3000);
      paintTidy();
      return;
    }
    clearTimeout(tidyArmed);
    tidyArmed = 0;
    tidyBusy = true;
    paintTidy();
    // サーバーは保存の中身で答え済みかを決めるので、届いていない答えを先に送り切る
    flush();
    var until = Date.now() + 8000;
    (function wait() {
      if (inflight || Object.keys(dirty).length) {
        if (Date.now() < until) { setTimeout(wait, 200); return; }
        // 送り切れていない答えがあるまま片付けると、保存先の古い答えで動かしてしまう
        tidyBusy = false;
        paintTidy();
        toast('答えをまだ保存できていません。保存できてからもう一度押してください');
        return;
      }
      timedFetch(API + 'tidy?key=' + encodeURIComponent(KEY), {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ page: location.pathname })
      }, 8000).then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (doc) { if (!r.ok) throw new Error(doc.error || 'HTTP ' + r.status); return doc; });
      }).then(function (doc) {
        var n = (doc.moved || []).length;
        if (!n) { tidyBusy = false; paintTidy(); toast('片付けられるカードはありませんでした'); return; }
        toast(n + ' 件を片付けました。読み直します');
        setTimeout(reloadPage, 600);
      }).catch(function (err) {
        tidyBusy = false;
        paintTidy();
        toast(/changed/.test(String(err && err.message)) ? 'ページが更新された直後だったため、片付けられませんでした。もう一度押してください' : '片付けられませんでした。もう一度押してください');
      });
    })();
  }
  // 片付けてカードが無くなった節は、見出しごと隠す。カードの無い文だけの節はそのまま
  function hideEmptiedSections() {
    var gone = [];
    Array.prototype.forEach.call(document.querySelectorAll('.rh-section'), function (sec) {
      var empty = !!sec.querySelector('.rh-grid') && !sec.querySelector('[data-review-id]');
      sec.classList.toggle('rh-emptied', empty);
      if (empty && sec.id) gone.push(sec.id);
    });
    Array.prototype.forEach.call(document.querySelectorAll('.rh-toc a[href^="#"]'), function (a) {
      a.hidden = gone.indexOf(a.getAttribute('href').slice(1)) >= 0;
    });
  }
  // 片付けた欄（data-review-tidied）は畳まれて見えない。答えていないカードが入っていたら（足す場所を間違えた）、
  // 隠れたまま答えが来なくならないよう、欄の前の節へ出して、ふつうのカードとして見せる。答えたかは保存と、このブラウザの控えで見る
  // 箱の中で、このブラウザの控えでは答えたと分からないカード
  function unsureInBox(box) {
    return box ? Array.prototype.filter.call(box.querySelectorAll('[data-review-id]'), function (n) {
      return !isAnswered(entry(n.dataset.reviewId));
    }) : [];
  }
  function liftHidden(doc) {
    var box = document.querySelector('[data-review-tidied]');
    if (!box) return;
    // 保存先と控えは、時刻の新しいほうを採る（mergeItem と同じ。ほかの端末で取り消した答えで隠さない）
    var saved = dict();
    (doc && Array.isArray(doc.items) ? doc.items : []).forEach(function (it) {
      if (it && typeof it.id === 'string') saved[it.id] = fromItem(it);
    });
    var open = Array.prototype.filter.call(box.querySelectorAll('[data-review-id]'), function (n) {
      var id = n.dataset.reviewId, e = entry(id);
      if (has(saved, id) && newer(saved[id], e)) e = saved[id];
      return !isAnswered(e);
    });
    // カードの中のカードは、外のカードも出すときは一緒に動く。外が答え済みで箱に残るなら、中だけを出す
    var hidden = open.filter(function (n) {
      var up = n.parentElement.closest('[data-review-id]');
      return !up || open.indexOf(up) < 0;
    });
    if (!hidden.length) return;
    // ページのファイルでは箱の中のままなので、答えたあとの片付けでは動かない。読み直せば箱に戻る
    hidden.forEach(function (n) { n.setAttribute('data-rh-lifted', ''); });
    var grid = el('div', { className: 'rh-grid' }, hidden);
    var sec = el('section', { className: 'rh-section rh-lifted', id: 's-lifted' }, [
      el('h2', { text: '「片付けたカード」に入っていた' + notYet() + 'の' + noun() }), grid
    ]);
    var at = box.closest('section') || box;
    at.parentNode.insertBefore(sec, at);
    console.warn('review-hub: 「片付けたカード」に未回答のカードがありました: ' + hidden.map(function (n) { return n.dataset.reviewId; }).join(', '));
  }
  // 全部片付けてカードが残っていないときは、空のページに見えないよう一文を出す
  function noteAllTidied() {
    var box = document.querySelector('[data-review-tidied]');
    if (actives().length || !box) return;
    var at = box.closest('section') || box;
    at.parentNode.insertBefore(el('p', { className: 'rh-all-tidied', text: notYet() + 'の' + noun() + 'はありません。「片付けたカード」は下にあります。' }), at);
  }
  var rejectedStatus = 0; // サーバーが保存を断ったときの HTTP の状態。413 は大きすぎ、400 は形式の誤り
  function renderSave() {
    var st, text;
    if (mode === 'checking') { st = 'checking'; text = 'サーバーへの接続を確認しています'; }
    else if (mode === 'local') { st = 'local'; text = canStore ? 'このブラウザにだけ保存しています' : '保存できません'; }
    else if (saveState === 'error') { st = 'error'; text = '保存できませんでした。再送しています'; }
    else if (saveState === 'rejected') {
      st = 'error';
      text = rejectedStatus === 413 ? 'データが大きすぎて保存できません。コメントやピンを減らしてください' : 'データの形式が合わず、保存できませんでした';
    }
    // ふだんは文言を変えず、点の色と最後に保存した時刻だけで示す（保存のたびに文字がちらつかないように）
    else if (saveState === 'saving') { st = 'saving'; text = '自動保存' + (lastSaved ? ' ' + hhmm(lastSaved) : ''); }
    else if (lastSaved) { st = saveState === 'pending' ? 'pending' : 'saved'; text = '自動保存 ' + hhmm(lastSaved); }
    else { st = saveState === 'pending' ? 'pending' : 'idle'; text = '自動保存'; }
    saveEls.forEach(function (s) { s.textContent = text; s.setAttribute('data-state', st); });
    if (bar) {
      var local = bar.querySelector('.rh-local-note');
      local.hidden = mode !== 'local';
      var stopped = serverDown();
      if (local.hasAttribute('data-alert') !== stopped || !local.textContent) {
        local.textContent = stopped ? DOWN : LOCAL;
        local.toggleAttribute('data-alert', stopped);
      }
      // 保存先に届いているなら、控えが残せなくても入力は消えない
      bar.querySelector('.rh-warn').hidden = canStore || mode === 'api';
      if (mode !== 'api') bar.querySelector('.rh-unrouted').hidden = true;
      var copyBtn = bar.querySelector('.rh-copy');
      if (mode === 'local') copyBtn.setAttribute('data-primary', ''); else copyBtn.removeAttribute('data-primary');
    }
    if (V.doneCopy) V.doneCopy.hidden = mode !== 'local';
    if (V.doneText) V.doneText.textContent = doneText();
  }

  // ---- 判断の 3 択 ----
  function choiceGroup(label, onPick, rec) {
    var kind = rec ? rec.kind : 'look';
    var g = el('div', { className: 'rh-choices', role: 'radiogroup', 'aria-label': label, 'data-kind': kind });
    choicesFor(rec).forEach(function (c) {
      var b = el('button', { type: 'button', className: 'rh-choice', role: 'radio', 'aria-checked': 'false', 'data-choice': c.key, 'aria-keyshortcuts': c.hot }, [
        el('span', { className: 'rh-key', 'aria-hidden': 'true', text: c.hot }),
        el('span', { className: 'rh-choice-label', text: c.label }),
        // おすすめの案は、読み始めてすぐ目に入るよう、選択肢の文の前に出す
        c.rec ? el('span', { className: 'rh-choice-rec', text: 'おすすめ' }) : null,
        c.text ? el('span', { className: 'rh-choice-text', text: c.text }) : null
      ]);
      b.addEventListener('click', function () { onPick(c.key); });
      g.appendChild(b);
    });
    return g;
  }
  function paintChoices(g, choice, rec) {
    if (!g) return;
    Array.prototype.forEach.call(g.querySelectorAll('.rh-choice'), function (b) {
      b.setAttribute('aria-checked', String(b.dataset.choice === choice));
      // 聞きたいへの答えで書き換わった選択肢は、文を差し替えて「変更」の札を付ける
      var o = rec && rec.options && /^opt-/.test(b.dataset.choice) ? rec.options.filter(function (x) { return 'opt-' + x.letter === b.dataset.choice; })[0] : null;
      if (!o) return;
      var t = b.querySelector('.rh-choice-text');
      if (t && t.textContent !== o.text) t.textContent = o.text;
      b.toggleAttribute('data-updated', !!o.was);
      if (o.was) b.title = '変更前: ' + o.was; else b.removeAttribute('title');
      if (o.flashAt && Date.now() - o.flashAt < 2600 && !b.hasAttribute('data-flash')) {
        b.setAttribute('data-flash', '');
        setTimeout(function () { b.removeAttribute('data-flash'); }, 2600);
      }
    });
  }
  // エージェントが reply.py --option で書き換えた選択肢をカードへ入れる。初めて見たときだけ光らせる
  function applyOptionUpdates(rec, r) {
    if (!r || !r.options) return false;
    var seen = {};
    try { seen = JSON.parse(localStorage.getItem(BASE + ':options-seen') || '{}') || {}; } catch (err) { seen = {}; }
    var fresh = seen[rec.id] !== r.time, changedAny = false;
    rec.options.forEach(function (o) {
      if (!has(r.options, o.letter) || typeof r.options[o.letter] !== 'string' || !r.options[o.letter].trim()) return;
      var next = r.options[o.letter].trim();
      if (o.text === next) return;
      if (!o.was) o.was = o.text;
      o.text = next;
      changedAny = true;
      if (fresh) o.flashAt = Date.now();
    });
    if (fresh && changedAny) {
      seen[rec.id] = r.time;
      try { localStorage.setItem(BASE + ':options-seen', JSON.stringify(seen)); } catch (err) { /* 光るのが次も出るだけ */ }
    }
    return changedAny && fresh;
  }

  var doneShown = false;
  var armed = null; // 進めて の 1 回目を押した案と時刻
  function choose(rec, key, origin) {
    // 見る画面で OK・却下のあと次へ進む待ちの間に同じキーをもう一度押しても、外さない（押し直し・チャタリング）
    if (origin === 'viewer' && confirmTimer && entry(rec.id).choice === key) return;
    var e = ensure(rec.id);
    // 進めて は取り返しのつかない操作なので、3 秒以内にもう一度押して確定する
    if (key === 'go' && e.choice !== 'go') {
      if (!armed || armed.rec !== rec || Date.now() - armed.at > 3000) {
        armed = { rec: rec, at: Date.now() };
        rec.el.setAttribute('data-armed', '');
        setTimeout(function () { if (armed && armed.rec === rec && Date.now() - armed.at >= 2900) { armed = null; rec.el.removeAttribute('data-armed'); } }, 3000);
        toast('3 秒以内にもう一度押すと「進めて」で確定します');
        return;
      }
      armed = null;
      rec.el.removeAttribute('data-armed');
    }
    var next = e.choice === key ? null : key; // 同じ判断をもう一度押すと外れる
    if (next === 'ask' && !replyTimer) setTimeout(pollReplies, 4000);
    e.choice = next;
    lastActAt = Date.now();
    changed(rec.id);
    repaint(rec);
    // 1 つ答えるごとの小さなお祝い。全部答えて盛大に出たときは重ねない
    if (next && next !== 'ask' && Date.now() - bigAt > 500) {
      var box = origin === 'viewer' ? V.choices : rec.el;
      confetti('small', box && box.querySelector('[aria-pressed=true]') || box);
    }
    if (origin === 'viewer') {
      // マウスで押したあとはボタンにフォーカスが残り、次の Enter で次の案にも同じ判断が付くので、見る画面へ戻す
      if (document.activeElement && V.choices.contains(document.activeElement)) V.root.focus({ preventScroll: true });
      if (isSettled(next)) confirmThenAdvance(rec, next);
      else if (next) { clearConfirm(); V.note.focus({ preventScroll: true }); }
      else clearConfirm();
    } else if (origin === 'card' && next && !isSettled(next) && next !== 'go') {
      // 直す・保留・待って・ほか は理由を書いてほしいので、そのままひと言の欄へ移る
      if (next === 'other' || next === 'wait') openCompose(rec, next);
      else if (rec.kind !== 'look') openNote(rec); else rec.note.focus({ preventScroll: true });
    } else if (origin === 'card' && rec.kind !== 'look' && next && (isSettled(next) || next === 'go')) {
      // 決めること・進めてよいかは、答えたら次の未回答へ移る（たたんだカードに数字キーが効き続けないように）
      // 起点は答えたカード。答えたカードがたたまれると、次のカードがマウスの下へ来て「いまの案」になり、1 つ飛ばしてしまう
      setTimeout(function () { if (unchosen().length) goUnchosen(1, false, rec); }, 250);
    }
    if (!unchosen().length && !doneShown && overlay !== 'view') {
      doneShown = true;
      toast(lookOnly ? 'すべて見終わりました。' + doneText()
        : mode !== 'api' ? 'すべて答えました。' + doneText() : 'すべて答えました。保存状況は各カードで確認できます');
    }
    if (unchosen().length) doneShown = false;
  }

  function setNote(rec, value, from) {
    var e = ensure(rec.id);
    if (e.note === value) return;
    e.note = value;
    if (from !== rec.note && rec.note) rec.note.value = value;
    if (from !== V.note && V.rec === rec) V.note.value = value;
    lastActAt = Date.now(); // ほか はひと言を書いた時点で答えになる
    changed(rec.id);
    paintProgress();
  }

  // ---- 一覧のカード ----
  var curRec = null; // 数字キーで選ぶ相手。最後にマウスを乗せたか、フォーカスが入った案
  var inView = null; // いま画面の上のほうに見えている案
  // キーが効く「いまの案」。最後に触った案が画面に見えていればそれ、見えていなければ画面の上の案
  var navAt = 0; // キーで案へ移った時刻。滑らかなスクロールの途中でも、移った先を「いまの案」にする
  function curItem() {
    if (curRec && Date.now() - navAt < 1500) return curRec;
    if (curRec && curRec.el.offsetParent !== null) {
      var b = curRec.el.getBoundingClientRect();
      if (b.bottom > barBottom() + 20 && b.top < window.innerHeight - 20) return curRec;
    }
    return inView || curRec;
  }
  function setCurrent(rec) {
    if (curRec === rec) return;
    if (curRec) curRec.el.classList.remove('rh-current');
    curRec = rec;
    if (curRec) curRec.el.classList.add('rh-current');
    paintProgress();
  }

  // 1 枚目が縦長の並びは、決まった割合（1 枚目を横長として広く取る）では空きができる。比を枠に渡し、高さをそろえて並べる
  function fitShot(fig, img) {
    var read = function () {
      if (!img.naturalWidth || !img.naturalHeight) return;
      fig.style.setProperty('--rh-ar', (img.naturalWidth / img.naturalHeight).toFixed(4));
      var row = fig.parentNode, figs = Array.prototype.filter.call(row.children, function (f) { return f.tagName === 'FIGURE'; });
      if (!figs.every(function (f) { return f.style.getPropertyValue('--rh-ar'); })) return;
      if (parseFloat(figs[0].style.getPropertyValue('--rh-ar')) < 1) row.setAttribute('data-rh-fit', '');
      else row.removeAttribute('data-rh-fit');
    };
    if (img.complete) read();
    img.addEventListener('load', read);
  }

  function mount(rec) {
    var node = rec.el;
    node.classList.add('rh-item');
    if (!node.hasAttribute('tabindex')) node.setAttribute('tabindex', '0');
    node.setAttribute('aria-roledescription', noun());

    rec.shots.forEach(function (s, i) {
      var label = nameJoin(rec.title) + 'の「' + s.cap + '」を大きく見る';
      // .rh-shots の外の写真は、置かれた形のまま、押したら見る画面で開くだけにする
      if (s.loose) {
        s.img.classList.add('rh-zoom');
        s.img.setAttribute('tabindex', '0');
        s.img.setAttribute('role', 'button');
        s.img.setAttribute('aria-label', label);
        s.img.setAttribute('aria-haspopup', 'dialog');
        s.img.addEventListener('click', function (e) {
          if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
          e.preventDefault();
          openViewer(rec, i, s.img, s.img);
        });
        s.img.addEventListener('keydown', function (e) {
          if (e.key !== ' ' && e.key !== 'Enter') return;
          e.preventDefault();
          e.stopPropagation();
          openViewer(rec, i, s.img, s.img);
        });
        return;
      }
      // 写真の上にピンの点を重ねるため、画像を枠で包む
      var target = s.a && s.a.parentNode === s.fig ? s.a : s.img;
      var frame = el('span', { className: 'rh-frame' });
      target.parentNode.insertBefore(frame, target);
      frame.appendChild(target);
      s.dots = el('span', { className: 'rh-dots', 'aria-hidden': 'true' });
      frame.appendChild(s.dots);
      s.fig.classList.add('rh-shot');
      s.fig.setAttribute('data-rh-index', String(i));
      if (s.a) {
        s.a.setAttribute('aria-label', label);
        s.a.setAttribute('aria-haspopup', 'dialog');
      } else {
        s.fig.setAttribute('tabindex', '0');
        s.fig.setAttribute('role', 'button');
        s.fig.setAttribute('aria-label', label);
        s.fig.setAttribute('aria-haspopup', 'dialog');
      }
      s.fig.addEventListener('click', function (e) {
        // 修飾キーつきの押し方はブラウザに任せる（本人が別タブを選んだとき）
        if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        openViewer(rec, i, s.a || s.fig, s.img);
      });
      s.fig.addEventListener('keydown', function (e) {
        if (e.key === ' ' || (e.key === 'Enter' && !s.a)) {
          e.preventDefault();
          e.stopPropagation();
          openViewer(rec, i, s.a || s.fig, s.img);
        }
      });
      fitShot(s.fig, s.img);
    });
    rec.live.forEach(function (l, j) {
      [l.a].concat(l.more || []).forEach(function (a) {
        if (!a) return;
        a.setAttribute('aria-haspopup', 'dialog');
        a.addEventListener('click', function (e) {
          if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
          e.preventDefault();
          openViewer(rec, rec.shots.length + j, a);
        });
      });
    });

    rec.choices = choiceGroup(nameJoin(rec.name) + 'の判断', function (key) { choose(rec, key, 'card'); }, rec);
    // 札と、返事が無いときの動き
    if (rec.tags.length && !node.querySelector('.rh-tags')) {
      node.insertBefore(el('p', { className: 'rh-tags' }, rec.tags.map(function (t) { return el('span', { className: 'rh-tag', text: t }); })), node.firstChild);
    }
    // 急ぎ・期限。期限は「10/12 18 時」のように書く
    rec.urgent = node.hasAttribute('data-review-urgent');
    rec.due = node.dataset.reviewDue || '';
    if (rec.urgent) {
      var tagRow = node.querySelector('.rh-tags');
      if (!tagRow) { tagRow = el('p', { className: 'rh-tags' }); node.insertBefore(tagRow, node.firstChild); }
      tagRow.insertBefore(el('span', { className: 'rh-tag rh-tag-urgent', text: '急ぎ' }), tagRow.firstChild);
    }
    var fallback = deadlineText(rec);
    // 書き間違いに気づけるように: 返事が無いときの選択肢が無い、または おすすめの案と違う
    if (rec.kind === 'decide' && rec.defaultOpt) {
      var letters = rec.options.map(function (o) { return o.letter; });
      var recommended = rec.options.filter(function (o) { return o.rec; }).map(function (o) { return o.letter; });
      if (letters.indexOf(rec.defaultOpt) < 0 || (recommended.length && recommended.indexOf(rec.defaultOpt) < 0)) {
        dupIds.push('ID ' + rec.id + ' の data-review-default が、選択肢に無いか、おすすめの選択肢と違います');
        console.warn('review-hub: ' + rec.id + ' の data-review-default が、選択肢に無いか、おすすめの選択肢と違います');
      }
    }
    if (fallback) rec.defaultEl = el('p', { className: 'rh-default', 'data-kind': rec.kind, text: fallback });
    rec.answerEl = el('p', { className: 'rh-answer', hidden: '' });
    var h3 = node.querySelector('h1, h2, h3, h4');
    if (h3) h3.parentNode.insertBefore(rec.answerEl, h3.nextSibling);
    // 聞きたい: 選択肢を読まずにすぐ聞けるよう、題の横のボタンか Q で、題の下に 1 行の質問欄を開く。
    // 報告だけ以外のどのカードにも付ける
    if (rec.kind !== 'report' && h3) {
      rec.askBtn = el('button', { type: 'button', className: 'rh-ask-btn', 'aria-keyshortcuts': 'q', title: '内容が分からないときに、担当のエージェントへの質問を書く欄を開きます。Q でも開けます' }, [
        el('span', { className: 'rh-ask-mark', 'aria-hidden': 'true', text: '?' }),
        el('span', { text: '聞きたい' }),
        el('span', { className: 'rh-key', 'aria-hidden': 'true', text: 'Q' })
      ]);
      rec.askInput = el('input', { type: 'text', className: 'rh-ask-input', placeholder: '何が分からないかを書いてください。空のまま Enter でも送れます', 'aria-label': nameJoin(rec.name) + 'への質問' });
      rec.askSend = el('button', { type: 'button', className: 'rh-btn rh-ask-send', text: '送る' });
      rec.askBox = el('div', { className: 'rh-ask-box', hidden: '' }, [rec.askInput, rec.askSend]);
      var headRow = el('div', { className: 'rh-card-head' });
      h3.parentNode.insertBefore(headRow, h3);
      headRow.appendChild(h3);
      headRow.appendChild(rec.askBtn);
      headRow.parentNode.insertBefore(rec.askBox, headRow.nextSibling);
      rec.askBtn.addEventListener('click', function (ev) { ev.stopPropagation(); openAsk(rec); });
      var send = function () {
        // 何も書かずに送ってもよい（「よく分からない」とだけ伝えたいとき）
        var q = rec.askInput.value.trim();
        rec.askBox.hidden = true;
        setNote(rec, q, null);
        if (entry(rec.id).choice !== 'ask') choose(rec, 'ask', 'ask');
        rec.el.focus({ preventScroll: true });
      };
      rec.askSend.addEventListener('click', send);
      rec.askInput.addEventListener('keydown', function (ev) {
        if (composing(ev)) return;
        if (ev.key === 'Enter') { ev.preventDefault(); send(); }
        else if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); rec.askBox.hidden = true; rec.el.focus({ preventScroll: true }); }
      });
    }
    rec.note = el('textarea', { className: 'rh-note', rows: '2', 'aria-label': nameJoin(rec.name) + 'へのコメント', placeholder: 'コメント' });
    rec.note.value = entry(rec.id).note;
    rec.note.addEventListener('input', function () { typingStart(rec.id); setNote(rec, rec.note.value, rec.note); });
    rec.note.addEventListener('blur', function () { typingEnd(rec.id); });
    rec.cmpBtn = el('button', { type: 'button', className: 'rh-compare-toggle', 'aria-pressed': 'false', title: '並べて比べる案に入れます' }, [
      el('span', { className: 'rh-compare-mark', 'aria-hidden': 'true' }),
      el('span', { text: '比べる' })
    ]);
    rec.cmpBtn.addEventListener('click', function () { toggleCompare(rec); });
    // 比べるのは見た目を選ぶカードだけ
    // 決めることは「問い → 選択肢 → 理由」の順に読めるよう、理由を選択肢の下へ移す
    var reason = rec.kind === 'decide' ? node.querySelector(':scope > .rh-reason') : null;
    // ほか・待って は中身がひと言なので、選んだらすぐ下に専用の書く欄を開き、Enter か「送る」で送る
    if (rec.kind === 'decide' || rec.kind === 'approve') {
      rec.composeLabel = el('span', { className: 'rh-compose-label' });
      rec.composeInput = el('textarea', { className: 'rh-compose-input', rows: '2', 'aria-label': nameJoin(rec.name) + 'へのコメント' });
      rec.composeSend = el('button', { type: 'button', className: 'rh-btn rh-compose-send', text: '送る' });
      rec.composeHint = el('span', { className: 'rh-compose-hint', text: 'Enter で送信。Shift+Enter で改行' });
      rec.composeBox = el('div', { className: 'rh-compose', hidden: '' }, [
        rec.composeLabel, rec.composeInput, el('div', { className: 'rh-compose-foot' }, [rec.composeHint, rec.composeSend])
      ]);
      var sendCompose = function () {
        var t = rec.composeInput.value.trim();
        if (!t) { rec.composeHint.textContent = 'コメントを書いてから送ってください'; rec.composeBox.setAttribute('data-empty', ''); rec.composeInput.focus(); return; }
        rec.composeBox.removeAttribute('data-empty');
        setNote(rec, t, null);
        rec.composeBox.hidden = true;
        rec.el.removeAttribute('data-composing');
        rec.el.setAttribute('data-just-sent', '');
        setTimeout(function () { rec.el.removeAttribute('data-just-sent'); }, 1600);
        toast((mode === 'local' ? (canStore ? 'このブラウザに保存しました' : '保存できません') : '保存しています') + (rec.no ? '：' + rec.no : '') + '　' + labelOf(entry(rec.id).choice));
        rec.el.focus({ preventScroll: true });
        repaint(rec);
        if (unchosen().length) setTimeout(function () { goUnchosen(1, false, rec); }, 700);
      };
      rec.composeSend.addEventListener('click', sendCompose);
      // 書き始めたら「書いてから送って」の赤い知らせを消す
      rec.composeInput.addEventListener('input', function () {
        if (!rec.composeBox.hasAttribute('data-empty')) return;
        rec.composeBox.removeAttribute('data-empty');
        rec.composeHint.textContent = 'Enter で送信。Shift+Enter で改行';
      });
      rec.composeInput.addEventListener('keydown', function (ev) {
        if (composing(ev)) return;
        if (ev.key === 'Enter' && !ev.shiftKey) { ev.preventDefault(); sendCompose(); }
        else if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); rec.composeBox.hidden = true; rec.el.removeAttribute('data-composing'); rec.el.focus({ preventScroll: true }); repaint(rec); }
      });
    }
    var noteLink = rec.kind !== 'look' ? el('button', { type: 'button', className: 'rh-note-open', 'aria-keyshortcuts': 'i' }, [
      el('span', { text: 'コメントを書く' }),
      document.createTextNode(' '),
      el('span', { className: 'rh-key', 'aria-hidden': 'true', text: 'I' })
    ]) : null;
    if (noteLink) noteLink.addEventListener('click', function () { openNote(rec); });
    var box = el('div', { className: 'rh-review', 'data-kind': rec.kind }, [rec.defaultEl || null, rec.choices, rec.composeBox || null, reason, noteLink, rec.note, rec.kind === 'look' ? rec.cmpBtn : null]);
    node.setAttribute('data-review-kind', rec.kind);
    if (rec.kind !== 'look') {
      node.addEventListener('focusout', function () { setTimeout(function () { repaint(rec); }, 0); });
      // 答えて 1 行にたたんだカードは、題を押すと開く
      if (h3) h3.addEventListener('click', function () { if (node.classList.contains('rh-answered')) toggleOpen(node); });
    }
    var slot = node.querySelector('[data-review-slot]');
    (slot || node).appendChild(box);

    // マウスが実際に動いたときだけ（スクロールで下に来ただけの案に「いまの案」を奪われないように）
    node.addEventListener('pointermove', function () { if (curRec !== rec) setCurrent(rec); });
    node.addEventListener('focusin', function () { setCurrent(rec); });
    node.addEventListener('keydown', function (e) {
      if (e.target !== node || composing(e)) return;
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        e.stopPropagation(); // 開いた直後の見る画面に、同じ Enter が届かないように
        openOrFocus(rec);
      }
    });
  }

  function paintDots(rec) {
    var pins = entry(rec.id).pins;
    rec.shots.forEach(function (s) {
      if (!s.dots) return;
      s.dots.textContent = '';
      pins.forEach(function (p) {
        if (!sameSrc(p.src, s.src)) return;
        var d = el('span', { className: 'rh-dot', title: p.n + ' ' + p.text, text: String(p.n) });
        d.style.left = p.x * 100 + '%';
        d.style.top = p.y * 100 + '%';
        s.dots.appendChild(d);
      });
    });
  }

  function repaint(rec) {
    var e = entry(rec.id);
    if (e.choice) rec.el.setAttribute('data-review-choice', e.choice);
    else rec.el.removeAttribute('data-review-choice');
    if (e.pins.length) rec.el.setAttribute('data-rh-pins', String(e.pins.length));
    else rec.el.removeAttribute('data-rh-pins');
    paintChoices(rec.choices, e.choice, rec);
    renderReply(rec);
    if (rec.defaultEl) rec.defaultEl.textContent = deadlineText(rec);
    if (rec.composeBox && e.choice !== 'other' && e.choice !== 'wait' && !rec.composeBox.hidden) { rec.composeBox.hidden = true; rec.el.removeAttribute('data-composing'); }
    if (rec.note) rec.note.placeholder = e.choice === 'ask' ? '何が分からないか、何があれば決められるかを書いてください'
      : e.choice === 'other' ? 'どうしたいかを書いてください' : e.choice === 'wait' ? '何を、いつまで待つかを書いてください' : 'コメント';
    if (rec.answerEl) {
      var label = labelOf(e.choice);
      var picked = /^opt-/.test(e.choice || '') ? (rec.options.filter(function (o) { return 'opt-' + o.letter === e.choice; })[0] || {}).text : '';
      rec.answerEl.textContent = '';
      if (e.choice === 'ask') {
        var st = ownerStatus(rec), watching = !!st.watching, saved = !has(dirty, rec.id) && mode === 'api';
        var reached = saved && ((st.notified || {})[rec.id] === e.time || ((st.read || {})[rec.id] || {}).version === e.time);
        // 知らせ先が登録されていれば、保存から数秒で届く。届く見込みがある間だけ、答えを待つ様子を小さく動かす
        var failed = undelivered(rec);
        var live = watching || reached || (saved && !!st.registered && !failed);
        if (live) {
          var dots = el('span', { className: 'rh-waiting', 'aria-hidden': 'true', 'data-active': 'true' }, [el('i'), el('i'), el('i')]);
          // 数秒ごとに描き直しても動きが途切れないよう、時刻から位相を合わせる
          dots.style.setProperty('--rh-wait-phase', -(Date.now() % 1400) + 'ms');
          rec.answerEl.appendChild(dots);
        }
        var who = nameJoin(rec.agentName);
        rec.answerEl.appendChild(document.createTextNode(live
          ? who + 'の答えを待っています。届くとここに表示されます'
          : failed ? who + 'への通知が届きませんでした' + failHint(rec, st)
          : mode === 'checking' ? 'サーバーへの接続を確認しています'
          : serverDown()
            ? '質問箱のサーバーが止まっているため、' + who + 'に届けられません。サーバーが再起動したら自動で送ります'
          : mode === 'local'
            ? 'サーバーから開いたページではないため、' + who + 'には届きません。「コメントを JSON でコピー」を押して、チャットに貼ってください'
          : !rec.owner || !st.registered
            ? '通知先が登録されていないため、' + who + 'には届きません。このカードを出した' + lead(rec.agentName) + who + 'のチャットで「' + SAY + '」と伝えてください'
            : '保存したあと、' + who + 'に通知します'));
        var got = receipt(rec);
        rec.answerEl.appendChild(el('span', { className: 'rh-sent', 'data-state': has(dirty, rec.id) ? 'sending' : 'done', text: got.text, title: got.title || '' }));
        if (e.note) rec.answerEl.appendChild(el('span', { className: 'rh-answer-q', text: '質問: ' + e.note }));
      } else if (label) {
        var said = (e.choice === 'other' || e.choice === 'wait') && e.note ? e.note : picked;
        rec.answerEl.appendChild(el('span', { className: 'rh-answer-text', text: '答え: ' + label + (said ? '　' + said : '') }));
        // 手応え: 保存先に届いたかを出す
        var sending = has(dirty, rec.id) || mode !== 'api';
        var got = receipt(rec);
        rec.answerEl.appendChild(el('span', { className: 'rh-sent', 'data-state': mode !== 'api' ? 'local' : sending ? 'sending' : 'done',
          text: got.text, title: got.title || '' }));
      }
      rec.answerEl.setAttribute('data-ask', String(e.choice === 'ask'));
      rec.answerEl.hidden = !label;
    }
    // ほか は理由を書いてもらうので、ひと言を書いて欄を離れるまではたたまない
    // 聞きたい（質問中）は、書いた質問と答えを待つ様子が見えるよう、たたまない
    var answered = !!e.choice && e.choice !== 'ask' && rec.kind !== 'look' && !rec.el.hasAttribute('data-composing')
      && (isSettled(e.choice) || e.choice === 'go' || (!!e.note && !rec.el.contains(document.activeElement)));
    if (answered && !rec.el.classList.contains('rh-answered')) { rec.el.removeAttribute('data-open'); pauseMedia(rec.el); }
    rec.el.classList.toggle('rh-answered', answered);
    if (rec.note && document.activeElement !== rec.note && rec.note.value !== e.note) rec.note.value = e.note;
    var inCmp = cmp.indexOf(rec.id) >= 0;
    rec.el.toggleAttribute('data-rh-compare', inCmp);
    if (rec.cmpBtn) rec.cmpBtn.setAttribute('aria-pressed', String(inCmp));
    paintDots(rec);
    paintProgress();
    if (overlay === 'view' && V.rec === rec) renderSide();
    if (overlay === 'compare') paintCompare();
  }
  function repaintAll() {
    recs.forEach(function (r) {
      var e = entry(r.id);
      if (r.note && document.activeElement !== r.note) r.note.value = e.note;
      repaint(r);
    });
    if (overlay === 'view') { renderSide(); renderStrip(); renderPins(); }
  }

  // ---- 進み具合のバー ----
  var progressEls = [];
  var nowEls = [];
  var countEls = [];
  // 節の見出し「【トップ】最初に開く画面」から、短い呼び名「トップ」を取る
  function shortSection(t) {
    var m = /【([^】]+)】/.exec(t || '');
    return m ? m[1] : (t || '');
  }
  // 案が多いと 1 つずつの名前は読めないので、節ごとにまとめ、節の名前と選んだ数を出す
  var DENSE = 8;
  var CROWDED = 12;
  function buildProgress(nav) {
    var group = null, segs = null, lastSection;
    var list = numbered();
    if (list.length > DENSE) nav.setAttribute('data-dense', '');
    list.forEach(function (r) {
      if (!group || r.section !== lastSection) {
        lastSection = r.section;
        var first = r;
        var label = el('button', { type: 'button', className: 'rh-pgroup-label', title: r.sectionTitle || '' }, [
          el('span', { className: 'rh-pgroup-no', text: String(r.secNo || '') }),
          el('span', { className: 'rh-pgroup-name', text: shortSection(r.sectionTitle) || noun() }),
          el('span', { className: 'rh-pgroup-count' })
        ]);
        label.addEventListener('click', function () { jumpTo(first); });
        segs = el('div', { className: 'rh-pgroup-segs' });
        group = el('div', { className: 'rh-pgroup' }, [label, segs]);
        group._recs = [];
        nav.appendChild(group);
      }
      group._recs.push(r);
      var b = el('button', { type: 'button', className: 'rh-seg', 'data-id': r.id }, [
        el('span', { className: 'rh-seg-fill', 'aria-hidden': 'true' }),
        el('span', { className: 'rh-seg-label', text: r.title })
      ]);
      if (!segs.firstChild) b.setAttribute('data-section-start', '');
      b.addEventListener('click', function () { jumpTo(r); });
      segs.appendChild(b);
    });
    // 節が多いと名前と数は欠けて読めないので、番号だけにする。いまの節の名前は帯の左と見る画面の銘板に出る
    nav.toggleAttribute('data-crowded', nav.querySelectorAll('.rh-pgroup').length > CROWDED);
    // 節の幅は案の数に比例させる
    Array.prototype.forEach.call(nav.querySelectorAll('.rh-pgroup'), function (g) {
      g.style.setProperty('--rh-pgroup-n', String(g._recs.length));
    });
    progressEls.push(nav);
  }
  var lastLeft = -1, lastActAt = 0, bigAt = 0;
  function paintProgress() {
    var ci = curItem();
    var cur = overlay === 'view' ? V.rec : (ci && !ci.past ? ci : inView);
    progressEls.forEach(function (nav) {
      Array.prototype.forEach.call(nav.querySelectorAll('.rh-pgroup'), function (g) {
        // 報告だけのカードは答えなくてよいので、節の数にも入れない
        var need = g._recs.filter(function (r) { return r.kind !== 'report'; });
        var done = need.filter(function (r) { return unchosen().indexOf(r) < 0; }).length;
        g.querySelector('.rh-pgroup-count').textContent = need.length ? done + ' / ' + need.length : '回答不要';
        g.toggleAttribute('data-current', g._recs.indexOf(cur) >= 0);
        g.toggleAttribute('data-done', done === need.length);
      });
      Array.prototype.forEach.call(nav.querySelectorAll('.rh-seg'), function (b) {
        var e = entry(b.dataset.id);
        var r = byId[b.dataset.id];
        if (e.choice) b.setAttribute('data-choice', e.choice); else b.removeAttribute('data-choice');
        b.toggleAttribute('data-commented', !!(e.note || e.pins.length));
        if (r === cur) b.setAttribute('aria-current', 'true'); else b.removeAttribute('aria-current');
        b.setAttribute('aria-label', r.name + '　' + (labelOf(e.choice) || notYet()));
        b.title = (r.no ? r.no + '　' : '') + r.title + '　' + (labelOf(e.choice) || notYet());
        b.setAttribute('data-kind', r.kind);
      });
    });
    // いま見ている節を、帯に浮かせて出す
    nowEls.forEach(function (n) {
      var t = cur && cur.sectionTitle || '';
      n.hidden = !t;
      n.querySelector('.rh-now-no').textContent = cur && cur.secNo ? String(cur.secNo) : '';
      n.querySelector('.rh-now-title').textContent = t;
      n.querySelector('.rh-now-item').textContent = cur && cur.no ? cur.no + '　' + cur.title : '';
      n.querySelector('.rh-now-desc').textContent = cur && cur.sectionDesc || '';
    });
    var left = unchosen().length;
    var total = actives().length;
    if (lastLeft > 0 && left === 0 && Date.now() - lastActAt < 3000) { bigAt = Date.now(); confetti('big'); }
    lastLeft = left;
    countEls.forEach(function (c) {
      var urgent = lookOnly ? 0 : unchosen().filter(function (r) { return r.urgent; }).length;
      c.textContent = lookOnly
        ? (left ? '未選択 ' + left + ' / ' + total : total + ' 案すべて選びました')
        : (left ? '未回答 ' + left + ' 件' + (urgent ? '、うち急ぎ ' + urgent + ' 件' : '') : 'すべて答えました');
      c.setAttribute('data-left', String(left));
    });
    paintTidy();
    paintShelf();
  }
  // 「未選択だけ表示」で隠れた案へ移るときは、案と、その節・並びの見出しも出す
  function reveal(rec) {
    if (!rec.el.classList.contains('rh-hid')) return;
    rec.el.classList.remove('rh-hid');
    paintEmptyGroups(document.body.classList.contains('rh-only'));
  }
  function jumpTo(rec) {
    if (overlay === 'view') { go(rec, 0); return; }
    reveal(rec);
    scrollToCard(rec, true);
  }
  function barBottom() {
    var host = bar && (bar.closest('[data-review-bar]') || bar);
    if (!host) return 0;
    var r = host.getBoundingClientRect();
    return r.top <= 1 ? r.bottom : 0;
  }
  // 動いている途中で、上のカードがたたまれたり開いたりすると、行き先の高さが変わってカードが帯の下にめり込む。
  // スクロールが止まったら、カードの上端を帯のすぐ下に合わせ直す（3 回まで）
  var settleTimer = 0;
  function settleScroll(rec, offset) {
    clearTimeout(settleTimer);
    var lastY = -1, tries = 0, still = 0;
    var tick = function () {
      if (window.scrollY === lastY) still++; else still = 0;
      lastY = window.scrollY;
      if (still < 2) { settleTimer = setTimeout(tick, 80); return; }
      var d = rec.el.getBoundingClientRect().top - offset;
      if (Math.abs(d) > 4 && tries++ < 3) { window.scrollBy({ top: d, behavior: 'auto' }); still = 0; settleTimer = setTimeout(tick, 80); }
    };
    settleTimer = setTimeout(tick, 120);
  }
  function scrollToCard(rec, flash) {
    if (rec.shelved && !peeking[rec.topic]) { peeking[rec.topic] = true; paintShelf(); }
    var past = rec.el.closest('details');
    if (past && !past.open) past.open = true;
    var host = bar && (bar.closest('[data-review-bar]') || bar);
    var offset = (host ? host.offsetHeight : 0) + 16;
    var top = rec.el.getBoundingClientRect().top + window.scrollY - offset;
    window.scrollTo({ top: top, behavior: reduced() ? 'auto' : 'smooth' });
    rec.el.focus({ preventScroll: true });
    settleScroll(rec, offset);
    navAt = Date.now();
    setCurrent(rec);
    if (flash) {
      rec.el.classList.add('rh-flash');
      setTimeout(function () { rec.el.classList.remove('rh-flash'); }, 900);
    }
  }
  var scrollTick = false;
  function updateInView() {
    scrollTick = false;
    var top = barBottom() + 40;
    var best = null;
    actives().forEach(function (r) {
      if (best || r.el.offsetParent === null) return;
      var b = r.el.getBoundingClientRect();
      if (b.bottom > top + 80) best = r;
    });
    if (best !== inView) { inView = best; paintProgress(); }
  }

  // ---- 操作の帯 ----
  var bar = null;
  function buildBar() {
    var host = document.querySelector('[data-review-bar]');
    var nav = el('nav', { className: 'rh-progress', 'aria-label': noun() + 'ごとの進み具合' });
    var now = el('p', { className: 'rh-now', hidden: '', 'aria-live': 'polite' }, [
      el('span', { className: 'rh-now-no' }),
      el('span', { className: 'rh-now-title' }),
      el('span', { className: 'rh-now-item' }),
      el('span', { className: 'rh-now-desc' })
    ]);
    nowEls.push(now);
    var count = el('span', { className: 'rh-count' });
    var save = el('span', { className: 'rh-save', role: 'status', 'aria-live': 'polite' });
    countEls.push(count);
    saveEls.push(save);
    buildProgress(nav);
    shelfJump = el('button', { type: 'button', className: 'rh-shelf-jump', hidden: '', title: '棚上げ中の話題へ移る' });
    shelfJump.addEventListener('click', function () {
      shelfBox.scrollIntoView({ behavior: reduced() ? 'auto' : 'smooth', block: 'center' });
      shelfBox.focus({ preventScroll: true });
    });
    buildShelfBox();
    bar = el('div', { className: 'rh-bar' + (host ? '' : ' rh-bar-fixed'), role: 'region', 'aria-label': '判断とコメント', 'data-rh-mode': mode }, [
      el('div', { className: 'rh-bar-progress' }, [nav, count, shelfJump, save, pushBox()]),
      now,
      el('div', { className: 'rh-bar-tools' }, [
        el('button', { type: 'button', className: 'rh-btn rh-copy', text: 'コメントを JSON でコピー' }),
        el('button', { type: 'button', className: 'rh-btn rh-compare-open', hidden: '' }),
        el('button', { type: 'button', className: 'rh-btn rh-compare-clear', hidden: '', text: '比べる案をすべて外す' }),
        el('button', { type: 'button', className: 'rh-btn rh-tidy', 'aria-keyshortcuts': 'd', hidden: '' }, [
          el('span', { className: 'rh-tidy-label' }),
          el('span', { className: 'rh-key', 'aria-hidden': 'true', text: 'D' })
        ]),
        el('label', { className: 'rh-only-label' }, [
          el('input', { type: 'checkbox', className: 'rh-only-cb' }),
          el('span', { text: notYet() + 'の' + noun() + 'だけ表示' })
        ]),
        el('span', { className: 'rh-nav', role: 'group', 'aria-label': notYet() + 'の' + noun() + 'へ移る' }, [
          el('button', { type: 'button', className: 'rh-btn rh-prev', title: '前の' + notYet() + '　K', 'aria-label': '前の' + notYet() + 'の' + noun() + 'へ', 'aria-keyshortcuts': 'k' }, [icon('up')]),
          el('button', { type: 'button', className: 'rh-btn rh-next', title: '次の' + notYet() + '　J', 'aria-label': '次の' + notYet() + 'の' + noun() + 'へ', 'aria-keyshortcuts': 'j' }, [icon('down')])
        ]),
        el('span', { className: 'rh-hint', text: lookOnly
        ? '写真を押すと大きく開きます。1・2・3・4 で判断、J・K で次・前の未選択へ、Enter で大きく見る、? でキー操作の一覧'
        : 'ボタンの数字キーで答えます。J・K で次・前の未回答へ、Enter で開く、? でキー操作の一覧' })
      ]),
      el('p', { className: 'rh-local-note', hidden: '', text: LOCAL }),
      el('p', { className: 'rh-warn', hidden: '', text: 'この画面では入力を保存できません。閉じると消えるので、先にコピーしてください。' }),
      el('div', { className: 'rh-unrouted', hidden: '', role: 'status' })
    ]);
    if (host) host.appendChild(bar);
    else document.body.insertBefore(bar, document.body.firstChild);
    // ページ内のリンク・Tab・検索で飛んだときも、帯の下に隠れないよう、帯の高さをページに伝える
    var stuck = host || bar;
    var padTop = function () { html.style.scrollPaddingTop = (stuck.offsetHeight + 16) + 'px'; };
    padTop();
    if (window.ResizeObserver) new ResizeObserver(padTop).observe(stuck);
    // 並べ方と明るさは、たまにしか触らないので、画面の右上に固定した設定の中にしまう
    var settings = el('div', { className: 'rh-settings' }, [
      el('button', { type: 'button', className: 'rh-btn rh-keys-btn', title: 'キー操作の一覧　?', 'aria-label': 'キー操作の一覧', 'aria-keyshortcuts': '?' }, [icon('keys')]),
      el('button', { type: 'button', className: 'rh-btn rh-settings-btn', 'aria-expanded': 'false', 'aria-controls': 'rh-settings-panel', title: '表示の設定', 'aria-label': '表示の設定' }, [icon('settings')]),
      el('div', { className: 'rh-settings-panel', id: 'rh-settings-panel', role: 'group', 'aria-label': '表示の設定', hidden: '' }, [
        el('p', { className: 'rh-settings-label', text: '並べ方' }),
        el('span', { className: 'rh-cols', role: 'group', 'aria-label': '1 行に並べる' + noun() + 'の数' }, [
          el('button', { type: 'button', 'data-cols': '1', 'aria-pressed': 'true', text: '1 列' }),
          el('button', { type: 'button', 'data-cols': '2', 'aria-pressed': 'false', text: '2 列' })
        ]),
        el('p', { className: 'rh-settings-label', text: 'テーマ' }),
        el('span', { className: 'rh-theme', role: 'group', 'aria-label': '画面のテーマ' }, [
          el('button', { type: 'button', 'data-theme-set': 'light', 'aria-pressed': 'false', text: 'ライト' }),
          el('button', { type: 'button', 'data-theme-set': 'dark', 'aria-pressed': 'false', text: 'ダーク' }),
          el('button', { type: 'button', 'data-theme-set': 'auto', 'aria-pressed': 'false', text: '端末に合わせる' })
        ]),
        el('p', { className: 'rh-settings-label', text: '紙吹雪' }),
        el('span', { className: 'rh-theme rh-party', role: 'group', 'aria-label': '答えたときの紙吹雪' }, [
          el('button', { type: 'button', 'data-party': 'all', 'aria-pressed': 'false', text: '毎回' }),
          el('button', { type: 'button', 'data-party': 'end', 'aria-pressed': 'false', text: 'すべて答えたときだけ' }),
          el('button', { type: 'button', 'data-party': 'off', 'aria-pressed': 'false', text: '出さない' })
        ]),
        el('p', { className: 'rh-settings-label', text: '案件の名前と色' }),
        el('div', { className: 'rh-pj-form' }, [
          el('label', { className: 'rh-pj-field rh-pj-name' }, [el('span', { text: '名前' }), el('input', { type: 'text', maxLength: '40', 'data-pj': 'name' })]),
          el('label', { className: 'rh-pj-field rh-pj-ini' }, [el('span', { text: '頭文字' }), el('input', { type: 'text', maxLength: '2', 'data-pj': 'initials' })]),
          el('label', { className: 'rh-pj-field rh-pj-color' }, [el('span', { text: '色' }), el('input', { type: 'color', 'data-pj': 'color' })])
        ]),
        el('span', { className: 'rh-theme rh-pj-paint', role: 'group', 'aria-label': '案件の色を表示する場所' }, PAINTS.map(function (k) {
          return el('button', { type: 'button', 'data-paint': k, 'aria-pressed': 'true', text: PAINT_NAMES[k] });
        })),
        el('button', { type: 'button', className: 'rh-pj-reset', text: '元に戻す' })
      ])
    ]);
    document.body.appendChild(settings);
    Array.prototype.forEach.call(document.querySelectorAll('.rh-settings .rh-cols button'), function (b) {
      b.addEventListener('click', function () { setCols(b.dataset.cols); });
    });
    Array.prototype.forEach.call(document.querySelectorAll('.rh-settings .rh-theme button[data-theme-set]'), function (b) {
      b.addEventListener('click', function () { setTheme(b.dataset.themeSet); });
    });
    setTheme(readTheme());
    Array.prototype.forEach.call(document.querySelectorAll('.rh-settings .rh-party button'), function (b) {
      b.addEventListener('click', function () { setParty(b.dataset.party); if (b.dataset.party !== 'off') confetti('small', b); });
    });
    setParty(readParty());
    Array.prototype.forEach.call(settings.querySelectorAll('.rh-pj-form input'), function (inp) {
      inp.addEventListener('input', function () {
        var v = inp.value;
        if (inp.dataset.pj === 'initials') v = v.toUpperCase();
        // 空にしたら、名前から決まる既定に戻す。ほかの欄（名前から決まる頭文字・色）は打っている間に描き直す
        setProject(inp.dataset.pj, v.trim() ? v : null);
        paintProjectForm();
      });
      // 打っている欄は描き直さないので、空のまま離れたら既定の値を入れる
      inp.addEventListener('change', function () { if (!inp.value.trim()) inp.value = projectNow()[inp.dataset.pj]; });
    });
    Array.prototype.forEach.call(settings.querySelectorAll('.rh-pj-paint button'), function (b) {
      b.addEventListener('click', function () {
        var paint = projectNow().paint;
        paint[b.dataset.paint] = !paint[b.dataset.paint];
        setProject('paint', paint);
      });
    });
    settings.querySelector('.rh-pj-reset').addEventListener('click', function () { store('project', {}); applyProject(); paintProjectForm(); });
    settings.querySelector('.rh-keys-btn').addEventListener('click', function () { toggleKeySheet(); });
    var setBtn = settings.querySelector('.rh-settings-btn');
    var setPanel = settings.querySelector('.rh-settings-panel');
    // 帯の道具の列は狭い画面で横に流れる（overflow）ので、その中で切れないよう画面に対して置く
    var openSettings = function (on) {
      if (on) {
        var r = setBtn.getBoundingClientRect();
        setPanel.style.top = Math.round(r.bottom + 8) + 'px';
        setPanel.style.right = Math.max(8, Math.round(window.innerWidth - r.right)) + 'px';
      }
      setPanel.hidden = !on;
      setBtn.setAttribute('aria-expanded', String(on));
    };
    window.addEventListener('scroll', function () { if (!setPanel.hidden) openSettings(false); }, { passive: true });
    setBtn.addEventListener('click', function () {
      var on = setPanel.hidden;
      openSettings(on);
      if (on) { var first = setPanel.querySelector('button[aria-pressed=true]') || setPanel.querySelector('button'); if (first) first.focus(); }
    });
    document.addEventListener('click', function (e) {
      if (!setPanel.hidden && !e.target.closest('.rh-settings')) openSettings(false);
    });
    // 開いた直後（フォーカスがまだ歯車にある）でも Esc で閉じられるよう、設定の全体で受ける
    settings.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !setPanel.hidden) { e.stopPropagation(); e.preventDefault(); openSettings(false); setBtn.focus(); }
    });
    bar.querySelector('.rh-copy').addEventListener('click', copy);
    bar.querySelector('.rh-compare-open').addEventListener('click', function (e) { openCompare(e.currentTarget); });
    bar.querySelector('.rh-compare-clear').addEventListener('click', function () {
      cmp = [];
      store('compare', cmp);
      recs.forEach(repaint);
      renderCompareBar();
    });
    tidyBtn = bar.querySelector('.rh-tidy');
    tidyBtn.addEventListener('click', tidyClick);
    bar.querySelector('.rh-prev').addEventListener('click', function () { goUnchosen(-1); });
    bar.querySelector('.rh-next').addEventListener('click', function () { goUnchosen(1); });
    bar.querySelector('.rh-only-cb').addEventListener('change', function (e) { setOnly(e.target.checked); });
    setCols(load('cols', '1') === '2' ? '2' : '1');
    setOnly(load('only', false) === true);
  }

  // ライト・ダーク・端末に合わせる。ページをまたいで同じ設定にするので、キーはページごとに分けない
  var THEME_KEY = 'review-hub:theme';
  function readTheme() {
    try { var v = localStorage.getItem(THEME_KEY); return v === 'light' || v === 'dark' ? v : 'auto'; } catch (e) { return 'auto'; }
  }
  function setTheme(v) {
    if (v === 'light' || v === 'dark') html.setAttribute('data-theme', v);
    else html.removeAttribute('data-theme');
    try { if (v === 'auto') localStorage.removeItem(THEME_KEY); else localStorage.setItem(THEME_KEY, v); } catch (e) { /* 保存できなくても切り替えは効く */ }
    if (bar) Array.prototype.forEach.call(document.querySelectorAll('.rh-settings .rh-theme button[data-theme-set]'), function (b) {
      b.setAttribute('aria-pressed', String(b.dataset.themeSet === v));
    });
  }

  // 答えたときのお祝い: 毎回（1 つ答えるごとに少し、全部答えたら盛大に）・全部のときだけ・出さない。ページをまたいで同じ設定
  var PARTY_KEY = 'review-hub:party';
  function readParty() {
    try { var v = localStorage.getItem(PARTY_KEY); return v === 'end' || v === 'off' ? v : 'all'; } catch (e) { return 'all'; }
  }
  function setParty(v) {
    try { if (v === 'all') localStorage.removeItem(PARTY_KEY); else localStorage.setItem(PARTY_KEY, v); } catch (e) { /* 保存できなくても切り替えは効く */ }
    Array.prototype.forEach.call(document.querySelectorAll('.rh-settings .rh-party button'), function (b) {
      b.setAttribute('aria-pressed', String(b.dataset.party === v));
    });
  }

  // ---- どの案件のページか ----
  // 質問箱をいくつも開いても見分けられるよう、案件の名前・頭文字・色を、タブのアイコンと題・帯の札・帯の上の階調・地の色に出す。
  // 名前は data-review-project（無ければページの題から「質問箱」などを除いたもの）、頭文字は名前の頭の 2 文字、色は名前から決める。
  // 設定で替えた分だけを、このページのキーごとにこのブラウザへ残す
  var PAINTS = ['tab', 'head', 'band', 'bg'];
  var PAINT_NAMES = { tab: 'タブ', head: '案件名', band: 'ツールバー', bg: '背景' };
  var baseTitle = document.title;
  var baseIcon = null;
  function projectName() {
    var given = (html.dataset.reviewProject || '').trim();
    if (given) return given;
    var t = baseTitle.replace(/[\s　]*(?:の)?(?:質問箱|案の一覧|受け付け箱)$/, '').trim();
    return t || baseTitle.trim() || KEY;
  }
  function initialsOf(name) {
    return Array.from(name.replace(/[\s　\-_.・:：/]+/g, '')).slice(0, 2).join('').toUpperCase() || '?';
  }
  // 名前の文字から色相を決める（FNV-1a。似た名前でも色相が散る）。白い頭文字が読める濃さにそろえる
  function colorOf(name) {
    var x = 0x811c9dc5;
    Array.from(name).forEach(function (c) { x = Math.imul(x ^ c.codePointAt(0), 0x01000193) >>> 0; });
    var h = x % 360;
    var s = 0.55, l = 0.42;
    var f = function (n) {
      var k = (n + h / 30) % 12;
      var v = l - s * Math.min(l, 1 - l) * Math.max(-1, Math.min(k - 3, 9 - k, 1));
      return ('0' + Math.round(v * 255).toString(16)).slice(-2);
    };
    return '#' + f(0) + f(8) + f(4);
  }
  function projectNow() {
    var saved = load('project', {}) || {};
    var name = typeof saved.name === 'string' && saved.name.trim() ? saved.name.trim() : projectName();
    var paint = {};
    PAINTS.forEach(function (k) { paint[k] = !(saved.paint && saved.paint[k] === false); });
    return {
      name: name,
      initials: typeof saved.initials === 'string' && saved.initials.trim() ? saved.initials.trim().slice(0, 2) : initialsOf(name),
      color: /^#[0-9a-f]{6}$/i.test(saved.color || '') ? saved.color : colorOf(name),
      paint: paint, saved: saved
    };
  }
  function setProject(field, value) {
    var saved = load('project', {}) || {};
    if (value == null) delete saved[field]; else saved[field] = value;
    store('project', saved);
    applyProject();
  }
  function iconHref(pj) {
    var svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="12" fill="' + pj.color + '"/>'
      + '<text x="32" y="43" font-family="-apple-system,BlinkMacSystemFont,Helvetica,Arial,sans-serif" font-size="' + (Array.from(pj.initials).length > 1 ? 30 : 38)
      + '" font-weight="800" text-anchor="middle" fill="#fff">' + pj.initials.replace(/[<>&"]/g, '') + '</text></svg>';
    return 'data:image/svg+xml,' + encodeURIComponent(svg);
  }
  var projectEl = null;
  function applyProject() {
    var pj = projectNow();
    html.style.setProperty('--rh-pj', pj.color);
    // ポータル（scripts/portal.py）の右に開かれているときは、案件の名前・頭文字・色をポータルに送る。
    // 設定で変えた値はこのブラウザにだけ残るので、ポータルの左の列は、ページから送らないと同じにならない
    if (window.parent !== window) {
      window.parent.postMessage({ type: 'review-inbox-portal-project', name: pj.name, initials: pj.initials, color: pj.color }, '*');
    }
    PAINTS.forEach(function (k) { html.toggleAttribute('data-rh-pj-' + k, pj.paint[k]); });
    // タブ: 案件の色の ■ に頭文字を白で抜いたアイコンと、案件名で始まる題
    var link = document.querySelector('link[rel~="icon"]');
    if (baseIcon === null) baseIcon = link ? link.getAttribute('href') : '';
    if (pj.paint.tab) {
      if (!link) { link = el('link', { rel: 'icon' }); document.head.appendChild(link); }
      link.setAttribute('href', iconHref(pj));
      document.title = baseTitle.indexOf(pj.name) === 0 ? baseTitle : pj.name + ' ' + baseTitle;
    } else {
      if (link && baseIcon) link.setAttribute('href', baseIcon); else if (link) link.remove();
      document.title = baseTitle;
    }
    // 帯の札: 色の四角に頭文字、横に太い案件名
    if (bar && !projectEl) {
      projectEl = el('div', { className: 'rh-pj', role: 'img' }, [
        el('span', { className: 'rh-pj-mark', 'aria-hidden': 'true' }),
        el('span', { className: 'rh-pj-text' }, [el('span', { className: 'rh-pj-title' }), el('span', { className: 'rh-pj-kind', 'aria-hidden': 'true' })])
      ]);
      bar.insertBefore(projectEl, bar.firstChild);
    }
    if (projectEl) {
      projectEl.hidden = !pj.paint.head;
      projectEl.setAttribute('aria-label', '案件: ' + pj.name);
      projectEl.querySelector('.rh-pj-mark').textContent = pj.initials;
      projectEl.querySelector('.rh-pj-title').textContent = pj.name;
      projectEl.querySelector('.rh-pj-kind').textContent = lookOnly ? '案の一覧' : '質問箱';
    }
    Array.prototype.forEach.call(document.querySelectorAll('.rh-pj-paint button'), function (b) {
      b.setAttribute('aria-pressed', String(pj.paint[b.dataset.paint]));
    });
  }
  // 欄には、替えた値か、名前から決まる既定を出す。打っている欄は触らない
  function paintProjectForm() {
    var pj = projectNow();
    Array.prototype.forEach.call(document.querySelectorAll('.rh-pj-form input'), function (inp) {
      if (document.activeElement !== inp) inp.value = pj[inp.dataset.pj];
    });
  }

  // 紙吹雪と紙テープ。small は押したボタンから小さく、big は画面の左右下から盛大に打ち上げる。
  // 1 枚の canvas に描き、全部落ちたら消す。動きを減らす設定の端末では出さない
  var PARTY_COLORS = ['#FF5A5F', '#FFB400', '#3EC300', '#00A6ED', '#7B61FF', '#FF7AC6', '#FFE45C', '#2DD4BF'];
  var party = null;
  function confetti(size, from) {
    if (reduced() || readParty() === 'off' || (size === 'small' && readParty() !== 'all')) return;
    if (!party) {
      var cv = el('canvas', { className: 'rh-confetti', 'aria-hidden': 'true' });
      document.body.appendChild(cv);
      party = { cv: cv, ctx: cv.getContext('2d'), bits: [], last: 0, raf: 0 };
    }
    var W = window.innerWidth, H = window.innerHeight, k = Math.max(0.6, Math.min(1.4, H / 900));
    var rnd = function (a, b) { return a + Math.random() * (b - a); };
    var pick = function () { return PARTY_COLORS[Math.floor(Math.random() * PARTY_COLORS.length)]; };
    // 高さは画面の高さに合わせる。big は画面の 4〜8 割まで上がり、ゆっくり舞い落ちる
    var shoot = function (x, y, angle, spread, speed, n, ribbons, life) {
      for (var i = 0; i < n + ribbons; i++) {
        var a = (angle + rnd(-spread, spread)) * Math.PI / 180, v = rnd(speed * 0.6, speed) * k;
        var ribbon = i >= n;
        party.bits.push({
          x: x, y: y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, c: pick(), t: 0, life: rnd(life[0], life[1]),
          drag: size === 'big' ? (ribbon ? 0.975 : 0.97) : 0.955,
          ribbon: ribbon, trail: ribbon ? [] : null, len: rnd(16, 30), wave: rnd(4, 9), ph: rnd(0, 6.28),
          w: rnd(6, 11), h: rnd(9, 16), rot: rnd(0, 6.28), vr: rnd(-12, 12), round: Math.random() < 0.3
        });
      }
    };
    if (size === 'big') {
      shoot(-10, H + 10, -62, 12, 40, 120, 10, [5, 7.5]);
      shoot(W + 10, H + 10, -118, 12, 40, 120, 10, [5, 7.5]);
      // 一拍おいて真ん中からもう一発
      setTimeout(function () { shoot(W * 0.5, H + 10, -90, 20, 36, 80, 8, [4.5, 7]); }, 320);
    } else {
      var r = from && from.getBoundingClientRect ? from.getBoundingClientRect() : null;
      var x = r && r.width ? r.left + r.width / 2 : W / 2, y = r && r.height ? r.top + r.height / 2 : H * 0.6;
      shoot(x, y, -90, 38, 15, 28, 3, [1.8, 2.8]);
    }
    if (!party.raf) { party.last = performance.now(); party.raf = requestAnimationFrame(partyFrame); }
  }
  function partyFrame(now) {
    var p = party, dt = Math.min(0.05, (now - p.last) / 1000);
    p.last = now;
    var dpr = window.devicePixelRatio || 1, W = window.innerWidth, H = window.innerHeight;
    if (p.cv.width !== Math.round(W * dpr) || p.cv.height !== Math.round(H * dpr)) { p.cv.width = Math.round(W * dpr); p.cv.height = Math.round(H * dpr); }
    var c = p.ctx;
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    c.clearRect(0, 0, W, H);
    var f = dt * 60;
    p.bits = p.bits.filter(function (b) {
      b.t += dt;
      // 紙は空気でゆっくり落ち、横に揺れる。紙テープは重く、軌跡を残してうねる
      var drag = Math.pow(b.drag, f);
      b.vx *= drag; b.vy = b.vy * drag + (b.ribbon ? 0.24 : 0.2) * f;
      if (b.vy > (b.ribbon ? 3 : 2.2)) b.vy = b.ribbon ? 3 : 2.2;
      b.x += (b.vx + (b.ribbon ? 0 : Math.sin(b.t * 5 + b.ph) * 1.4)) * f;
      b.y += b.vy * f;
      b.rot += b.vr * dt;
      var fade = Math.min(1, (b.life - b.t) / 0.6);
      if (fade <= 0 || b.y > H + 80) return false;
      c.globalAlpha = fade;
      if (b.ribbon) {
        b.trail.unshift({ x: b.x + Math.sin(b.t * 9 + b.ph) * b.wave, y: b.y });
        if (b.trail.length > b.len) b.trail.pop();
        c.strokeStyle = b.c;
        c.lineWidth = 4;
        c.lineCap = 'round';
        c.lineJoin = 'round';
        c.beginPath();
        b.trail.forEach(function (q, i) { if (i) c.lineTo(q.x, q.y); else c.moveTo(q.x, q.y); });
        c.stroke();
      } else {
        c.save();
        c.translate(b.x, b.y);
        c.rotate(b.rot);
        // 裏返るように縦を伸び縮みさせる
        c.scale(1, Math.cos(b.t * 7 + b.ph));
        c.fillStyle = b.c;
        if (b.round) { c.beginPath(); c.arc(0, 0, b.w / 2, 0, 6.283); c.fill(); }
        else c.fillRect(-b.w / 2, -b.h / 2, b.w, b.h);
        c.restore();
      }
      return true;
    });
    c.globalAlpha = 1;
    if (p.bits.length) p.raf = requestAnimationFrame(partyFrame);
    else { p.raf = 0; c.clearRect(0, 0, W, H); }
  }

  // 1 列（既定）と 2 列
  function setCols(n) {
    document.body.classList.toggle('rh-two', n === '2');
    Array.prototype.forEach.call(document.querySelectorAll('.rh-settings .rh-cols button'), function (b) {
      b.setAttribute('aria-pressed', String(b.dataset.cols === n));
    });
    store('cols', n);
  }

  // 「まだ選んでいない案だけ」は、押した時点の状態で隠す案を決める。
  // その後に選んだ案は、コメントを書いている途中に消えないよう、次に押し直すまで残す
  function setOnly(on) {
    if (on) recs.forEach(function (r) { r.el.classList.toggle('rh-hid', !!entry(r.id).choice); });
    document.body.classList.toggle('rh-only', on);
    bar.querySelector('.rh-only-cb').checked = on;
    store('only', on);
    paintEmptyGroups(on);
  }
  // 案が全部隠れた並び・節は、見出しごと隠す（見出しだけが残らないように）
  function paintEmptyGroups(on) {
    var shown = function (box) {
      return Array.prototype.some.call(box.querySelectorAll('[data-review-id]'), function (n) {
        return !n.closest('[data-review-past]') && !n.classList.contains('rh-hid');
      });
    };
    Array.prototype.forEach.call(document.querySelectorAll('.rh-grid'), function (g) {
      if (g.closest('[data-review-past]')) return;
      var empty = on && !shown(g);
      g.classList.toggle('rh-empty', empty);
      var h = g.previousElementSibling;
      if (h && /^H[1-6]$/.test(h.tagName)) h.classList.toggle('rh-empty', empty);
    });
    Array.prototype.forEach.call(document.querySelectorAll('section, .rh-section'), function (sec) {
      if (!sec.querySelector('[data-review-id]')) return;
      sec.classList.toggle('rh-empty', on && !shown(sec));
    });
  }

  function openAsk(rec) {
    if (!rec.askBox) return;
    reveal(rec);
    if (isFolded(rec)) rec.el.setAttribute('data-open', '');
    rec.askBox.hidden = false;
    if (entry(rec.id).choice === 'ask' && !rec.askInput.value) rec.askInput.value = entry(rec.id).note;
    rec.askInput.focus();
  }
  // 質問箱のカードでは、ひと言の欄はふだん隠し、ほか・待って・I・「ひと言を書く」のときだけ出す
  function openCompose(rec, key) {
    if (!rec.composeBox) { openNote(rec); return; }
    if (isFolded(rec)) rec.el.setAttribute('data-open', '');
    rec.composeLabel.textContent = key === 'wait' ? '待って: 何を待つか、いつまでか' : 'ほか: どうしたいか';
    rec.composeHint.textContent = 'Enter で送信。Shift+Enter で改行';
    rec.composeBox.removeAttribute('data-empty');
    rec.composeInput.value = entry(rec.id).note;
    rec.composeBox.hidden = false;
    rec.el.setAttribute('data-composing', '');
    rec.composeInput.focus();
  }
  function openNote(rec) {
    rec.el.setAttribute('data-note-open', '');
    if (isFolded(rec)) rec.el.setAttribute('data-open', '');
    rec.note.focus();
  }
  // 写真や動く見本のある案は見る画面で開く。無い案（決めること・報告など）は、最初の答えのボタンへ移る
  function openOrFocus(rec) {
    if (rec.views && rec.views.length) { openViewer(rec, 0, rec.el, rec.shots[0] && rec.shots[0].img); return; }
    reveal(rec);
    // 答えのボタンにはフォーカスを置かない（Enter をもう一度押すと答えが付いてしまうため）。たたまれていれば開くだけ
    if (rec.el.classList.contains('rh-answered')) toggleOpen(rec.el);
    rec.el.focus({ preventScroll: true });
    setCurrent(rec);
  }
  // たたんだカードの動画と音声を止める。たたむと見えなくなり、音だけが鳴り続けるため
  function pauseMedia(root) {
    Array.prototype.forEach.call(root.querySelectorAll('video, audio'), function (m) { if (!m.paused) m.pause(); });
  }
  // 答えたカードを開く・たたむ。たたんだら、中の動画と音声を止める
  function toggleOpen(card) { if (!card.toggleAttribute('data-open')) pauseMedia(card); }
  function isFolded(rec) { return rec.el.classList.contains('rh-answered') && !rec.el.hasAttribute('data-open'); }
  // J・K は画面の位置ではなく、案の並び順といまの案から次と前を決める
  // （位置で探すと、2 列で右の列を飛ばす・スクロールの途中で押すとずれる・K が同じ案から動かない）
  // origin: 起点の案。答えたあとに次へ進むときは、答えた案から数える
  function goUnchosen(dir, all, origin) {
    var list = (all ? actives() : unchosen()).filter(function (r) { return r.el.offsetParent !== null; });
    if (!list.length) { toast(lookOnly ? 'すべて選びました' : 'すべて答えました'); return; }
    var order = actives();
    var from = origin || curItem();
    var k = from ? order.indexOf(from) : (dir > 0 ? -1 : order.length);
    // まだ何も触っていない最初の J は、画面の上の案そのものも行き先に入れる（1-1 を飛ばさないように）
    if (!curRec && from && dir > 0) k -= 1;
    var t = null;
    for (var j = 1; j <= order.length && !t; j++) {
      var r = order[((k + dir * j) % order.length + order.length) % order.length];
      if (list.indexOf(r) >= 0) t = r;
    }
    scrollToCard(t || list[0], true);
  }

  // ---- JSON でコピー（予備の返し方） ----
  function copy() {
    var out = itemsOut();
    var text = JSON.stringify(out, null, 2);
    var done = function () { toast(out.length + ' 件をコピーしました'); };
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(done, function () { fallbackCopy(text, done); });
    } else {
      fallbackCopy(text, done);
    }
  }
  // http の LAN の住所など、クリップボードの API が使えない画面向け
  function fallbackCopy(text, done) {
    var ta = el('textarea', { readonly: '', className: 'rh-offscreen' });
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    ta.remove();
    if (ok) { done(); return; }
    // それでも写せないときは、全文を選んだ状態で見せて手で写してもらう
    var old = document.querySelector('.rh-manual');
    if (old) old.remove();
    var manual = el('textarea', { readonly: '', className: 'rh-manual', 'aria-label': 'コメントの JSON' });
    manual.value = text;
    (overlay === 'view' ? V.side : bar).appendChild(manual);
    manual.focus();
    manual.select();
    toast('自動でコピーできませんでした。下の欄の全文を選択してあるので、そのままコピーしてください');
  }

  // ---- 知らせ ----
  var toastEl = null;
  var toastTimer = 0;
  function toast(msg) {
    toastEl.textContent = msg;
    toastEl.setAttribute('data-show', '');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toastEl.removeAttribute('data-show'); }, 2800);
  }

  // ---- 開いている画面（見る画面・比べる画面）と hash ----
  var overlay = null; // null | 'view' | 'compare'
  var returnTo = null;
  var routeDone = null;
  var inerted = [];

  function hashForView(rec, i) { return '#view=' + encodeURIComponent(rec.id) + '/' + (i + 1); }
  function parseHash() {
    var h = location.hash.slice(1);
    var m = /^view=([^/]+)\/(\d+)$/.exec(h);
    if (m) {
      var vid = safeDecode(m[1]);
      var r = vid != null && has(byId, vid) ? byId[vid] : null;
      if (r) return { type: 'view', rec: r, index: Math.max(0, parseInt(m[2], 10) - 1) };
    }
    m = /^compare=(.+)$/.exec(h);
    if (m) {
      var ids = m[1].split(',').map(safeDecode).filter(function (id, i, all) { return id != null && has(byId, id) && all.indexOf(id) === i; });
      if (ids.length >= 2) return { type: 'compare', ids: ids.slice(0, MAX_COMPARE) };
    }
    var id = safeDecode(h);
    if (id && has(byId, id)) return { type: 'card', rec: byId[id] };
    return null;
  }
  var linked = null;  // 「#カードの ID」で開いたカード
  var pushedLen = 0; // 開いたときの履歴の長さ。動く見本の中で移った分を、閉じるときにまとめて戻るため
  function navigate(hash, push) {
    var url = location.pathname + location.search + hash;
    if (push) { history.pushState({ rh: ((history.state && history.state.rh) || 0) + 1 }, '', url); pushedLen = history.length; }
    else history.replaceState(history.state, '', url);
    route();
  }
  function route() {
    var r = parseHash();
    var was = overlay;
    if (r && r.type === 'view') {
      if (overlay === 'compare') hideCompare();
      showView(r.rec, r.index);
    } else if (r && r.type === 'compare') {
      if (overlay === 'view') hideViewer();
      showCompare(r.ids);
    } else {
      if (overlay === 'view') hideViewer();
      if (overlay === 'compare') hideCompare();
    }
    if (overlay && !was) lockPage(true);
    if (!overlay && was) { lockPage(false); restoreFocus(); }
    if (r && r.type === 'card') {
      // 同じカードをもう一度指されたときも移れるよう、# は使ったら消す。ページを読み直したときに、見ていた所から離れないためでもある
      history.replaceState(history.state, '', location.pathname + location.search);
      linked = r.rec;
      reveal(linked);
      scrollToCard(linked, true);
    }
    if (routeDone) { var f = routeDone; routeDone = null; f(); }
  }
  function closeOverlay() {
    // 動く見本の中で移った分の履歴を、閉じる前に捨てる（iframe を外すと消える）
    if (overlay === 'view' && V.iframe) setLive(null);
    var back = history.state && history.state.rh;
    var doClose = function () {
      if (back) {
        // 動く見本の中で移った分の履歴は iframe を外しても残るので、その分も一度に戻る
        var extra = pushedLen ? Math.max(0, history.length - pushedLen) : 0;
        return new Promise(function (res) { routeDone = res; history.go(-(1 + extra)); });
      }
      navigate('', false);
      return null;
    };
    var target = overlay === 'view' && history.state && history.state.rh === 1 ? sharedTarget() : null;
    if (target && useShared()) {
      V.img.style.viewTransitionName = 'rh-shot';
      var t = document.startViewTransition(function () {
        V.img.style.viewTransitionName = '';
        return Promise.resolve(doClose()).then(function () { target.style.viewTransitionName = 'rh-shot'; });
      });
      t.finished.then(clearName, clearName);
      function clearName() { target.style.viewTransitionName = ''; }
    } else {
      doClose();
    }
  }
  // 一覧の写真から見る画面へ、写真が拡大して移る動き（theme.css で --rh-open-transition: shared のとき）
  function useShared() {
    return !!document.startViewTransition && !reduced() && cssVar('--rh-open-transition') === 'shared';
  }
  function sharedTarget() {
    var v = currentView();
    if (!v || v.kind !== 'image') return null;
    var r = v.shot.img.getBoundingClientRect();
    return r.width ? v.shot.img : null;
  }
  function lockPage(on) {
    html.classList.toggle('rh-locked', on);
    if (on) {
      inerted = Array.prototype.filter.call(document.body.children, function (n) {
        return n !== V.root && n !== C.root && n !== toastEl && n !== keySheet && !n.inert;
      });
      inerted.forEach(function (n) { n.inert = true; });
    } else {
      inerted.forEach(function (n) { n.inert = false; });
      inerted = [];
    }
  }
  function restoreFocus() {
    var rec = lastViewed;
    var t = returnTo;
    // 見る画面で別の案へ移っていたら、その案のカードへ戻る
    if (rec && (!t || !rec.el.contains(t))) t = rec.el;
    if (rec) reveal(rec);
    // 戻る先が隠れていたら（比べる案が 1 つになって「並べて比べる」が消えたなど）、案のカードへ戻る
    if (t && t.offsetParent === null && rec) t = rec.el;
    if (!t) return;
    var past = t.closest && t.closest('details');
    if (past && !past.open) past.open = true;
    t.focus({ preventScroll: true });
    var b = t.getBoundingClientRect();
    if (b.top < barBottom() || b.bottom > window.innerHeight) {
      (rec ? rec.el : t).scrollIntoView({ block: 'center', behavior: 'auto' });
    }
    if (rec) setCurrent(rec);
    returnTo = null;
  }
  function focusables(root) {
    return Array.prototype.filter.call(
      root.querySelectorAll('a[href], button:not([disabled]), textarea, input, select, iframe, [tabindex]:not([tabindex="-1"])'),
      function (n) { return n.getClientRects().length > 0 && !n.closest('[hidden]'); }
    );
  }
  // Tab がこの画面の外へ出ないようにする（外は inert にもしてある）
  function trapTab(e, root) {
    var f = focusables(root);
    if (!f.length) { e.preventDefault(); root.focus(); return; }
    var a = document.activeElement;
    var i = f.indexOf(a);
    if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
    else if (!e.shiftKey && (i === -1 || i === f.length - 1)) { e.preventDefault(); f[0].focus(); }
  }

  // ---- 見る画面 ----
  var V = {};
  var E = {};
  var P = null; // 書いている途中のピン { pin, isNew, before }
  var lastViewed = null;
  var confirmTimer = 0;

  function buildViewer() {
    V.progress = el('nav', { className: 'rh-progress rh-v-progress', 'aria-label': noun() + 'ごとの進み具合' });
    buildProgress(V.progress);
    var count = el('span', { className: 'rh-v-count' });
    var save = el('span', { className: 'rh-v-save', role: 'status' });
    countEls.push(count);
    saveEls.push(save);
    V.close = el('button', { type: 'button', className: 'rh-v-close', 'aria-label': '閉じる', title: '閉じる　Esc', 'aria-keyshortcuts': 'Escape' }, [icon('close'), el('span', { className: 'rh-v-close-label', text: '閉じる' })]);
    V.top = el('div', { className: 'rh-v-top' }, [V.progress, el('div', { className: 'rh-v-status' }, [count, save]), V.close]);

    V.img = el('img', { className: 'rh-v-img', alt: '', draggable: 'false' });
    V.pins = el('div', { className: 'rh-v-pins' });
    V.frame = el('div', { className: 'rh-v-frame' }, [V.img, V.pins]);
    V.canvas = el('div', { className: 'rh-v-canvas' }, [V.frame]);
    V.iframe = null;
    V.liveOpen = el('a', { className: 'rh-v-live-open', target: '_blank', rel: 'noopener', text: '別タブで開く' });
    V.text = el('div', { className: 'rh-v-text', hidden: '', tabindex: '0' });
    V.live = el('div', { className: 'rh-v-live', hidden: '' }, [
      el('p', { className: 'rh-v-live-note' }, ['この枠に表示されないときは、「', V.liveOpen, '」から確認してください'])
    ]);
    V.empty = el('p', { className: 'rh-v-empty', hidden: '', text: 'この' + noun() + 'には写真がありません' });
    V.prev = el('button', { type: 'button', className: 'rh-v-prev', 'aria-label': '前の写真', title: '前の写真　←' }, [icon('prev')]);
    V.next = el('button', { type: 'button', className: 'rh-v-next', 'aria-label': '次の写真', title: '次の写真　→' }, [icon('next')]);
    V.cutLabel = el('span', { className: 'rh-v-cut-label' });
    V.cutName = el('span', { className: 'rh-v-cut-name' });
    V.cut = el('div', { className: 'rh-v-cut', 'aria-hidden': 'true' }, [V.cutLabel, V.cutName]);
    V.doneText = el('p', { className: 'rh-v-done-text' });
    V.doneBack = el('button', { type: 'button', className: 'rh-btn rh-v-done-back', text: '一覧に戻る' });
    V.doneStay = el('button', { type: 'button', className: 'rh-btn rh-v-done-stay', text: 'このまま見る' });
    V.doneCopy = el('button', { type: 'button', className: 'rh-btn rh-v-done-copy', hidden: '', text: 'コメントを JSON でコピー' });
    V.done = el('div', { className: 'rh-v-done', hidden: '', role: 'status' }, [
      el('p', { className: 'rh-v-done-title', text: lookOnly ? 'すべて見終わりました' : 'すべて答えました' }),
      V.doneText,
      el('div', { className: 'rh-v-done-actions' }, [V.doneBack, V.doneStay, V.doneCopy])
    ]);
    buildEditor();
    V.stage = el('div', { className: 'rh-v-stage' }, [V.canvas, V.live, V.text, V.empty, V.prev, V.next, E.root, V.cut, V.done]);

    V.cap = el('span', { className: 'rh-v-cap' });
    V.pos = el('span', { className: 'rh-v-pos' });
    V.zoom = el('button', { type: 'button', className: 'rh-v-zoom', 'aria-pressed': 'false', title: '写真を拡大します　Z。拡大中はドラッグで動かせます' }, [icon('zoom'), el('span', { text: '拡大' })]);
    V.ext = el('a', { className: 'rh-v-external', target: '_blank', rel: 'noopener', text: '別タブで開く' });
    V.tools = el('div', { className: 'rh-v-tools' }, [
      el('p', { className: 'rh-v-where' }, [V.cap, V.pos]),
      el('span', { className: 'rh-v-hint-pin', text: '写真を押すとピンを立てられます' }),
      V.zoom, V.ext
    ]);
    V.strip = el('div', { className: 'rh-v-strip', role: 'group', 'aria-label': 'この' + noun() + 'の写真' });
    V.main = el('div', { className: 'rh-v-main' }, [V.tools, V.stage, V.strip]);

    V.screen = el('span', { className: 'rh-v-screen' });
    V.badges = el('span', { className: 'rh-v-badges' });
    V.order = el('span', { className: 'rh-v-order' });
    V.title = el('h2', { className: 'rh-v-title', id: 'rh-v-title' });
    V.section = el('span', { className: 'rh-v-section' });
    V.sectionDesc = el('span', { className: 'rh-v-section-desc' });
    V.secNo = el('span', { className: 'rh-sec-no' });
    V.no = el('span', { className: 'rh-no' });
    V.context = el('p', { className: 'rh-v-context' }, [el('span', { className: 'rh-v-section-row' }, [V.secNo, V.section]), V.sectionDesc]);
    V.more = el('button', { type: 'button', className: 'rh-v-more', 'aria-expanded': 'false', text: '説明とピン' });
    V.desc = el('div', { className: 'rh-v-desc' });
    V.fallback = el('p', { className: 'rh-default' });
    V.choices = choiceGroup('この' + noun() + 'の判断', function (key) { choose(V.rec, key, 'viewer'); });
    // 聞きたい: 一覧のカードと同じ。答えを待つ様子と届いた答えは、カードの表示を写して出す
    V.askBtn = el('button', { type: 'button', className: 'rh-ask-btn', 'aria-keyshortcuts': 'q', title: '内容が分からないときに、担当のエージェントへの質問を書く欄を開きます。Q でも開けます' }, [
      el('span', { className: 'rh-ask-mark', 'aria-hidden': 'true', text: '?' }),
      el('span', { text: '聞きたい' }),
      el('span', { className: 'rh-key', 'aria-hidden': 'true', text: 'Q' })
    ]);
    V.askInput = el('input', { type: 'text', className: 'rh-ask-input', placeholder: '何が分からないかを書いてください。空のまま Enter でも送れます', 'aria-label': 'この' + noun() + 'への質問' });
    V.askSend = el('button', { type: 'button', className: 'rh-btn rh-ask-send', text: '送る' });
    V.askBox = el('div', { className: 'rh-ask-box', hidden: '' }, [V.askInput, V.askSend]);
    V.answer = el('div', { className: 'rh-v-answer', hidden: '' });
    V.ask = el('div', { className: 'rh-v-ask', hidden: '' }, [V.askBtn, V.askBox, V.answer]);
    V.askBtn.addEventListener('click', function () { openViewerAsk(); });
    V.askSend.addEventListener('click', function () { sendViewerAsk(); });
    V.note = el('textarea', { className: 'rh-note rh-v-note', rows: '3', placeholder: 'コメント', 'aria-label': 'この' + noun() + 'へのコメント' });
    V.noteHint = el('p', { className: 'rh-v-note-hint', text: 'Enter で保存して次の' + notYet() + 'へ。Shift+Enter で改行' });
    V.cmp = el('button', { type: 'button', className: 'rh-compare-toggle rh-v-compare', 'aria-pressed': 'false', 'aria-keyshortcuts': 'c' }, [
      el('span', { className: 'rh-compare-mark', 'aria-hidden': 'true' }),
      el('span', { text: '比べる案に入れる' }),
      el('span', { className: 'rh-key', 'aria-hidden': 'true', text: 'C' })
    ]);
    V.pinEmpty = el('p', { className: 'rh-v-pin-empty', text: '写真を押すと、その場所にピンを立てて書き込めます' });
    V.pinList = el('ol', { className: 'rh-v-pinlist' });
    V.keys = el('dl', { className: 'rh-v-keys' });
    V.side = el('aside', { className: 'rh-v-side', 'aria-label': '判断とコメント' }, [
      el('div', { className: 'rh-v-head' }, [
        V.context,
        el('p', { className: 'rh-v-meta' }, [V.screen, V.badges, V.order]),
        el('div', { className: 'rh-v-titlerow' }, [V.no, V.title]),
        V.more
      ]),
      el('div', { className: 'rh-v-detail' }, [V.desc]),
      V.fallback,
      V.ask,
      V.choices,
      V.note,
      V.noteHint,
      V.cmp,
      el('section', { className: 'rh-v-pinsec', 'aria-label': 'ピン' }, [el('h3', { className: 'rh-v-pinsec-title', text: 'ピン' }), V.pinEmpty, V.pinList]),
      V.keys
    ]);
    V.split = el('div', { className: 'rh-v-split', role: 'separator', 'aria-orientation': 'vertical', 'aria-label': '右の欄の幅', tabindex: '0', title: 'ドラッグで右の欄の幅を変えられます。ダブルクリックで元の幅に戻ります' });
    V.body = el('div', { className: 'rh-v-body' }, [V.main, V.split, V.side]);
    V.announce = el('div', { className: 'rh-sr', 'aria-live': 'polite' });
    V.root = el('div', { className: 'rh-viewer', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'rh-v-title', hidden: '', tabindex: '-1' }, [
      V.top,
      V.body,
      V.announce
    ]);
    document.body.appendChild(V.root);

    V.close.addEventListener('click', closeOverlay);
    V.prev.addEventListener('click', function () { step(-1); });
    V.next.addEventListener('click', function () { step(1); });
    V.zoom.addEventListener('click', function () { setZoom(!V.zoomed); });
    V.cmp.addEventListener('click', function () { toggleCompare(V.rec); });
    V.more.addEventListener('click', function () {
      var open = !V.side.hasAttribute('data-expanded');
      V.side.toggleAttribute('data-expanded', open);
      V.more.setAttribute('aria-expanded', String(open));
    });
    V.doneBack.addEventListener('click', closeOverlay);
    V.doneStay.addEventListener('click', function () { hideDone(); V.root.focus(); });
    V.doneCopy.addEventListener('click', copy);
    V.note.addEventListener('input', function () { V.typingId = V.rec.id; typingStart(V.rec.id); setNote(V.rec, V.note.value, V.note); });
    V.note.addEventListener('blur', function () { typingEnd(V.typingId); V.typingId = null; });
    V.img.addEventListener('load', function () { V.frame.removeAttribute('data-loading'); layout(); placeEditor(); });
    V.img.addEventListener('error', function () { V.frame.removeAttribute('data-loading'); });
    bindGestures();
    // 操作の層を、しばらく触らないと引かせる（theme.css が [data-idle] を使う）
    var idleTimer = 0;
    var wake = function () {
      V.root.removeAttribute('data-idle');
      clearTimeout(idleTimer);
      idleTimer = setTimeout(function () { V.root.setAttribute('data-idle', ''); }, 2600);
    };
    V.root.addEventListener('pointermove', wake);
    V.root.addEventListener('keydown', wake);
    if (window.ResizeObserver) new ResizeObserver(function () { layout(); placeEditor(); }).observe(V.canvas);
    buildSplit();
  }

  // ---- 写真と右の欄の境のつまみ。ドラッグで右の欄の幅を変え、ページごとに覚える ----
  var SIDE_MIN = 300, STAGE_MIN = 320;
  var narrow = matchMedia('(max-width:760px)');
  var sideW = 0; // 覚えている幅。0 はテーマの幅のまま
  // 幅を写真に STAGE_MIN を残す範囲に収めて当て、当てた幅を返す。room は .rh-v-body の幅（ドラッグ中は測り直さない）
  function setSide(w, room) {
    // スマホでは右の欄が下に回るので、幅は持たない
    if (!w || narrow.matches) { V.body.style.removeProperty('--rh-side-w'); return 0; }
    w = Math.round(clamp(w, SIDE_MIN, (room || V.body.getBoundingClientRect().width) - STAGE_MIN));
    V.body.style.setProperty('--rh-side-w', w + 'px');
    V.split.setAttribute('aria-valuenow', w);
    return w;
  }
  function keepSide(w) { sideW = w; store('side-w', w); }
  function applySide() { if (!V.root.hidden) setSide(sideW); }
  function buildSplit() {
    sideW = load('side-w', 0) || 0;
    var startX = 0, startW = 0, room = 0, last = 0;
    function move(e) { last = setSide(startW + startX - e.clientX, room); }
    function end(e) {
      V.split.removeEventListener('pointermove', move);
      V.split.removeAttribute('data-dragging');
      if (last) keepSide(last);
      if (V.split.hasPointerCapture(e.pointerId)) V.split.releasePointerCapture(e.pointerId);
    }
    V.split.addEventListener('pointerdown', function (e) {
      if (e.button !== 0) return;
      e.preventDefault();
      startX = e.clientX;
      startW = V.side.getBoundingClientRect().width;
      room = V.body.getBoundingClientRect().width;
      last = 0;
      V.split.setPointerCapture(e.pointerId);
      V.split.setAttribute('data-dragging', '');
      V.split.addEventListener('pointermove', move);
      V.split.addEventListener('pointerup', end, { once: true });
      V.split.addEventListener('pointercancel', end, { once: true });
    });
    V.split.addEventListener('dblclick', function () { keepSide(0); setSide(0); });
    V.split.addEventListener('keydown', function (e) {
      var d = e.key === 'ArrowLeft' ? 24 : e.key === 'ArrowRight' ? -24 : 0;
      if (!d) return;
      e.preventDefault();
      e.stopPropagation();
      keepSide(setSide(V.side.getBoundingClientRect().width + d));
    });
    // 窓の幅が変わったら、写真の幅を残すよう収め直す（スマホ幅をまたいでも resize は来る）
    window.addEventListener('resize', applySide);
  }

  function currentView() { return V.rec ? V.rec.views[V.index] || null : null; }

  function openViewer(rec, index, opener, srcImg) {
    if (!overlay) returnTo = opener || rec.el;
    var push = overlay !== 'view';
    var run = function () { navigate(hashForView(rec, index), push); };
    if (!overlay && srcImg && useShared() && srcImg.getBoundingClientRect().width) {
      srcImg.style.viewTransitionName = 'rh-shot';
      var t = document.startViewTransition(function () {
        srcImg.style.viewTransitionName = '';
        run();
        V.img.style.viewTransitionName = 'rh-shot';
        return (V.img.decode ? V.img.decode() : Promise.resolve()).then(layout, noop);
      });
      t.finished.then(clearName, clearName);
    } else {
      run();
    }
    function clearName() { V.img.style.viewTransitionName = ''; }
  }
  function go(rec, index) {
    if (overlay !== 'view') { openViewer(rec, index); return; }
    navigate(hashForView(rec, index), false);
  }

  function showView(rec, index) {
    clearConfirm();
    var opening = overlay !== 'view';
    var prev = V.rec;
    var switched = prev !== rec;
    if (P) settlePin();
    // コメントの欄にフォーカスを残したまま別の案に移ったときも、前の案の「書いている」を外す
    if (switched && V.typingId) { typingEnd(V.typingId); V.typingId = null; }
    hideDone();
    V.rec = rec;
    lastViewed = rec;
    V.index = clamp(index, 0, Math.max(0, rec.views.length - 1));
    if (switched) {
      if (V.zoomed) setZoom(false, true);
      renderSide();
    }
    renderStrip();
    renderStage();
    if (opening) {
      overlay = 'view';
      V.root.hidden = false;
      applySide();
      V.root.removeAttribute('data-idle');
      V.root.focus({ preventScroll: true });
      layout();
    } else if (switched && prev) {
      cut(orderOf(rec) > orderOf(prev) ? 'next' : 'prev', rec);
    }
    setCurrent(rec);
    paintProgress();
  }
  function hideViewer() {
    clearConfirm();
    if (P) settlePin();
    hideDone();
    setZoom(false, true);
    V.root.hidden = true;
    setLive(null);
    overlay = null;
    paintProgress();
  }

  function renderSide() {
    var rec = V.rec;
    if (!rec) return;
    var e = entry(rec.id);
    V.screen.textContent = rec.screen;
    V.screen.hidden = !rec.screen;
    V.badges.textContent = rec.past ? '過去の' + noun() : rec.badges.join(' ');
    V.badges.hidden = !V.badges.textContent;
    var s = seqFor(rec);
    V.order.textContent = noun() + ' ' + (s.indexOf(rec) + 1) + ' / ' + s.length;
    V.no.textContent = rec.no || '';
    V.no.hidden = !rec.no;
    V.secNo.textContent = rec.secNo ? String(rec.secNo) : '';
    V.secNo.hidden = !rec.secNo;
    V.title.textContent = rec.title;
    V.section.textContent = rec.sectionTitle || '';
    V.sectionDesc.textContent = rec.sectionDesc || '';
    V.sectionDesc.hidden = !rec.sectionDesc;
    V.context.hidden = !rec.sectionTitle && !rec.sectionDesc;
    // 改行・太字・箇条書きが消えないよう、ページに書いた形のまま写す
    V.desc.innerHTML = rec.descEl ? rec.descEl.innerHTML : '';
    V.fallback.textContent = rec.defaultEl ? rec.defaultEl.textContent : '';
    V.fallback.setAttribute('data-kind', rec.kind);
    V.fallback.hidden = !rec.defaultEl;
    V.desc.hidden = !textOf(rec.descEl);
    // 型や選択肢が案ごとに違うので、案が替わったら判断のボタンを作り直す
    if (V.choicesFor !== rec) {
      var fresh = choiceGroup('この' + noun() + 'の判断', function (key) { choose(V.rec, key, 'viewer'); }, rec);
      V.choices.parentNode.replaceChild(fresh, V.choices);
      V.choices = fresh;
      V.choicesFor = rec;
      paintViewerKeys(rec);
    }
    paintChoices(V.choices, e.choice, rec);
    V.ask.hidden = !rec.askBox;
    if (V.askFor !== rec) { V.askBox.hidden = true; V.askInput.value = ''; V.askFor = rec; }
    // 質問中の様子（待ちの点・保存の状況）と、届いたエージェントの答えを、カードから写す
    V.answer.textContent = '';
    [e.choice === 'ask' ? rec.answerEl : null, rec.replyEl].forEach(function (src) {
      if (!src || src.hidden) return;
      var copy = V.answer.appendChild(src.cloneNode(true));
      copy.removeAttribute('role'); // 読み上げはカードの側で 1 回だけ
    });
    V.answer.hidden = !V.answer.firstChild;
    if (document.activeElement !== V.note && V.note.value !== e.note) V.note.value = e.note;
    V.root.setAttribute('data-choice', e.choice || '');
    V.cmp.setAttribute('aria-pressed', String(cmp.indexOf(rec.id) >= 0));
    V.cmp.hidden = rec.kind !== 'look'; // 比べるのは見た目を選ぶカードだけ
    renderPinList();
  }

  // 右の欄のキー操作。答えのキーはカードの型と選択肢で決まり、比べるのは見た目を選ぶカードだけ
  function paintViewerKeys(rec) {
    var ch = choicesFor(rec);
    var rows = [['H L ← →', '写真を切り替える'], ['J K ↓ ↑', '次・前の' + noun()],
      [ch.map(function (c) { return c.hot; }).join(' '), ch.map(function (c) { return c.label; }).join('・')], ['I', 'コメントを書く']];
    if (rec.askBox) rows.push(['Q', '聞きたい']);
    rows.push(['Z', '拡大']);
    if (rec.kind === 'look') rows.push(['C', '比べる案に入れる・外す']);
    rows.push(['?', 'キー操作の一覧'], ['Esc', '閉じる']);
    V.keys.replaceChildren.apply(V.keys, rows.map(function (k) { return el('div', {}, [el('dt', { text: k[0] }), el('dd', { text: k[1] })]); }));
  }

  function renderStrip() {
    var rec = V.rec;
    var pins = entry(rec.id).pins;
    if (V.stripFor !== rec) {
      V.stripFor = rec;
      V.strip.textContent = '';
      rec.views.forEach(function (v, i) {
        var b = el('button', { type: 'button', className: 'rh-v-thumb', 'data-kind': v.kind }, [
          v.kind === 'image'
            ? el('span', { className: 'rh-v-thumb-img' }, [el('img', { src: v.shot.img.src, alt: '', loading: 'lazy', draggable: 'false' })])
            : el('span', { className: 'rh-v-thumb-img rh-v-thumb-live' }, [icon('play')]),
          el('span', { className: 'rh-v-thumb-cap', text: v.cap }),
          el('span', { className: 'rh-v-thumb-pins', hidden: '' })
        ]);
        if (v.phone) b.setAttribute('data-phone', '');
        b.addEventListener('click', function () { go(V.rec, i); });
        V.strip.appendChild(b);
      });
    }
    Array.prototype.forEach.call(V.strip.children, function (b, i) {
      var v = rec.views[i];
      var n = v.kind === 'image' ? pins.filter(function (p) { return sameSrc(p.src, v.src); }).length : 0;
      var badge = b.querySelector('.rh-v-thumb-pins');
      badge.hidden = !n;
      badge.textContent = n ? 'ピン ' + n : '';
      if (i === V.index) b.setAttribute('aria-current', 'true'); else b.removeAttribute('aria-current');
      b.setAttribute('aria-label', v.cap + (n ? '　ピン ' + n + ' 件' : ''));
    });
    V.strip.hidden = rec.views.length < 2;
  }

  function renderStage() {
    var rec = V.rec;
    var v = currentView();
    V.root.setAttribute('data-kind', v ? v.kind : 'none');
    V.empty.hidden = !!v;
    if (!v) {
      setLive(null); // 前の案の見本が見えないまま動き続けないように
      V.canvas.hidden = true;
      V.live.hidden = true;
      V.text.hidden = true;
      V.cap.textContent = '';
      V.pos.textContent = '';
      V.ext.hidden = true;
      V.zoom.disabled = true;
      return;
    }
    V.text.hidden = v.kind !== 'text';
    if (v.kind === 'image') {
      V.live.hidden = true;
      setLive(null);
      V.canvas.hidden = false;
      if (V.img.getAttribute('src') !== v.url) {
        V.frame.setAttribute('data-loading', '');
        V.img.src = v.url;
      }
      V.img.alt = v.shot.img.alt || v.cap;
      V.frame.toggleAttribute('data-phone', !!v.phone);
      if (V.img.complete && V.img.naturalWidth) V.frame.removeAttribute('data-loading');
      layout();
      renderPins();
    } else if (v.kind === 'text') {
      V.canvas.hidden = true;
      V.live.hidden = true;
      setLive(null);
      showText(v.url);
    } else {
      V.canvas.hidden = true;
      V.live.hidden = false;
      setLive(v.url, nameJoin(rec.title) + 'の動くサンプル');
      V.liveOpen.href = v.url;
    }
    V.cap.textContent = v.cap;
    V.pos.textContent = (V.index + 1) + ' / ' + rec.views.length;
    V.ext.hidden = false;
    V.ext.href = v.url;
    V.zoom.disabled = v.kind !== 'image';
    var s = seqFor(rec);
    var k = s.indexOf(rec);
    V.prev.disabled = V.index === 0 && k <= 0;
    V.next.disabled = V.index === rec.views.length - 1 && k === s.length - 1;
  }

  // iframe の src を書き換えると、ブラウザの履歴が増えて「戻る」で閉じられなくなる。
  // そのため見本を替えるたびに iframe を作り直す（作るときの読み込みは履歴に残らない）
  // 文字ファイルを読んで、見出し（# で始まる行）だけ太くして出す。中身は textContent で入れるのでタグは効かない
  function showText(url) {
    if (V.textUrl === url) return;
    V.textUrl = url;
    V.text.textContent = '';
    V.text.setAttribute('data-loading', '');
    fetch(url).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.text();
    }).then(function (body) {
      if (V.textUrl !== url) return;
      var doc = el('div', { className: 'rh-v-text-doc' });
      body.replace(/\r\n?/g, '\n').split('\n').forEach(function (line) {
        var h = /^(#{1,6})\s+(.*)$/.exec(line);
        doc.appendChild(h ? el('p', { className: 'rh-v-text-h', 'data-level': String(h[1].length), text: h[2] })
          : el('p', { className: line.trim() ? 'rh-v-text-line' : 'rh-v-text-gap', text: line }));
      });
      V.text.appendChild(doc);
    }).catch(function () {
      if (V.textUrl !== url) return;
      V.text.appendChild(el('p', { className: 'rh-v-empty', text: 'ファイルを読み込めませんでした。別タブで開いて確認してください' }));
    }).then(function () {
      if (V.textUrl === url) { V.text.removeAttribute('data-loading'); V.text.scrollTop = 0; }
    });
  }
  function setLive(url, title) {
    if (V.iframe && V.iframe.getAttribute('src') === url) return;
    if (V.iframe) { V.iframe.remove(); V.iframe = null; }
    if (!url) return;
    V.iframe = el('iframe', { className: 'rh-v-iframe', title: title || '動くサンプル', src: url });
    V.live.insertBefore(V.iframe, V.live.firstChild);
  }

  // 写真は 2 倍までしか広げない（それより大きくすると粗くなる）。図（SVG）は粗くならないので、舞台いっぱいまで広げる。
  // 幅と高さを書いていない SVG は、ブラウザが小さな既定の大きさ（300×150 など）を返すので、上限があると小さいまま出る
  function maxScale(img) { return /\.svg([?#]|$)/i.test(img.currentSrc || img.src || '') ? Infinity : 2; }

  // 写真を舞台に収める大きさを決める。ピンは枠に対する割合で置くので、枠を写真と同じ大きさにする
  function layout() {
    if (overlay !== 'view' && V.root.hidden) return;
    var nw = V.img.naturalWidth;
    var nh = V.img.naturalHeight;
    if (!nw || !nh || V.canvas.hidden) return;
    var cs = getComputedStyle(V.canvas);
    var bw = V.canvas.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    var bh = V.canvas.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
    if (bw <= 0 || bh <= 0) return;
    var fit = Math.min(bw / nw, bh / nh, maxScale(V.img));
    var s = V.zoomed ? Math.max(1, fit * 1.6) : fit;
    V.frame.style.width = Math.round(nw * s) + 'px';
    V.frame.style.height = Math.round(nh * s) + 'px';
  }
  function setZoom(on, quiet) {
    var v = currentView();
    if (on && (!v || v.kind !== 'image')) return;
    var was = V.zoomed;
    V.zoomed = !!on;
    V.root.toggleAttribute('data-zoom', V.zoomed);
    V.zoom.setAttribute('aria-pressed', String(V.zoomed));
    if (quiet || was === V.zoomed) { layout(); return; }
    // 拡大の前に見ていた位置（舞台の真ん中）を、拡大の後も真ん中に保つ
    var cr = V.canvas.getBoundingClientRect();
    var fr = V.frame.getBoundingClientRect();
    var fx = fr.width ? clamp((cr.left + cr.width / 2 - fr.left) / fr.width, 0, 1) : 0.5;
    var fy = fr.height ? clamp((cr.top + cr.height / 2 - fr.top) / fr.height, 0, 1) : 0.5;
    layout();
    if (V.zoomed) {
      V.canvas.scrollLeft = V.frame.offsetLeft + V.frame.offsetWidth * fx - V.canvas.clientWidth / 2;
      V.canvas.scrollTop = V.frame.offsetTop + V.frame.offsetHeight * fy - V.canvas.clientHeight / 2;
    }
    placeEditor();
  }

  // 案が替わったと分かる見せ方。[data-cut] の間に .rh-v-cut が題を大きく出す
  function cut(dir, rec) {
    V.cutLabel.textContent = (dir === 'next' ? '次の' : '前の') + noun();
    V.cutName.textContent = rec.title;
    V.root.setAttribute('data-cut', dir);
    V.cut.classList.remove('rh-play');
    void V.cut.offsetWidth;
    V.cut.classList.add('rh-play');
    V.announce.textContent = V.cutLabel.textContent + ' ' + rec.title;
    clearTimeout(V.cutTimer);
    V.cutTimer = setTimeout(function () {
      V.root.removeAttribute('data-cut');
      V.cut.classList.remove('rh-play');
    }, 1200);
  }

  function step(d) {
    var rec = V.rec;
    var i = V.index + d;
    if (i >= 0 && i < rec.views.length) { go(rec, i); return; }
    var s = seqFor(rec);
    var nr = s[s.indexOf(rec) + d];
    if (!nr) { toast(d > 0 ? '最後の写真です' : '最初の写真です'); return; }
    go(nr, d > 0 ? 0 : Math.max(0, nr.views.length - 1));
  }
  // 見る画面で行き来するのは、写真か動く見本のある案だけ（決めること・報告は一覧で答える）
  function viewable(r) { return r.views && r.views.length > 0; }
  function stepItem(d) {
    var s = seqFor(V.rec).filter(viewable);
    var nr = s[s.indexOf(V.rec) + d];
    if (!nr) { toast(d > 0 ? '最後の' + noun() + 'です' : '最初の' + noun() + 'です'); return; }
    go(nr, 0);
  }
  // 見る画面の自動送りは、写真のある案の中の、同じ型の中だけ（1 の連打で型をまたいで答えが付かないように）
  function nextUnchosen(from) {
    var s = actives().filter(function (r) { return viewable(r) && (!from || r.kind === from.kind); });
    var k = s.indexOf(from);
    var n = k === -1 ? s.length : s.length - 1;
    for (var j = 1; j <= n; j++) {
      var r = s[(k + j + s.length) % s.length];
      if (unchosen().indexOf(r) >= 0) return r;
    }
    return null;
  }
  function advance(from) {
    clearConfirm();
    // 過去の案を見直しているときは、最新の案へ飛ばない
    if (from && from.past) return;
    var r = nextUnchosen(from);
    if (r) go(r, 0);
    else if (from && !entry(from.id).choice) toast(from.kind === 'look' ? 'この案はまだ選んでいません。1〜4 で選んでください' : 'このカードにはまだ答えていません。ボタンの数字キーで答えてください');
    else if (unchosen().length === 0) showDone();
  }
  // OK を押したら、少し確認の動きを見せてから次の未選択へ進む
  function confirmThenAdvance(rec, key) {
    clearConfirm();
    V.root.setAttribute('data-confirm', key || 'ok');
    confirmTimer = setTimeout(function () {
      confirmTimer = 0;
      if (overlay === 'view' && V.rec === rec) advance(rec);
      else clearConfirm();
    }, CONFIRM_DELAY);
  }
  function clearConfirm() {
    clearTimeout(confirmTimer);
    confirmTimer = 0;
    if (V.root) V.root.removeAttribute('data-confirm');
  }
  function showDone() {
    V.doneText.textContent = doneText();
    V.done.hidden = false;
    V.root.setAttribute('data-done', '');
    V.doneBack.focus({ preventScroll: true });
  }
  function hideDone() {
    if (!V.done) return;
    V.done.hidden = true;
    V.root.removeAttribute('data-done');
  }

  // ---- ピン ----
  function buildEditor() {
    E.n = el('span', { className: 'rh-pin-editor-n' });
    E.text = el('textarea', { className: 'rh-pin-editor-text', rows: '3', placeholder: 'この場所へのコメント', 'aria-label': 'ピンのコメント' });
    E.ok = el('button', { type: 'submit', className: 'rh-btn rh-pin-editor-ok', text: '確定' });
    E.del = el('button', { type: 'button', className: 'rh-btn rh-pin-editor-del', text: '削除' });
    E.cancel = el('button', { type: 'button', className: 'rh-btn rh-pin-editor-cancel', text: 'キャンセル' });
    E.root = el('form', { className: 'rh-pin-editor', hidden: '', 'aria-label': 'ピンのコメントの入力欄' }, [
      el('p', { className: 'rh-pin-editor-head' }, [E.n, el('span', { className: 'rh-pin-editor-keys', text: 'Enter で確定・Esc でキャンセル' })]),
      E.text,
      el('div', { className: 'rh-pin-editor-actions' }, [E.del, E.cancel, E.ok])
    ]);
    E.root.addEventListener('submit', function (e) { e.preventDefault(); commitPin(); });
    E.del.addEventListener('click', deletePin);
    E.cancel.addEventListener('click', cancelPin);
    E.text.addEventListener('keydown', function (e) {
      if (composing(e)) return;
      if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); e.stopPropagation(); commitPin(); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); cancelPin(); }
    });
    // Esc は「キャンセル」と同じで、書いた文を捨てて閉じる（2026-12-11 の依頼者の決定）
    E.root.addEventListener('keydown', function (e) {
      if (composing(e)) return;
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); cancelPin(); }
    });
    E.root.addEventListener('pointerdown', function (e) { e.stopPropagation(); });
  }

  function pinButton(p, draft) {
    var b = el('button', { type: 'button', className: 'rh-pin', 'data-n': String(p.n), 'aria-label': 'ピン ' + p.n + (p.text ? '：' + p.text : '') }, [
      el('span', { className: 'rh-pin-n', text: String(p.n) })
    ]);
    if (draft) b.setAttribute('data-draft', '');
    if (P && P.pin === p) b.setAttribute('data-editing', '');
    b.style.left = p.x * 100 + '%';
    b.style.top = p.y * 100 + '%';
    b.addEventListener('pointerdown', function (e) { e.stopPropagation(); });
    b.addEventListener('click', function (e) {
      e.stopPropagation();
      editPin(p);
    });
    return b;
  }
  function renderPins() {
    V.pins.textContent = '';
    var v = currentView();
    if (!v || v.kind !== 'image') return;
    entry(V.rec.id).pins.forEach(function (p) {
      if (sameSrc(p.src, v.src)) V.pins.appendChild(pinButton(p, false));
    });
    if (P && P.isNew && sameSrc(P.pin.src, v.src)) V.pins.appendChild(pinButton(P.pin, true));
  }
  function renderPinList() {
    var pins = entry(V.rec.id).pins;
    V.pinList.textContent = '';
    V.pinEmpty.hidden = pins.length > 0;
    pins.forEach(function (p) {
      var b = el('button', { type: 'button', className: 'rh-v-pinitem' }, [
        el('span', { className: 'rh-pin-n', text: String(p.n) }),
        el('span', { className: 'rh-v-pinitem-body' }, [
          el('span', { className: 'rh-v-pinitem-cap', text: p.cap }),
          el('span', { className: 'rh-v-pinitem-text', text: p.text || 'コメントなし' })
        ])
      ]);
      b.addEventListener('click', function () { focusPin(p); });
      V.pinList.appendChild(el('li', {}, [b]));
    });
  }
  // ピンの一覧から押したら、その写真のそのピンへ移る
  function focusPin(p) {
    var i = -1;
    V.rec.views.forEach(function (v, k) { if (i < 0 && v.kind === 'image' && sameSrc(v.src, p.src)) i = k; });
    if (i < 0) return;
    if (i !== V.index) go(V.rec, i);
    var b = V.pins.querySelector('.rh-pin[data-n="' + p.n + '"]');
    if (!b) return;
    if (V.zoomed) {
      V.canvas.scrollLeft = V.frame.offsetLeft + V.frame.offsetWidth * p.x - V.canvas.clientWidth / 2;
      V.canvas.scrollTop = V.frame.offsetTop + V.frame.offsetHeight * p.y - V.canvas.clientHeight / 2;
    }
    b.setAttribute('data-active', '');
    b.focus({ preventScroll: true });
    setTimeout(function () { b.removeAttribute('data-active'); }, 1400);
  }

  function placePin(x, y) {
    var v = currentView();
    var pins = entry(V.rec.id).pins;
    P = { pin: { n: pins.length + 1, src: v.src, cap: v.cap, x: x, y: y, text: '' }, isNew: true };
    renderPins();
    openEditor();
  }
  function editPin(p) {
    if (P && P.pin === p) return;
    if (P) settlePin();
    P = { pin: p, isNew: false };
    renderPins();
    openEditor();
  }
  function openEditor() {
    E.n.textContent = 'ピン ' + P.pin.n;
    E.text.value = P.pin.text;
    E.del.hidden = P.isNew;
    E.root.hidden = false;
    V.root.setAttribute('data-editing-pin', '');
    placeEditor();
    E.text.focus({ preventScroll: true });
  }
  // 欄はピンの横に出し、舞台からはみ出さないよう寄せる
  function placeEditor() {
    if (!P || E.root.hidden) return;
    var b = V.pins.querySelector('.rh-pin[data-editing]');
    if (!b) return;
    var sr = V.stage.getBoundingClientRect();
    var br = b.getBoundingClientRect();
    var w = E.root.offsetWidth;
    var h = E.root.offsetHeight;
    var gap = 14;
    var left = br.right - sr.left + gap;
    if (left + w > sr.width - 8) left = br.left - sr.left - gap - w;
    left = clamp(left, 8, Math.max(8, sr.width - w - 8));
    var top = clamp(br.top - sr.top + br.height / 2 - h / 2, 8, Math.max(8, sr.height - h - 8));
    E.root.style.left = left + 'px';
    E.root.style.top = top + 'px';
  }
  function closeEditor() {
    P = null;
    E.root.hidden = true;
    V.root.removeAttribute('data-editing-pin');
    renderPins();
  }
  function commitPin() {
    if (!P) return;
    var text = E.text.value.trim();
    var rec = V.rec;
    var e = ensure(rec.id);
    if (P.isNew) {
      if (!text) { cancelPin(); return; }
      P.pin.text = text;
      e.pins.push(P.pin);
    } else {
      P.pin.text = text;
    }
    closeEditor();
    changed(rec.id);
    afterPins(rec);
    V.root.focus({ preventScroll: true });
  }
  // 書きかけのまま別のピン・写真・案に移るときと、見る画面を閉じるときは、文があれば確定し、空なら cancelPin と同じにする。
  // 入力欄の外で写真やその周りを押したときも同じ。Esc と「キャンセル」のボタンは、文を捨てる（cancelPin。D-21）
  function settlePin() {
    if (!P) return;
    if (E.text.value.trim()) commitPin(); else cancelPin();
  }
  function cancelPin() {
    if (!P) return;
    closeEditor();
    V.root.focus({ preventScroll: true });
  }
  function deletePin() {
    if (!P || P.isNew) { cancelPin(); return; }
    var rec = V.rec;
    var e = ensure(rec.id);
    e.pins = e.pins.filter(function (p) { return p !== P.pin; });
    e.pins.forEach(function (p, i) { p.n = i + 1; }); // 番号を詰める
    closeEditor();
    changed(rec.id);
    afterPins(rec);
    V.root.focus({ preventScroll: true });
  }
  function afterPins(rec) {
    renderPins();
    renderPinList();
    renderStrip();
    repaint(rec);
  }

  // 押す（ピン）・ドラッグ（拡大中は動かす）・スワイプ（写真を替える）を分ける
  function bindGestures() {
    var g = null;
    V.canvas.addEventListener('pointerdown', function (e) {
      if (e.button !== 0 || e.target.closest('.rh-pin')) return;
      g = { id: e.pointerId, x: e.clientX, y: e.clientY, sl: V.canvas.scrollLeft, st: V.canvas.scrollTop, moved: false, type: e.pointerType };
      if (V.zoomed) {
        try { V.canvas.setPointerCapture(e.pointerId); } catch (err) { /* 古いブラウザ */ }
      }
    });
    V.canvas.addEventListener('pointermove', function (e) {
      if (!g || e.pointerId !== g.id) return;
      var dx = e.clientX - g.x;
      var dy = e.clientY - g.y;
      if (!g.moved && Math.abs(dx) + Math.abs(dy) > 8) g.moved = true;
      if (V.zoomed && g.moved) {
        V.root.setAttribute('data-panning', '');
        V.canvas.scrollLeft = g.sl - dx;
        V.canvas.scrollTop = g.st - dy;
        placeEditor();
      }
    });
    var end = function (e) {
      if (!g || e.pointerId !== g.id) return;
      var s = g;
      g = null;
      V.root.removeAttribute('data-panning');
      if (e.type === 'pointercancel') return;
      var dx = e.clientX - s.x;
      var dy = e.clientY - s.y;
      if (!s.moved) {
        // 書いている途中のピンがあれば、外を押したら閉じるだけ（文があれば確定）
        if (P) { if (E.text.value.trim()) commitPin(); else cancelPin(); return; }
        var r = V.img.getBoundingClientRect();
        if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) return;
        placePin(clamp((e.clientX - r.left) / r.width, 0, 1), clamp((e.clientY - r.top) / r.height, 0, 1));
      } else if (!V.zoomed && s.type !== 'mouse' && Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(dy) * 1.2) {
        step(dx < 0 ? 1 : -1);
      }
    };
    V.canvas.addEventListener('pointerup', end);
    V.canvas.addEventListener('pointercancel', end);
    // 動く見本の上や写真の外でも、スワイプで替えられるようにする（触る端末だけ）
    var sw = null;
    V.stage.addEventListener('touchstart', function (e) {
      if (e.target.closest('.rh-v-canvas, .rh-pin-editor, .rh-v-done') || e.touches.length !== 1) { sw = null; return; }
      sw = { x: e.touches[0].clientX, y: e.touches[0].clientY };
    }, { passive: true });
    V.stage.addEventListener('touchend', function (e) {
      if (!sw) return;
      var t = e.changedTouches[0];
      var dx = t.clientX - sw.x;
      var dy = t.clientY - sw.y;
      sw = null;
      if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.2) step(dx < 0 ? 1 : -1);
    });
  }

  // ---- 並べて比べる ----
  var cmp = (load('compare', []) || []).filter(function (id) { return typeof id === 'string'; }).slice(0, MAX_COMPARE);
  var C = {};
  function toggleCompare(rec) {
    if (rec.kind !== 'look') { toast('比べられるのは見た目を選ぶカードだけです'); return; }
    var i = cmp.indexOf(rec.id);
    if (i >= 0) cmp.splice(i, 1);
    else if (cmp.length >= MAX_COMPARE) { toast('比べられるのは ' + MAX_COMPARE + ' 案までです'); return; }
    else cmp.push(rec.id);
    cmp.sort(function (a, b) { return orderOf(byId[a]) - orderOf(byId[b]); });
    store('compare', cmp);
    repaint(rec);
    renderCompareBar();
    if (overlay === 'view') {
      toast(i >= 0 ? '比べる案から外しました' : '比べる案に入れました。合計 ' + cmp.length + ' 案です');
    }
  }
  function renderCompareBar() {
    if (!bar) return;
    var open = bar.querySelector('.rh-compare-open');
    var clear = bar.querySelector('.rh-compare-clear');
    open.hidden = cmp.length < 2;
    open.textContent = '並べて比べる ' + cmp.length + ' 案';
    clear.hidden = cmp.length < 1;
    html.toggleAttribute('data-rh-comparing', cmp.length >= 2);
  }
  function openCompare(opener) {
    if (cmp.length < 2) return;
    returnTo = opener || null;
    lastViewed = null;
    navigate('#compare=' + cmp.map(encodeURIComponent).join(','), true);
  }

  function buildCompare() {
    C.kind = el('span', { className: 'rh-c-kind' });
    C.pos = el('span', { className: 'rh-c-pos' });
    C.prev = el('button', { type: 'button', className: 'rh-btn rh-c-prev', 'aria-label': '前の種類の写真', title: '前の種類の写真　←' }, [icon('prev')]);
    C.next = el('button', { type: 'button', className: 'rh-btn rh-c-next', 'aria-label': '次の種類の写真', title: '次の種類の写真　→' }, [icon('next')]);
    C.close = el('button', { type: 'button', className: 'rh-v-close rh-c-close', 'aria-label': '閉じる', title: '閉じる　Esc', 'aria-keyshortcuts': 'Escape' }, [icon('close'), el('span', { className: 'rh-v-close-label', text: '閉じる' })]);
    C.cols = el('div', { className: 'rh-c-cols' });
    C.root = el('div', { className: 'rh-compare', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'rh-c-title', hidden: '', tabindex: '-1' }, [
      el('div', { className: 'rh-c-top' }, [
        el('h2', { className: 'rh-c-title', id: 'rh-c-title', text: '並べて比べる' }),
        el('div', { className: 'rh-c-switch' }, [C.prev, el('p', { className: 'rh-c-where' }, [C.kind, C.pos]), C.next]),
        C.close
      ]),
      C.cols
    ]);
    document.body.appendChild(C.root);
    C.index = 0;
    C.prev.addEventListener('click', function () { compareStep(-1); });
    C.next.addEventListener('click', function () { compareStep(1); });
    C.close.addEventListener('click', closeOverlay);
    if (window.ResizeObserver) {
      C.ro = new ResizeObserver(function (list) { list.forEach(function (en) { fitCompare(en.target); }); });
    }
  }
  function showCompare(ids) {
    var opening = overlay !== 'compare';
    overlay = 'compare';
    C.recs = ids.map(function (id) { return byId[id]; });
    C.kindList = compareKinds(C.recs);
    C.kinds = Math.max(1, C.kindList.length);
    C.index = clamp(C.index || 0, 0, C.kinds - 1);
    C.cur = clamp(C.cur || 0, 0, C.recs.length - 1);
    C.root.hidden = false;
    renderCompare();
    if (opening) C.root.focus({ preventScroll: true });
  }
  // 写真の種類は見出し（figcaption）でそろえる。2 つ以上の案にある見出しを、出てくる順に並べる。
  // 見出しが案ごとにばらばらなら、並び順でそろえる
  function compareKinds(list) {
    var count = dict();
    var order = [];
    list.forEach(function (r) {
      var mine = dict();
      r.shots.forEach(function (sh) {
        if (mine[sh.cap]) return;
        mine[sh.cap] = true;
        if (!count[sh.cap]) { count[sh.cap] = 0; order.push(sh.cap); }
        count[sh.cap] += 1;
      });
    });
    var shared = order.filter(function (c) { return count[c] >= 2; });
    if (list.length < 2 || !shared.length) {
      var n = Math.max.apply(null, list.map(function (r) { return r.shots.length; }).concat([1]));
      var byIndex = [];
      for (var i = 0; i < n; i++) byIndex.push(null);
      return byIndex;
    }
    return order;
  }
  function compareShot(rec, k) {
    var kind = C.kindList[k];
    if (kind == null) return rec.shots[k] || null;
    for (var i = 0; i < rec.shots.length; i++) if (rec.shots[i].cap === kind) return rec.shots[i];
    return null;
  }
  function hideCompare() {
    C.root.hidden = true;
    if (C.ro) C.ro.disconnect();
    overlay = null;
  }
  function compareStep(d) {
    var i = C.index + d;
    if (i < 0 || i >= C.kinds) { toast(d > 0 ? '最後の種類の写真です' : '最初の種類の写真です'); return; }
    C.index = i;
    renderCompare();
  }
  function renderCompare() {
    if (C.ro) C.ro.disconnect();
    C.cols.textContent = '';
    C.cols.style.setProperty('--rh-c-n', String(C.recs.length));
    C.cols.setAttribute('data-count', String(C.recs.length));
    var label = '';
    C.recs.forEach(function (rec) {
      var s = compareShot(rec, C.index);
      if (s && !label) label = s.cap;
      var col = el('section', { className: 'rh-c-col', 'data-id': rec.id, 'aria-label': rec.title });
      var head = el('div', { className: 'rh-c-head' }, [
        rec.sectionTitle ? el('p', { className: 'rh-c-context', text: rec.sectionTitle }) : null,
        rec.screen ? el('span', { className: 'rh-c-screen', text: rec.screen }) : null,
        el('h3', { className: 'rh-c-name' }, [rec.no ? el('span', { className: 'rh-no', text: rec.no }) : null, rec.title])
      ]);
      var box;
      if (s) {
        var img = el('img', { src: s.url, alt: s.img.alt || s.cap, draggable: 'false' });
        var dots = el('span', { className: 'rh-dots', 'aria-hidden': 'true' });
        entry(rec.id).pins.forEach(function (p) {
          if (!sameSrc(p.src, s.src)) return;
          var d = el('span', { className: 'rh-dot', text: String(p.n) });
          d.style.left = p.x * 100 + '%';
          d.style.top = p.y * 100 + '%';
          dots.appendChild(d);
        });
        var frame = el('span', { className: 'rh-c-frame' }, [img, dots]);
        if (s.phone) frame.setAttribute('data-phone', '');
        box = el('button', { type: 'button', className: 'rh-c-shot', 'aria-label': nameJoin(rec.title) + 'の「' + s.cap + '」を見る画面で開く' }, [frame]);
        var idx = rec.shots.indexOf(s);
        box.addEventListener('click', function () { openViewer(rec, idx, null); });
        img.addEventListener('load', function () { fitCompare(box); });
        if (C.ro) C.ro.observe(box);
      } else {
        box = el('div', { className: 'rh-c-shot rh-c-missing' }, [el('p', { text: 'この種類の写真はありません' })]);
      }
      var choices = choiceGroup(nameJoin(rec.title) + 'の判断', function (key) { choose(rec, key, 'compare'); });
      var remove = el('button', { type: 'button', className: 'rh-btn rh-c-remove', text: '比べる案から外す' });
      remove.addEventListener('click', function () {
        toggleCompare(rec);
        if (cmp.length < 2) closeOverlay();
        else navigate('#compare=' + cmp.map(encodeURIComponent).join(','), false);
      });
      col.appendChild(head);
      col.appendChild(box);
      col.appendChild(el('p', { className: 'rh-c-cap', text: s ? s.cap : '' }));
      col.appendChild(el('div', { className: 'rh-c-actions' }, [choices, remove]));
      C.cols.appendChild(col);
      col._choices = choices;
      col._rec = rec;
    });
    paintCompareCur();
    C.kind.textContent = label || '写真';
    C.pos.textContent = (C.index + 1) + ' / ' + C.kinds;
    C.prev.disabled = C.index === 0;
    C.next.disabled = C.index >= C.kinds - 1;
    paintCompare();
    Array.prototype.forEach.call(C.cols.querySelectorAll('.rh-c-shot'), fitCompare);
  }
  function paintCompare() {
    Array.prototype.forEach.call(C.cols.children, function (col) {
      var e = entry(col.dataset.id);
      paintChoices(col._choices, e.choice);
      if (e.choice) col.setAttribute('data-choice', e.choice); else col.removeAttribute('data-choice');
    });
  }
  function fitCompare(box) {
    var frame = box.querySelector('.rh-c-frame');
    var img = frame && frame.querySelector('img');
    if (!img || !img.naturalWidth) return;
    var bw = box.clientWidth;
    var bh = box.clientHeight;
    if (!bw || !bh) return;
    var s = Math.min(bw / img.naturalWidth, bh / img.naturalHeight, maxScale(img));
    frame.style.width = Math.round(img.naturalWidth * s) + 'px';
    frame.style.height = Math.round(img.naturalHeight * s) + 'px';
  }

  // ---- キー操作 ----
  // キー操作の一覧。? か右上のボタンで開く
  // 画面の文言に括弧の補足を使わない（依頼者の決まり）
  function keySheetGroups() {
    var compareGroup = ['比べる画面', [['H L', 'すべての列を、同じ種類の写真に切り替える。← → でも操作できる'], ['J K', '操作する列を、右・左の列に移す'], ['1 2 3 4', '操作する列の案に、OK・直す・保留・却下を付ける'], ['Esc', '閉じる']]];
    if (lookOnly) return [
      ['一覧', [['J K', '次・前の未選択の案へ移る'], ['Enter V', 'フォーカスしている案を見る画面で開く'], ['1 2 3 4', 'フォーカスしている案に、OK・直す・保留・却下を付ける'], ['I', 'フォーカスしている案のコメントを書く。Esc で入力を終える'], ['Q', '聞きたい。分からないことを担当のエージェントに質問する'], ['C', '比べる案に入れる・外す'], ['D D', '答えた案を片付ける。3 秒以内に 2 回押すと確定する'], ['Z', 'フォーカスしている案と同じ話題を棚上げする'], ['?', 'この一覧を開く・閉じる']]],
      ['見る画面', [['H L', '写真を切り替える。← → でも操作できる。案の最後の写真から、次の案へ続く'], ['J K', '次・前の案へ移る。↓ ↑ でも操作できる'], ['I', 'コメントを書く。Esc で入力を終える'], ['Q', '聞きたい'], ['1・4', 'OK・却下を選び、次の未選択の案へ移る'], ['2・3', '直す・保留を選び、コメントの欄へ移る'], ['Enter', 'コメントを保存して次へ移る。Shift+Enter で改行'], ['写真を押す', 'その場所にピンを立てる'], ['Z', '拡大'], ['C', '比べる案に入れる・外す'], ['Esc', '閉じる']]],
      compareGroup
    ];
    // 型が混ざるページ。見た目を選ぶカードがあれば、比べる操作も載せる
    var hasLook = recs.some(function (r) { return r.kind === 'look'; });
    return [
      ['一覧', [['J K', '次・前の未回答のカードへ移る'], ['Shift+J', '回答済みも含めて、次のカードへ移る'], ['Shift+K', '回答済みも含めて、前のカードへ移る'], ['1 2 3 4', '見た目を選ぶ: OK・直す・保留・却下'], ['1 2 3…', '決めること: ボタンに表示された数字で、選択肢か「ほか」を選ぶ'], ['1 1', '進めてよいか: 3 秒以内に 2 回押すと「進めて」で確定する'], ['2', '進めてよいか: 「待って」を選び、何を待つかを書く'], ['Enter', '写真かサンプルのあるカードを、見る画面で開く。回答済みのカードは、開くと答えを変更できる'], ['O', '回答済みのカードを開く・たたむ'], ['I', 'コメントを書く。Esc で入力を終える']]
        .concat(hasLook ? [['C', '比べる案に入れる・外す']] : [], [['D D', '回答済みのカードを片付ける。3 秒以内に 2 回押すと確定する'], ['Z', 'フォーカスしているカードと同じ話題を棚上げする'], ['?', 'この一覧を開く・閉じる']])],
      ['見る画面', [['H L', '写真を切り替える。← → でも操作できる'], ['J K', '次・前のカードへ移る。↓ ↑ でも操作できる'], ['1 2 3…', 'ボタンの数字キーで、表示しているカードに答える'], ['I', 'コメントを書く'], ['写真を押す', 'その場所にピンを立てる'], ['Z', '拡大'], ['Esc', '閉じる']]],
      ['聞きたい', [['Q', '内容が分からないときに Q を押して、質問を書く。担当のエージェントの答えがカードに表示されたら、選び直せる']]]
    ].concat(hasLook ? [compareGroup] : []);
  }
  var keySheet = null;
  var keySheetReturn = null;
  function toggleKeySheet(force) {
    if (!keySheet) {
      var cols = keySheetGroups().map(function (g) {
        var dl = el('dl', { className: 'rh-keysheet-list' });
        g[1].forEach(function (k) { dl.appendChild(el('div', {}, [el('dt', { text: k[0] }), el('dd', { text: k[1] })])); });
        return el('section', { className: 'rh-keysheet-col' }, [el('h2', { text: g[0] }), dl]);
      });
      var close = el('button', { type: 'button', className: 'rh-btn rh-keysheet-close', 'aria-label': '閉じる', title: '閉じる　Esc', 'aria-keyshortcuts': 'Escape' }, [icon('close')]);
      keySheet = el('div', { className: 'rh-keysheet', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'キー操作の一覧', hidden: '', tabindex: '-1' }, [
        el('div', { className: 'rh-keysheet-box' }, [el('div', { className: 'rh-keysheet-head' }, [el('h1', { text: 'キー操作' }), close]), el('div', { className: 'rh-keysheet-cols' }, cols)])
      ]);
      close.addEventListener('click', function () { toggleKeySheet(false); });
      keySheet.addEventListener('click', function (e) { if (e.target === keySheet) toggleKeySheet(false); });
      document.body.appendChild(keySheet);
    }
    var on = force == null ? keySheet.hidden : force;
    if (on === !keySheet.hidden) return;
    if (on) keySheetReturn = document.activeElement;
    keySheet.hidden = !on;
    keySheet.inert = false;
    if (on) keySheet.focus({ preventScroll: true });
    else if (keySheetReturn && keySheetReturn.isConnected) { keySheetReturn.focus({ preventScroll: true }); keySheetReturn = null; }
  }

  // ポータル（scripts/portal.py）の右に開かれているときは、⌘0〜⌘9 と Option+↑・↓ をポータルに渡す。
  // このページを押したあとは、キーがこのページに入り、ポータルには届かないため
  if (window.parent !== window) {
    document.addEventListener('keydown', function (e) {
      // ⌘\ はポータルの左の列の開閉
      var num = (e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && /^[0-9\\]$/.test(e.key);
      var arrow = e.altKey && !e.metaKey && !e.ctrlKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown');
      if (!num && !arrow) return;
      e.preventDefault();
      e.stopPropagation();
      window.parent.postMessage({ type: 'review-inbox-portal-key', key: e.key }, '*');
    }, true);
  }

  document.addEventListener('keydown', function (e) {
    if (shelfDialog && shelfDialog.open) return; // 棚上げの窓は、ブラウザの dialog がキーを受ける
    if (keySheet && !keySheet.hidden) {
      if (e.key === 'Escape' || e.key === '?') { e.preventDefault(); toggleKeySheet(false); }
      else if (e.key === 'Tab') trapTab(e, keySheet);
      return;
    }
    if (e.key === '?' && !inField(e.target) && !composing(e)) { e.preventDefault(); toggleKeySheet(true); return; }
    if (overlay === 'view') viewerKey(e);
    else if (overlay === 'compare') compareKey(e);
    else listKey(e);
  });

  function listKey(e) {
    // ひと言の欄から Esc で抜けると、その案に戻ってキー操作を続けられる
    if (inField(e.target) && e.key === 'Escape' && !composing(e) && e.target.classList.contains('rh-note')) {
      var item = e.target.closest('[data-review-id]');
      if (item) { e.preventDefault(); item.focus({ preventScroll: true }); }
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey || composing(e) || inField(e.target)) return;
    var k = e.key;
    // Shift+J・Shift+K は答え済みも含めて全部のカードを回る（答えを変えに戻るため）
    if (k === 'j' || k === 'J') { e.preventDefault(); goUnchosen(1, e.shiftKey); return; }
    if (k === 'k' || k === 'K') { e.preventDefault(); goUnchosen(-1, e.shiftKey); return; }
    if (k === 'v' || k === 'V') {
      var r = curItem() || unchosen()[0] || actives()[0];
      if (r) { e.preventDefault(); openOrFocus(r); }
      return;
    }
    // D を 2 回で片付ける。押しっぱなしで 2 回目まで進まないよう、キーの自動の繰り返しは数えない
    if ((k === 'd' || k === 'D') && tidyBtn && !tidyBtn.hidden) { e.preventDefault(); if (!e.repeat) tidyClick(); return; }
    var cur = curItem();
    if ((k === 'z' || k === 'Z') && cur && !cur.past && !cur.shelved && cur.topic && shelfReady && mode === 'api' && waiting(inTopic(cur.topic)).length) {
      e.preventDefault(); openShelfDialog(cur.topic); return;
    }
    if ((k === 'c' || k === 'C') && cur) { e.preventDefault(); toggleCompare(cur); return; }
    // Enter でいまの案を見る画面で開く（ボタンやリンクの上の Enter はそちらに任せる）
    if (k === 'Enter' && cur && !(e.target.closest && e.target.closest('button, a, summary'))) {
      e.preventDefault(); openOrFocus(cur); return;
    }
    if ((k === 'i' || k === 'I') && cur && cur.note) {
      e.preventDefault();
      if (cur.kind !== 'look') { openNote(cur); return; }
      if (isFolded(cur)) cur.el.setAttribute('data-open', '');
      cur.note.focus();
      return;
    }
    if ((k === 'q' || k === 'Q') && cur && cur.askBox) { e.preventDefault(); openAsk(cur); return; }
    if ((k === 'o' || k === 'O') && cur && cur.el.classList.contains('rh-answered')) { e.preventDefault(); toggleOpen(cur.el); return; }
    var c = cur && choicesFor(cur).filter(function (x) { return x.hot === k; })[0];
    if (!c || !cur) return;
    // たたまれたカードの答えは、開いてからでないと替えられない（見えないまま答えが替わらないように）
    if (isFolded(cur)) { e.preventDefault(); toast('回答済みです。Enter か O で開くと、答えを変更できます'); return; }
    e.preventDefault();
    choose(cur, c.key, 'card');
  }

  function openViewerAsk() {
    var rec = V.rec;
    if (!rec || !rec.askBox) return;
    V.askBox.hidden = false;
    if (entry(rec.id).choice === 'ask' && !V.askInput.value) V.askInput.value = entry(rec.id).note;
    V.askInput.focus();
  }
  function sendViewerAsk() {
    // 何も書かずに送ってもよい（「よく分からない」とだけ伝えたいとき）
    var rec = V.rec;
    V.askBox.hidden = true;
    setNote(rec, V.askInput.value.trim(), null);
    if (entry(rec.id).choice !== 'ask') choose(rec, 'ask', 'ask');
    V.root.focus({ preventScroll: true });
    renderSide();
  }
  function viewerKey(e) {
    if (e.key === 'Tab') { trapTab(e, V.root); return; }
    if (composing(e)) return;
    var t = e.target;
    if (E.root.contains(t)) return; // ピンの欄は自分でキーを受ける
    if (inField(t)) {
      if (t === V.askInput) {
        if (e.key === 'Enter') { e.preventDefault(); sendViewerAsk(); }
        else if (e.key === 'Escape') { e.preventDefault(); V.askBox.hidden = true; V.root.focus({ preventScroll: true }); }
        return;
      }
      if (t === V.note) {
        if (e.key === 'Enter' && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey) {
          e.preventDefault();
          setNote(V.rec, V.note.value, V.note);
          V.root.focus({ preventScroll: true });
          advance(V.rec);
        } else if (e.key === 'Escape') {
          e.preventDefault();
          V.root.focus({ preventScroll: true });
        }
      }
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    var k = e.key;
    var handled = true;
    if (k === 'Escape') {
      // フォーカスがピンの欄から見る画面のボタンや見る画面そのものに移っていても、Esc は「キャンセル」と同じにする（D-21）。
      // コメントの欄と「聞きたい」の欄では、上の処理で欄から抜けるだけにする
      if (P) cancelPin();
      else if (V.zoomed) setZoom(false);
      else closeOverlay();
    } else if (k === 'ArrowRight' || k === 'l' || k === 'L') step(1);
    else if (k === 'ArrowLeft' || k === 'h' || k === 'H') step(-1);
    else if (k === 'ArrowDown' || k === ']' || k === 'j' || k === 'J') stepItem(1);
    else if (k === 'ArrowUp' || k === '[' || k === 'k' || k === 'K') stepItem(-1);
    else if (k === 'i' || k === 'I') V.note.focus({ preventScroll: true });
    else if (k === 'z' || k === 'Z') setZoom(!V.zoomed);
    else if (k === 'c' || k === 'C') toggleCompare(V.rec);
    else if ((k === 'q' || k === 'Q') && V.rec.askBox) openViewerAsk();
    else if (k === 'Enter' && !(t.closest && t.closest('button, a, iframe'))) advance(V.rec);
    else {
      var c = choicesFor(V.rec).filter(function (x) { return x.hot === k; })[0];
      if (c) choose(V.rec, c.key, 'viewer');
      else handled = false;
    }
    if (handled) e.preventDefault();
  }

  // 比べる画面の「いまの列」。J・K で移し、1〜4 でその列の案に判断を付ける
  function paintCompareCur() {
    Array.prototype.forEach.call(C.cols.children, function (col, i) {
      col.toggleAttribute('data-current', i === C.cur);
    });
  }
  function compareKey(e) {
    if (e.key === 'Tab') { trapTab(e, C.root); return; }
    if (e.ctrlKey || e.metaKey || e.altKey || composing(e) || inField(e.target)) return;
    if (e.key === 'j' || e.key === 'J' || e.key === 'k' || e.key === 'K') {
      e.preventDefault();
      var d = e.key === 'j' || e.key === 'J' ? 1 : -1;
      C.cur = (C.cur + d + C.recs.length) % C.recs.length;
      paintCompareCur();
      return;
    }
    var pick = C.recs[C.cur] && choicesFor(C.recs[C.cur]).filter(function (x) { return x.hot === e.key; })[0];
    if (pick && C.recs[C.cur]) { e.preventDefault(); choose(C.recs[C.cur], pick.key, 'compare'); return; }
    if (e.key === 'Escape') { e.preventDefault(); closeOverlay(); }
    else if (e.key === 'ArrowRight' || e.key === 'l' || e.key === 'L') { e.preventDefault(); compareStep(1); }
    else if (e.key === 'ArrowLeft' || e.key === 'h' || e.key === 'H') { e.preventDefault(); compareStep(-1); }
  }

  // 開いている画面の外へフォーカスが出たら戻す
  document.addEventListener('focusin', function (e) {
    // キー操作の一覧を開いている間は、その中にフォーカスを閉じ込める
    if (keySheet && !keySheet.hidden) {
      if (!keySheet.contains(e.target)) keySheet.focus({ preventScroll: true });
      return;
    }
    var root = overlay === 'view' ? V.root : overlay === 'compare' ? C.root : null;
    if (root && !root.contains(e.target) && e.target !== toastEl) root.focus({ preventScroll: true });
  });

  // ---- はじめに ----
  // 節に 1・2・3、節の中の案に 1-1・1-2 と番号を振る（過去の案は振らない）。
  // 「1-2 を直して」のように番号で話せるよう、カード・バー・見る画面・JSON に同じ番号を出す
  function numberAll() {
    // 上のバーと同じく「同じ節が続いている間」を 1 つの組として数える（節の外の案や入れ子でも番号とバーがずれない）
    var secs = [];
    var counts = [];
    var last;
    numbered().forEach(function (r) {
      if (!secs.length || r.section !== last) { secs.push(r.section); counts.push(0); last = r.section; }
      var k = secs.length - 1;
      counts[k] += 1;
      r.secNo = k + 1;
      r.no = (k + 1) + '-' + counts[k];
      var h = r.el.querySelector('h1, h2, h3, h4');
      if (h && !h.querySelector('.rh-no')) h.insertBefore(el('span', { className: 'rh-no', text: r.no }), h.firstChild);
    });
    secs.forEach(function (sec, i) {
      if (!sec || secs.indexOf(sec) !== i) return;
      var h = sec.querySelector(':scope > h2, :scope > h1');
      if (h && !h.querySelector('.rh-sec-no')) h.insertBefore(el('span', { className: 'rh-sec-no', text: String(i + 1) }), h.firstChild);
    });
    // 節の見出しの文字は番号を足す前のもの（collect で取ってある）をそのまま使う
  }

  function init() {
    // 片付けた欄に、控えでは答えたと分からないカードがあるときだけ、保存先を先に読んでから組み立てる。
    // 遅いときは待たずに控えだけで決める（読んだ内容は connect がそのまま使う）
    var first = hasApi() ? fetchDoc() : null;
    var unsure = first && unsureInBox(document.querySelector('[data-review-tidied]')).length;
    var waited = unsure ? Promise.race([first.catch(noop), new Promise(function (ok) { setTimeout(ok, 1500); })]) : Promise.resolve();
    waited.then(function (doc) { start(doc, first); });
  }
  function start(doc, first) {
    liftHidden(doc);
    hideEmptiedSections();
    collect();
    lookOnly = recs.every(function (r) { return r.kind === 'look'; });
    numberAll();
    noteAllTidied();
    recs.forEach(mount);
    toastEl = el('div', { className: 'rh-toast', role: 'status', 'aria-live': 'polite' });
    buildBar();
    applyProject();
    paintProjectForm();
    buildViewer();
    buildCompare();
    document.body.appendChild(toastEl);
    cmp = cmp.filter(function (id) { return byId[id]; });
    // 過去の案の折りたたみに件数を出す
    Array.prototype.forEach.call(document.querySelectorAll('details[data-review-past] > summary'), function (s) {
      var n = s.parentElement.querySelectorAll('[data-review-id]').length;
      if (!s.querySelector('.rh-past-n')) s.appendChild(el('span', { className: 'rh-past-n', text: ' ' + n + ' 件' }));
    });
    var kept = load('shelf', []);
    applyShelf(Array.isArray(kept) ? kept : []);
    renderCompareBar();
    setMode('checking');
    connect(first);
    window.addEventListener('popstate', route);
    window.addEventListener('hashchange', route);
    window.addEventListener('scroll', function () {
      if (!scrollTick) { scrollTick = true; requestAnimationFrame(updateInView); }
    }, { passive: true });
    window.addEventListener('resize', function () { updateInView(); layout(); });
    window.addEventListener('pagehide', flushOnLeave);
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'hidden') flushOnLeave();
      else { onVisible(); refreshInbox(); }
    });
    // 同じ端末の別のタブで入力したら、こちらにも反映する
    window.addEventListener('storage', function (e) {
      if (e.key !== BASE + ':entries' || !e.newValue) return;
      var other;
      try { other = normalizeAll(JSON.parse(e.newValue)); } catch (err) { return; }
      var moved = false;
      Object.keys(other).forEach(function (id) {
        if (has(byId, id) && (!has(data, id) || newer(other[id], data[id]))) { data[id] = other[id]; moved = true; }
      });
      if (moved) repaintAll();
    });
    if (dupIds.length) toast('カードの HTML に誤りがあります。担当のエージェントに伝えてください: ' + dupIds.join('、'));
    updateInView();
    route();
    restorePlace();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
