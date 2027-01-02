// 「全案件」の表。全部の案件の作業を、状態と、最後の更新からの日数で並べる。
// 行は portal.py の /api/tasks から EVERY ごとに読む。ポータルの中では、質問箱を開くことと、⌘ の付いたキーをポータルに頼む
(function () {
  'use strict';
  var EVERY = 5000, DAY = 86400000, NARROW = 150;
  var PILL_H = 72, GAP = 8, LANE_TOP = 16, LANE_PAD = 24;
  var NAMES = { owner: 'あなた待ち', running: '走ってる', others: 'ほかを待ってる', stuck: '止まってる' };
  var WHY = { owner: '答えてほしいこと', running: 'いましていること', others: '待っていること', stuck: '止まっている理由' };
  var looks = window.PortalLooks;
  var inPortal = window.parent !== window;
  var phone = matchMedia('(max-width:760px)');
  var $ = function (id) { return document.getElementById(id); };
  var plot = $('plot'), vt = $('vt'), pane = $('pane'), scrim = $('scrim'), bar = $('cmdbar'), toast = $('toast');
  var help = $('help'), cmd = $('cmd'), q = $('cmdq'), hitList = $('cmdlist'), shelve = $('shelve');

  var data = null;      // 読んだまま
  var all = [];         // 全部の行
  var projects = {};
  var rows = [];        // いまの絞り込みで見える行
  var states = Object.keys(NAMES).map(function (k) { return { key: k, label: NAMES[k], list: [], on: true }; });
  var oldest = null;
  var sel = null;
  var picked = new Set();
  var only = new Set(); // 1 つでもあれば、その案件だけを出す。隠してある案件も、ここに入っているあいだは出す
  var filter = 'today';
  var FILTERS = [
    ['today', 'に確認する', function (r) { return !out(r) && r.state === 'owner'; }],
    ['all', '全部', function (r) { return !out(r); }],
    ['old', '2 週間以上動いていない', function (r) { return !out(r) && r.days >= 14; }],
    ['moved', 'に動いた', function (r) { return !out(r) && r.days === 0; }],
    ['out', '外した作業', out]
  ];

  function out(r) { return !!(r.away || r.shelf); }
  function visible(id) { return only.size ? only.has(id) : !projects[id].off; }
  function shown(r) { return visible(r.project); }
  function esc(v) { return String(v == null ? '' : v).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function load(k) { try { return localStorage.getItem('portal-' + k); } catch (e) { return null; } }
  function store(k, v) { try { localStorage.setItem('portal-' + k, v); } catch (e) { /* 残せなくても動く */ } }
  function two(n) { return ('0' + n).slice(-2); }
  function midnight(t) { var d = new Date(t); return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime(); }
  function md(t) { var d = new Date(t); return (d.getMonth() + 1) + '/' + d.getDate(); }
  function hm(t) { var d = new Date(t); return d.getHours() + ':' + two(d.getMinutes()); }
  function ymd(n) { var d = new Date(); d.setDate(d.getDate() + n); return d.getFullYear() + '-' + two(d.getMonth() + 1) + '-' + two(d.getDate()); }
  function byDays(a, b) { return b.days - a.days; }
  // 上から順に見ていく一覧の並び。急ぎを先にし、同じ日の作業は、案件を行き来しないようにまとめる
  function byTurn(a, b) { return !!b.urgent - !!a.urgent || byDays(a, b) || a.pj.look.name.localeCompare(b.pj.look.name, 'ja'); }
  function listed() { return filter === 'today'; }
  function row(id) { return all.filter(function (r) { return r.id === id; })[0]; }
  function dayText(r) { return r.days ? r.days + ' 日前' : '今日'; }
  function ago(r) { return r.state === 'owner' ? (r.days ? r.days + ' 日前' : '今日') + 'から待っています' : r.days ? r.days + ' 日前に更新' : '今日更新'; }
  function mark(p) { return '<i class="pm" aria-hidden="true" style="background:' + esc(p.look.color) + '">' + esc(p.look.initials) + '</i>'; }
  function active(name) { return FILTERS.filter(function (f) { return f[0] === name; })[0][2]; }

  /* ===== 読む ===== */
  // 描き直すかどうかは、画面に出る内容で決める。時刻だけが変わったときは描き直さない
  var drawn = '';
  function take(got) {
    data = got;
    projects = {};
    var today = midnight(Date.now());
    got.projects.forEach(function (p) {
      p.look = looks.of(p);
      p.now.old = p.now.at ? Math.max(0, Math.round((today - midnight(p.now.at)) / DAY)) : 0;
      projects[p.id] = p;
    });
    all = got.rows.map(function (r) {
      var at = Date.parse(r.updated);
      r.days = Math.max(0, Math.round((today - midnight(at)) / DAY));
      r.since = md(at);
      r.pj = projects[r.project];
      delete r.updated;
      return r;
    });
    only.forEach(function (id) { if (!projects[id]) only.delete(id); });
    view();
    tell();
    stamp();
    var now = JSON.stringify([all, got.loading]);
    if (now === drawn || drag) return;
    drawn = now;
    render();
  }
  function stamp() {
    var text = md(data.checked) + ' ' + hm(data.checked) + ' 時点の作業 ' + all.length + ' 件';
    if (data.loading) text += '。GitHub の Issue と PR を読んでいます';
    else if (data.failed.length) text += '。GitHub を読めなかったリポジトリ：' + data.failed.join('、');
    if ((data.broken || []).length) text += '。記録が壊れていて読めない案件：' + data.broken.join('、');
    if (missed >= 3) text = '表を読み直せません。' + text;
    if ($('stamp').textContent !== text) $('stamp').textContent = text;
  }
  var asked = 0, taken = 0;
  function refresh() {
    var turn = ++asked;
    return fetch('api/tasks', { cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    }).then(function (got) {
      // 先に頼んだ分があとから届いたら、使わない。外した行が一瞬戻って見えるのを防ぐ
      if (turn < taken) return;
      taken = turn;
      take(got);
    });
  }
  // ポータルが別の質問箱を出しているあいだは、この画面の幅が 0 になる。そのあいだは読まない
  // 続けて読めないときは、前の表のままだと伝える。サーバーが起動し直しているあいだの 1、2 回では出さない
  var missed = 0;
  function tick() {
    if (!window.innerWidth) return Promise.resolve();
    return refresh().then(function () { missed = 0; }, function () { missed++; }).then(function () { if (data) stamp(); });
  }

  /* ===== 描く ===== */
  function view() {
    var f = active(filter);
    rows = all.filter(function (r) { return f(r) && shown(r); });
    states.forEach(function (s) { s.list = rows.filter(function (r) { return r.state === s.key; }).sort(byDays); });
    oldest = rows.slice().sort(byDays)[0] || null;
  }
  function lanes() {
    var open = states.filter(function (s) { return s.on && s.list.length; });
    if (listed()) return [rows.slice().sort(byTurn)];
    if (phone.matches) return [rows.filter(function (r) { return open.some(function (s) { return s.key === r.state; }); }).sort(byDays)];
    return open.map(function (s) { return s.list; });
  }
  function order() { return [].concat.apply([], lanes()); }

  function drawFilters() {
    $('flt').innerHTML = FILTERS.map(function (x, i) {
      var n = all.filter(function (r) { return x[2](r) && shown(r); }).length;
      return x[0] === 'out' && !n && filter !== 'out' ? '' : '<button type="button" class="fb" data-f="' + x[0] + '" aria-pressed="' + (filter === x[0]) + '">' + (x[0] === 'today' || x[0] === 'moved' ? md(Date.now()) + ' ' : '') + x[1] + '<b>' + n + '</b><kbd>' + (i + 1) + '</kbd></button>';
    }).join('');
  }
  // 目のアイコンはポータルの左の列にあるので、どの案件を隠しているかを伝える
  var told = '';
  function tell() {
    var d = { type: 'review-inbox-portal-hidden', ids: Object.keys(projects).filter(function (id) { return !visible(id); }), only: only.size > 0 };
    var now = JSON.stringify(d);
    if (!inPortal || !data || now === told) return;
    told = now;
    window.parent.postMessage(d, location.origin);
  }
  function drawCounts() {
    // 一覧にあるのは「あなた待ち」だけなので、状態ごとの件数は出さない
    $('kpis').hidden = listed();
    $('kpis').innerHTML = states.map(function (s) {
      var n = s.list.length;
      return '<button type="button" class="k ' + s.key + '" data-k="' + s.key + '" aria-pressed="' + s.on + '"' + (n ? '' : ' disabled') + '><span class="hd"><span class="l">' + s.label + '</span></span><span class="v">' + n + '<span class="chk"></span></span></button>';
    }).join('') + (oldest ? '<button type="button" class="oldest" data-id="' + esc(oldest.id) + '"><span class="hd"><span class="l">いちばん長く更新されていない作業</span></span><span class="v">'
      + (oldest.days ? oldest.days + '<small>日前</small>' : '今日') + '<span class="n">' + esc(oldest.name) + '</span></span></button>' : '');
  }
  // 一覧の 1 行では、題を切らずに出す
  function line(r, i) {
    return '<li><span class="no">' + (i + 1) + '</span>' + pill(r, 'ln') + '</li>';
  }
  function pill(r, cls, style) {
    var ln = cls === 'ln';
    var on = sel === r.id;
    return '<button type="button" class="pill ' + (r.state === 'owner' ? 'o ' : '') + (r === oldest ? 'max ' : '') + (on ? 'sel ' : '') + (picked.has(r.id) ? 'picked ' : '') + (cls || '') + '" data-id="' + esc(r.id) + '" tabindex="' + (on ? 0 : -1) + '"' + (style ? ' style="' + style + '"' : '')
      + ' aria-pressed="' + on + '" aria-label="' + esc([r.title, r.pj.look.name, NAMES[r.state], r.tag, ago(r)].join('。')) + '"><span class="n">' + esc(ln ? r.title : r.name) + '</span>'
      + '<span class="t">' + mark(r.pj) + (ln ? '<span class="pn">' + esc(r.pj.look.name) + '</span>' : '') + '<span class="d">' + dayText(r) + '</span><span class="tg">' + (r.urgent ? '急ぎ・' : '') + esc(r.tag) + '</span></span></button>';
  }
  function emptyText() {
    if (!data) return '作業を読んでいます';
    if (data.loading && !all.length) return 'GitHub の Issue と PR を読んでいます';
    // ほかの案件に当てはまる作業があるのに、何も無いと読ませない
    if (all.some(function (r) { return active(filter)(r) && !shown(r); })) return '表示している案件には、この絞り込みに当てはまる作業はありません';
    return filter === 'today' ? 'いま確認するものはありません' : filter === 'out' ? '外した作業はありません' : 'この絞り込みに当てはまる作業はありません';
  }
  function drawChart() {
    var open = states.filter(function (s) { return s.on && s.list.length; });
    plot.parentNode.classList.toggle('listed', listed());
    if (listed() && open.length) { plot.innerHTML = '<ol class="tl">' + order().map(line).join('') + '</ol>'; return; }
    if (!open.length) { plot.innerHTML = '<p class="none">' + emptyText() + '</p>'; return; }
    plot.innerHTML = '<div class="lab"></div><div class="lanes"></div>';
    var width = plot.querySelector('.lanes').clientWidth;
    if (width < 240) return;
    // 作業の幅は、上の件数の欄 1 つと同じにする
    var cell = document.querySelector('.kpis .k');
    var pw = Math.round(cell && cell.offsetWidth || NARROW);
    plot.style.setProperty('--pw', pw + 'px');
    plot.classList.toggle('narrow', pw < NARROW);
    var max = Math.max(14, oldest.days + 2);
    var x = function (d) { return Math.round((1 - d / max) * width); };
    var labels = '', body = '';
    open.forEach(function (s) {
      // 横に重なる作業は、同じ左端に積む
      var stacks = [];
      s.list.forEach(function (r) {
        var last = stacks[stacks.length - 1], right = r.days < max / 3;
        // 新しい作業は、右端をその日に合わせる。右へはみ出さないように
        var left = right ? Math.max(0, x(r.days) - pw) : Math.min(x(r.days), width - pw);
        if (last && left < last.left + pw + GAP) last.items.push(r);
        else stacks.push({ left: left, right: right, items: [r] });
      });
      var h = Math.max.apply(null, stacks.map(function (t) { return t.items.length; })) * (PILL_H + GAP) + LANE_PAD;
      labels += '<div class="lane-label ' + s.key + '" style="height:' + h + 'px">' + s.label + '<b>' + s.list.length + ' 件</b></div>';
      body += '<div class="lane" style="height:' + h + 'px">' + stacks.map(function (t) {
        return t.items.map(function (r, i) { return pill(r, t.right ? 'r' : '', 'left:' + t.left + 'px;top:' + (LANE_TOP + i * (PILL_H + GAP)) + 'px'); }).join('');
      }).join('') + '</div>';
    });
    // 目盛りは 1 週間ごと。文字が重なる幅のときは、間を空けて出す
    var every = Math.ceil(80 / (x(0) - x(7))), grid = '', axis = '';
    for (var w = 0; w * 7 <= max; w++) {
      grid += '<i' + (w ? '' : ' class="today"') + ' style="left:' + x(w * 7) + 'px"></i>';
      if (w % every === 0 && (!w || x(w * 7) > 24)) axis += '<span' + (w ? '' : ' class="today"') + ' style="left:' + x(w * 7) + 'px">' + (w ? w + ' 週間前' : '今日') + '</span>';
    }
    plot.innerHTML = '<div class="lab">' + labels + '<div class="axis-spacer"></div></div><div class="lanes"><div class="zone" style="width:' + x(14) + 'px"></div><div class="grid">' + grid + '</div>' + body + '<div class="axis">' + axis + '</div></div>';
  }
  function drawList() {
    var list = lanes()[0] || [], week = null, day = null, html = '';
    if (!phone.matches || listed()) { vt.innerHTML = ''; return; }
    list.forEach(function (r) {
      var w = Math.floor(r.days / 7);
      if (r.days !== day && day !== null) html += '</div>';
      if (w !== week) html += '<div class="vwk">' + (w ? w + ' 週間以上前' : '1 週間以内') + '</div>';
      if (r.days !== day) html += '<div class="vd"><b>' + (r.days || '今日') + '</b><small>' + (r.days ? '日前' : '') + '</small></div><div class="vi">';
      week = w; day = r.days;
      html += pill(r);
    });
    vt.innerHTML = list.length ? '<div class="vg">' + html + '</div></div>' : '<p class="none">' + emptyText() + '</p>';
  }

  function button(attrs, label, key, main) {
    return '<button type="button" class="btn' + (main ? ' p' : '') + '" ' + attrs + '><span class="bl">' + label + '</span><span class="sp"><kbd>' + key + '</kbd></span></button>';
  }
  function asks(r) {
    var first = r.asks.slice(0, 6);
    return '<ul class="al">' + first.map(function (a) {
      return '<li>' + (a.card ? '<button type="button" data-card="' + esc(a.card) + '">' + esc(a.text) + '</button>' : esc(a.text)) + '</li>';
    }).join('') + '</ul>' + (r.asks.length > first.length ? '<p class="more">ほか ' + (r.asks.length - first.length) + ' 件は、質問箱で見られます</p>' : '');
  }
  function outText(r) {
    if (r.shelf) return '<div class="ask"><small>棚上げした理由</small>' + esc(r.shelf.reason) + '<p class="more">' + (r.shelf.until ? r.shelf.until.split('-').map(Number).slice(1).join('/') + ' に戻ります' : '戻すまで、棚上げのままです') + '</p></div>';
    return r.away ? '<p class="upd">' + md(r.away) + ' の ' + hm(r.away) + ' に戻ります</p>' : r.returned ? '<p class="upd">棚上げから戻りました</p>' : '';
  }
  function detail() {
    var r = row(sel);
    if (!r) return '<div class="db empty">' + (rows.length ? '作業を選ぶと、ここに詳細が出ます' : emptyText()) + '</div>';
    var mine = r.state === 'owner', list = order();
    var now = r.pj.now;
    var facts = [['ブランチ', r.branch], ['作業の状況', r.work], ['終わりの条件', r.goal], ['担当のボット', r.bot],
      ['この案件でいましていること', r.kind === 'run' ? '' : now.text + (now.text && now.old ? '（' + now.old + ' 日前に書かれた文）' : '')], ['この案件で今日終わったこと', now.done.join('、')]];
    return '<div class="ph"><span class="badges"><span class="badge' + (mine ? ' o' : '') + '">' + NAMES[r.state] + '</span><span class="badge">' + esc(r.tag) + '</span></span>'
      + '<span class="nav"><button type="button" data-step="-1" aria-label="前の作業">前</button><span>' + (list.indexOf(r) + 1) + ' / ' + list.length + '</span><button type="button" data-step="1" aria-label="次の作業">次</button></span>'
      + '<button type="button" class="x" data-close aria-label="閉じる">✕</button></div>'
      + '<div class="db"><p class="ppj">' + mark(r.pj) + esc(r.pj.look.name) + '</p><h3>' + esc(r.title) + '</h3>'
      + '<div class="days">' + (r.days ? '<b>' + r.days + '</b>日前' : '<b>今日</b>') + '<span>' + r.since + (mine ? ' から待っています' : ' に更新') + '</span></div>'
      + outText(r)
      + '<div class="ask' + (mine ? ' o' : '') + '"><small>' + (mine && r.kind === 'card' && r.asks.length === 1 ? '状況' : WHY[r.state]) + '</small>' + (mine && r.asks.length > 1 ? asks(r) : esc(r.reason)) + '</div>'
      + '<div class="acts">' + (r.kind === 'card' ? button('data-open', '質問箱で答える', 'Enter', true) : '')
      + (r.url ? '<a class="btn p" data-gh href="' + esc(r.url) + '" target="_blank" rel="noopener"><span class="bl">GitHub で ' + esc(r.issue) + ' を開く</span><span class="sp"><kbd>Enter</kbd></span></a>' : '')
      + (r.kind === 'item' ? button('data-chat="' + esc(r.number) + '"', 'Orca のチャットを開く', 'Enter', true) : '')
      + (r.kind === 'run' || r.kind === 'note' && !r.url ? button('data-open', '質問箱を開く', 'Enter', true) : '')
      + button('data-away', out(r) ? '戻す' : '明日まで外す', 'Z') + (r.topic && !out(r) ? button('data-shelve', '話題を棚上げする', '⇧Z') : '') + '</div>'
      + '<dl>' + facts.map(function (f) { return f[1] ? '<dt>' + f[0] + '</dt><dd>' + esc(f[1]) + '</dd>' : ''; }).join('') + '</dl></div>'
      + '<div class="hint"><span><kbd>J</kbd><kbd>K</kbd> 次・前の作業</span><span><kbd>?</kbd> キー操作の一覧</span></div>';
  }
  function pillOf(id) { return document.querySelector((phone.matches && !listed() ? '.vt' : '.chart') + ' .pill[data-id="' + CSS.escape(id) + '"]'); }
  function select(id, opts) {
    opts = opts || {};
    sel = id;
    document.querySelectorAll('.pill').forEach(function (p) {
      var on = p.dataset.id === id;
      p.classList.toggle('sel', on);
      p.setAttribute('aria-pressed', on);
      p.tabIndex = on ? 0 : -1;
    });
    pane.innerHTML = '<div class="pin">' + detail() + '</div>';
    var p = opts.focus && id && pillOf(id);
    if (p) { still = true; p.focus({ preventScroll: true }); p.scrollIntoView({ block: 'nearest' }); }
    if (phone.matches && opts.sheet) { pane.classList.add('on'); scrim.classList.add('on'); pane.scrollTop = 0; }
  }
  // 描き直しても、キーの入っている所が変わらないようにする
  function focused() {
    var a = document.activeElement, d = a && a.dataset;
    if (!d || !a.closest('.wrap')) return null;
    var name = ['f', 'k', 'id', 'step', 'card', 'open', 'chat', 'away', 'shelve', 'gh'].filter(function (k) { return k in d; })[0];
    return name ? { box: '#' + a.closest('[id]').id, at: '[data-' + name + '="' + CSS.escape(d[name]) + '"]', pill: a.classList.contains('pill') } : null;
  }
  var shownIds = []; // 最後に描いた並び
  function render() {
    var was = focused(), at = shownIds.indexOf(sel);
    still = true;
    view();
    tell();
    drawFilters(); drawCounts();
    var list = order();
    // 選んでいた作業が消えたら、同じ位置に来た作業を選ぶ。続けて Z を押せるように
    if (!list.some(function (r) { return r.id === sel; })) sel = list.length ? list[Math.max(0, Math.min(at, list.length - 1))].id : null;
    shownIds = list.map(function (r) { return r.id; });
    // 絞り込みや目のアイコンで見えなくなった作業は、選択から外す。見えない作業に操作が当たらないように
    picked.forEach(function (id) { if (shownIds.indexOf(id) < 0) picked.delete(id); });
    drawChart(); drawList();
    select(sel);
    syncPicked();
    if (!was) return;
    var next = was.pill ? sel && pillOf(sel) : document.querySelector(was.box + ' ' + was.at) || sel && pillOf(sel);
    if (next) next.focus({ preventScroll: true });
  }

  /* ===== 移る ===== */
  function where() {
    var ls = lanes();
    for (var a = 0; a < ls.length; a++) {
      var b = ls[a].findIndex(function (r) { return r.id === sel; });
      if (b >= 0) return { ls: ls, a: a, b: b };
    }
    return { ls: ls, a: 0, b: 0 };
  }
  function go(r) { if (r) select(r.id, { focus: true }); }
  function step(n) {
    var list = order(), i = list.findIndex(function (r) { return r.id === sel; });
    go(list[i < 0 ? 0 : Math.max(0, Math.min(list.length - 1, i + n))]);
  }
  function side(n) {
    var w = where(), lane = w.ls[w.a] || [];
    go(lane[Math.max(0, Math.min(lane.length - 1, w.b + n))]);
  }
  function updown(n) {
    var w = where();
    if (w.ls.length < 2) { step(n); return; }
    var days = w.ls[w.a][w.b].days;
    go((w.ls[w.a + n] || []).slice().sort(function (x, y) { return Math.abs(x.days - days) - Math.abs(y.days - days); })[0]);
  }
  function allStates() { states.forEach(function (s) { s.on = true; }); }
  function setFilter(name) {
    filter = name;
    allStates();
    render();
  }
  // その案件だけを出す。もうその案件だけなら、全部に戻す
  function showOnly(id) {
    var had = only.size === 1 && only.has(id);
    only.clear();
    if (!had) only.add(id);
    allStates();
    render();
  }
  function onlyKey() {
    var r = row(sel);
    if (r) showOnly(r.project);
    else if (only.size) { only.clear(); render(); }
  }
  // 案件を隠すか、戻す。一部の案件だけを出しているあいだは、そこに足すか外すだけで、隠した記録は変えない
  function toggleEye(id) {
    // 質問箱の無いボットは左の列に並ばないので、隠すと戻せなくなる
    if (!only.size && !projects[id].url) { say('左の列に無い案件は隠せません'); return; }
    if (!only.size) { setOff(id, !projects[id].off); return; }
    if (only.has(id)) only.delete(id); else only.add(id);
    allStates();
    render();
  }
  function setOff(id, off) {
    var name = projects[id].look.name;
    put('api/off', { id: id, off: off }).then(function () { if (off) say('「' + name + '」を隠しました。左の列の目のアイコンで戻せます'); },
      function () { say('切り替えられませんでした。もう一度押してください'); });
  }
  function toggleState(key) {
    var s = states.filter(function (x) { return x.key === key; })[0];
    s.on = !s.on;
    if (!order().length) s.on = true;
    render();
  }

  /* ===== 質問箱を開く ===== */
  function openInbox(r, card) {
    var look = r.kind === 'card' && r.look;
    var id = card || r.card;
    var hash = !id ? '' : look ? '#view=' + encodeURIComponent(id) + '/1' : '#' + encodeURIComponent(id);
    // 棚上げから戻ったことは、開いて見たら消す
    if (r.returned) put('api/shelf', { id: r.project, topic: r.returned, seen: true }).catch(function () { /* 次に開いたときに消す */ });
    if (inPortal) window.parent.postMessage({ type: 'review-inbox-portal-open', id: r.project, hash: hash }, location.origin);
    else location.href = r.pj.url + hash;
  }
  function openMain() {
    var b = pane.querySelector('[data-open], [data-chat], [data-gh]');
    if (b) b.click();
  }

  /* ===== 外す・戻す・棚上げ ===== */
  function send(path, body) {
    return fetch(path, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }).then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); });
  }
  // 保存はできているので、読み直しに失敗しても、できなかったとは伝えない
  function reread() { return refresh().catch(function () { /* 次に読んだときに反映する */ }); }
  function put(path, body) { return send(path, body).then(reread); }
  // 1 つずつ順に送る。できた分は list から除くので、失敗したあとにもう一度呼ぶと、残りだけを送る。live が false を返したら、残りは送らない
  function putEach(path, list, bodyOf, live) {
    if (!list.length || live && !live()) return Promise.resolve();
    return send(path, bodyOf(list[0])).then(function () { list.shift(); return putEach(path, list, bodyOf, live); });
  }
  var sayTimer = 0;
  function say(text) {
    toast.textContent = text;
    toast.hidden = false;
    clearTimeout(sayTimer);
    sayTimer = setTimeout(function () { toast.hidden = true; }, 4000);
  }
  // 外す・戻すの送信は 1 つずつ。終わる前にもう一度押しても、重ねて送らない
  var moving = false;
  function moveRows(work, done, failed) {
    if (moving) return;
    moving = true;
    work().then(function () { return done; }, function () { return failed + 'ませんでした。もう一度押してください'; })
      .then(function (text) { return reread().then(function () { say(text); moving = false; }); });
  }
  // できた作業は選択から外し、できなかった作業は選んだまま残す。もう一度押したときに、同じ作業に当たるように
  function setAway(list, on) {
    return send('api/away', { ids: list.map(function (r) { return r.id; }), on: on }).then(function () { unpick(list); });
  }
  function putAway(list) {
    moveRows(function () { return setAway(list, true); }, (list.length > 1 ? list.length + ' 件' : '「' + list[0].name + '」') + 'を明日まで外しました。「外した作業」から戻せます', '外せ');
  }
  function bringBack(list) {
    var shelved = list.filter(function (r) { return r.shelf; }), away = list.filter(function (r) { return !r.shelf; });
    var one = list[0];
    moveRows(function () {
      return (away.length ? setAway(away, false) : Promise.resolve()).then(function () {
        var all = shelved.slice();
        return putEach('api/shelf', shelved, function (r) { return { id: r.project, topic: r.topic, back: true }; })
          .finally(function () { unpick(all.filter(function (r) { return shelved.indexOf(r) < 0; })); });
      });
    }, list.length > 1 ? list.length + ' 件を戻しました' : one.shelf ? '「' + one.topic + '」を棚上げから戻しました' : '「' + one.name + '」を戻しました', '戻せ');
  }
  function toggleAway(r) { if (r) (out(r) ? bringBack : putAway)([r]); }
  // 棚上げは話題ごとなので、選んだ作業を話題にまとめる。rest は、選んでいないのに一緒に棚上げになるカード
  function topicsOf(list) {
    var groups = [];
    list.filter(canShelve).forEach(function (r) {
      if (groups.some(function (g) { return g.project === r.project && g.topic === r.topic; })) return;
      var same = all.filter(function (x) { return x.project === r.project && x.topic === r.topic && !x.shelf; });
      var texts = function (rows) { return [].concat.apply([], rows.map(function (x) { return x.asks.map(function (a) { return a.text; }); })); };
      groups.push({ project: r.project, pj: r.pj, topic: r.topic, cards: texts(same).length, rest: texts(same.filter(function (x) { return list.indexOf(x) < 0; })) });
    });
    return groups;
  }
  function canShelve(r) { return !!r.topic && !out(r); }
  function openShelve(list) {
    var groups = topicsOf(list);
    if (!groups.length) { if (list.length) say('棚上げできるのは、質問箱のまだ答えていないカードだけです'); return; }
    var one = groups.length === 1, others = list.filter(function (r) { return !canShelve(r); }).length;
    var total = groups.length, cards = groups.reduce(function (n, g) { return n + g.cards; }, 0);
    var title = one ? '「' + groups[0].topic + '」を棚上げ' : groups.length + ' つの話題を棚上げ';
    shelve.innerHTML = '<form>' + (one ? '<p class="ppj">' + mark(groups[0].pj) + esc(groups[0].pj.look.name) + '</p>' : '') + '<h2 id="shelve-title">' + esc(title) + 'する</h2>'
      + '<p class="note">' + (one ? 'この話題' : 'これらの話題') + 'のカード ' + cards + ' 件を、件数・通知・期限から外します。担当のエージェントにも、棚上げしたことが届きます。</p>'
      + '<ul class="tps">' + groups.map(function (g) {
        var more = g.rest.length - 3;
        if (one && !g.rest.length) return '';
        return '<li>' + (one ? '' : '<p class="tp">' + mark(g.pj) + esc(g.topic) + '<span>' + g.cards + ' 件</span></p>')
          + (g.rest.length ? '<p class="rest">選んでいない ' + g.rest.length + ' 件も、同じ話題なので一緒に棚上げします</p><ul>' + g.rest.slice(0, 3).map(function (t) { return '<li>' + esc(t) + '</li>'; }).join('') + (more > 0 ? '<li>ほか ' + more + ' 件</li>' : '') + '</ul>' : '') + '</li>';
      }).join('') + '</ul>'
      + (others ? '<p class="note">選んだ作業のうち ' + others + ' 件は、質問箱のカードではないか、もう外してあるので、そのまま残します。</p>' : '')
      + '<label>理由<textarea name="reason" rows="2" required maxlength="500" placeholder="例: 来月の試食会の準備を先にするため"></textarea></label>'
      + '<fieldset><legend>戻す時期</legend><label><input type="radio" name="when" value="date" checked>日付を指定</label><input type="date" name="date" required aria-label="戻す日" min="' + ymd(1) + '" value="' + ymd(30) + '">'
      + '<label><input type="radio" name="when" value="hand">自分が戻すまで</label></fieldset>'
      + '<div class="foot"><button type="button" class="cb-b" data-cancel>キャンセル</button><button type="submit" class="cb-b p">棚上げする</button></div></form>';
    var form = shelve.querySelector('form');
    form.addEventListener('change', function () { form.date.disabled = form.when.value === 'hand'; });
    form.reason.addEventListener('input', function () { form.reason.setCustomValidity(''); });
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var reason = form.reason.value.trim();
      if (!reason) { form.reason.setCustomValidity('理由を入力してください'); form.reason.reportValidity(); return; }
      var until = form.when.value === 'date' ? form.date.value : null, go = form.querySelector('[type=submit]');
      go.disabled = true;
      // 途中でキャンセルしたら、残りは送らない。そのあと別の話題の窓を開いていても、その窓には触らない
      var live = function () { return shelve.open && form.isConnected; };
      putEach('api/shelf', groups, function (g) { return { id: g.project, topic: g.topic, reason: reason, until: until }; }, live).then(reread).then(function () {
        if (groups.length) { say(total - groups.length + ' つの話題は棚上げしました。キャンセルしたので、残りの ' + groups.length + ' つはそのままです'); return; }
        if (live()) shelve.close();
        say(title + 'しました。「外した作業」から戻せます');
      }, function () {
        go.disabled = false;
        say((one ? '' : '残りの ' + groups.length + ' つを') + '棚上げできませんでした。もう一度押してください');
        reread();
      });
    });
    shelve.showModal();
    form.reason.focus();
  }

  /* ===== まとめて選ぶ ===== */
  function syncPicked() {
    document.querySelectorAll('.pill').forEach(function (p) { p.classList.toggle('picked', picked.has(p.dataset.id)); });
    $('cbN').textContent = picked.size;
    bar.classList.toggle('on', picked.size > 0);
    bar.classList.toggle('has', picked.size > 0);
    var list = pickedRows();
    $('cbAway').textContent = list.length && list.every(out) ? '戻す' : '明日まで外す';
    $('cbShelve').hidden = !list.some(canShelve);
  }
  function togglePick(id) {
    if (!id) return;
    if (!picked.delete(id)) picked.add(id);
    syncPicked();
  }
  function pickedRows() { return all.filter(function (r) { return picked.has(r.id); }); }
  // キーとボタンは、まとめて選んでいればその全部に、いなければ今の 1 件に当てる
  function targets() { return picked.size ? pickedRows() : [row(sel)].filter(Boolean); }
  function awayMany() {
    var list = pickedRows(), rest = list.filter(function (r) { return !out(r); });
    if (rest.length) putAway(rest); else if (list.length) bringBack(list);
  }
  function unpick(list) { list.forEach(function (r) { picked.delete(r.id); }); syncPicked(); }
  function clearPick() { picked.clear(); syncPicked(); }
  function copyPicked() {
    var list = pickedRows();
    var text = '全案件の表で選んだ作業 ' + list.length + ' 件\n' + list.map(function (r) {
      return '- ' + r.pj.look.name + '：' + r.name + '（' + NAMES[r.state] + '、' + r.tag + '、' + ago(r) + '）' + (r.url ? ' ' + r.url : '');
    }).join('\n') + '\n';
    navigator.clipboard.writeText(text).then(function () { say(list.length + ' 件をコピーしました'); }, function () { say('コピーできませんでした'); });
  }
  // 空いた所をドラッグして、四角にかかった作業を選ぶ。⇧ か ⌘ を押していれば、いまの選択に足す
  var drag = null;
  document.addEventListener('mousedown', function (e) {
    var box = e.button === 0 && !phone.matches && e.target.closest('.chart .lanes');
    if (!box || e.target.closest('.pill')) return;
    e.preventDefault();
    var rect = box.appendChild(document.createElement('div'));
    rect.className = 'marquee';
    drag = { box: box, from: box.getBoundingClientRect(), x: e.clientX, y: e.clientY, rect: rect, base: e.shiftKey || e.metaKey || e.ctrlKey ? new Set(picked) : new Set() };
  });
  document.addEventListener('mousemove', function (e) {
    if (!drag) return;
    var x1 = Math.min(drag.x, e.clientX), y1 = Math.min(drag.y, e.clientY), x2 = Math.max(drag.x, e.clientX), y2 = Math.max(drag.y, e.clientY);
    Object.assign(drag.rect.style, { left: x1 - drag.from.left + 'px', top: y1 - drag.from.top + 'px', width: x2 - x1 + 'px', height: y2 - y1 + 'px' });
    picked = new Set(drag.base);
    drag.box.querySelectorAll('.pill').forEach(function (p) {
      var b = p.getBoundingClientRect();
      if (b.right > x1 && b.left < x2 && b.bottom > y1 && b.top < y2) picked.add(p.dataset.id);
    });
    syncPicked();
  });
  document.addEventListener('mouseup', function (e) {
    if (!drag) return;
    drag.rect.remove();
    if (Math.abs(e.clientX - drag.x) + Math.abs(e.clientY - drag.y) < 5) { picked = drag.base; syncPicked(); }
    drag = null;
  });

  /* ===== 探す ===== */
  var hits = [], at = 0, back = null;
  function norm(v) { return String(v || '').toLowerCase().normalize('NFKC'); }
  function search() {
    var words = norm(q.value).split(/\s+/).filter(Boolean);
    hits = states.reduce(function (found, s) {
      return found.concat(all.filter(function (r) {
        var text = norm([r.name, r.title, r.tag, r.issue, r.pj.look.name, r.topic].join(' '));
        return r.state === s.key && words.every(function (w) { return text.indexOf(w) >= 0; });
      }).sort(byDays));
    }, []);
    at = 0;
    drawHits();
  }
  function drawHits() {
    var last = null;
    hitList.innerHTML = hits.map(function (r, i) {
      var head = r.state !== last ? '<li class="g" role="presentation">' + NAMES[r.state] + '</li>' : '';
      last = r.state;
      return head + '<li class="it' + (r.state === 'owner' ? ' o' : '') + '" role="option" id="hit-' + i + '" data-hit="' + i + '" aria-selected="' + (i === at) + '">' + mark(r.pj) + '<span class="n">' + esc(r.name) + '</span><span class="tg">' + esc(r.tag) + '</span><span class="d">' + dayText(r) + '</span></li>';
    }).join('') || '<li class="none" role="presentation">見つかりませんでした</li>';
    if (!hits.length) { q.removeAttribute('aria-activedescendant'); return; }
    q.setAttribute('aria-activedescendant', 'hit-' + at);
    hitList.querySelector('[aria-selected=true]').scrollIntoView({ block: 'nearest' });
  }
  function toggle(box, on, first) {
    if (on === box.classList.contains('on')) return;
    box.classList.toggle('on', on);
    if (on) { back = document.activeElement; first.focus(); return; }
    var to = back && back.isConnected ? back : sel && pillOf(sel);
    if (to) to.focus({ preventScroll: true }); else document.activeElement.blur();
  }
  function toggleCmd(on) {
    if (on) { toggle(help, false); q.value = ''; search(); }
    toggle(cmd, on, q);
  }
  function pick(r) {
    toggleCmd(false);
    // いまの絞り込みで見えない作業は、見える絞り込みに替えてから選ぶ
    if (!order().some(function (x) { return x.id === r.id; })) {
      if (!shown(r)) { only.clear(); if (r.pj.off) only.add(r.project); }
      setFilter(out(r) ? 'out' : 'all');
    }
    select(r.id, { focus: true, sheet: true });
  }
  q.addEventListener('input', search);
  q.addEventListener('keydown', function (e) {
    if (e.isComposing) return;
    if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && hits.length) { at = (at + (e.key === 'ArrowDown' ? 1 : -1) + hits.length) % hits.length; drawHits(); }
    else if (e.key === 'Enter' && hits[at]) pick(hits[at]);
    else if (e.key === 'Escape') toggleCmd(false);
    else if (e.key !== 'Tab') return;
    e.preventDefault();
    e.stopPropagation();
  });
  hitList.addEventListener('click', function (e) { var it = e.target.closest('[data-hit]'); if (it) pick(hits[it.dataset.hit]); });
  cmd.addEventListener('mousedown', function (e) { if (e.target === cmd) { e.preventDefault(); toggleCmd(false); } });

  /* ===== マウス ===== */
  var hover = load('tasks-hover') !== '0';
  // キーで選んだあとは、マウスを動かすまで、マウスの下の作業を選び直さない
  var still = false;
  function setHover(on) { hover = on; $('hov').setAttribute('aria-checked', on); store('tasks-hover', on ? '1' : '0'); }
  document.addEventListener('pointermove', function (e) { if (e.movementX || e.movementY) still = false; });
  document.addEventListener('mouseover', function (e) {
    var p = hover && !still && !drag && !phone.matches && e.target.closest('.chart .pill');
    if (!p || p.dataset.id === sel) return;
    var follow = document.activeElement.classList.contains('pill');
    select(p.dataset.id);
    if (follow) p.focus({ preventScroll: true });
  });
  document.addEventListener('focusin', function (e) {
    var p = e.target.closest('.pill');
    if (p && p.dataset.id !== sel) select(p.dataset.id);
  });
  var sheetClose = function () { pane.classList.remove('on'); scrim.classList.remove('on'); };
  var CLICKS = {
    f: setFilter,
    k: toggleState,
    step: function (v) { step(Number(v)); },
    close: sheetClose,
    card: function (v) { openInbox(row(sel), v); },
    open: function () { openInbox(row(sel)); },
    chat: function (v) { put('api/chat', { number: Number(v) }).catch(function () { say('Orca でチャットを開けませんでした'); }); },
    away: function () { toggleAway(row(sel)); },
    shelve: function () { openShelve([row(sel)]); },
    shelveMany: function () { openShelve(pickedRows()); },
    awayMany: awayMany,
    copy: copyPicked,
    clear: clearPick,
    cancel: function () { shelve.close(); },
    id: function (v, e, b) {
      if (b.classList.contains('pill') && (e.shiftKey || e.metaKey || e.ctrlKey)) togglePick(v);
      else select(v, { sheet: true, focus: !b.classList.contains('pill') });
    }
  };
  document.addEventListener('click', function (e) {
    if (e.target === scrim) { sheetClose(); return; }
    if (e.target === help) { toggle(help, false); return; }
    var b = e.target.closest('button');
    var name = b && Object.keys(CLICKS).filter(function (k) { return k in b.dataset; })[0];
    if (name) CLICKS[name](b.dataset[name], e, b);
  });
  $('find').addEventListener('click', function () { toggleCmd(true); });
  $('hov').addEventListener('click', function () { setHover(!hover); });
  $('keys').addEventListener('click', function () { toggle(help, true, help.firstElementChild); });

  /* ===== キー ===== */
  var MOVES = {
    j: function () { step(1); }, k: function () { step(-1); },
    ArrowRight: function () { side(1); }, ArrowLeft: function () { side(-1); },
    ArrowDown: function () { updown(1); }, ArrowUp: function () { updown(-1); },
    Home: function () { go(order()[0]); }, End: function () { go(order().slice(-1)[0]); }
  };
  document.addEventListener('keydown', function (e) {
    if (e.isComposing || shelve.open) return;
    var mod = e.metaKey || e.ctrlKey, key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
    if (mod && !e.altKey && key === 'k') { e.preventDefault(); toggleCmd(!cmd.classList.contains('on')); return; }
    // ⌘0〜⌘9・⌘\・⌥↑・⌥↓ は、質問箱を切り替えるポータルのキー
    if (inPortal && (mod && !e.altKey && !e.shiftKey && /^[0-9\\]$/.test(key) || e.altKey && !mod && /^Arrow(Up|Down)$/.test(key))) {
      e.preventDefault();
      window.parent.postMessage({ type: 'review-inbox-portal-key', key: e.key }, location.origin);
      return;
    }
    if (mod || e.altKey || cmd.classList.contains('on')) return;
    var on = help.classList.contains('on');
    if (key === '?') toggle(help, !on, help.firstElementChild);
    else if (on) { if (key === 'Escape') toggle(help, false); else if (key !== 'Tab') return; }
    else if (key === 'Escape') { if (pane.classList.contains('on')) sheetClose(); else clearPick(); }
    else if (key === '/') toggleCmd(true);
    else if (/^[1-5]$/.test(key)) setFilter(FILTERS[key - 1][0]);
    else if (key === 'z') { if (e.shiftKey) openShelve(targets()); else if (e.repeat) return; else if (picked.size) awayMany(); else toggleAway(row(sel)); }
    else if (key === 'x') togglePick(sel);
    else if (key === 's') onlyKey();
    else if (key === 'o') { if (row(sel) && !e.repeat) toggleEye(row(sel).project); }
    else if (MOVES[key]) MOVES[key]();
    // ボタンの上の Enter は、そのボタンを押す
    else if (key === 'Enter' && !e.target.closest('a, button:not(.pill)')) openMain();
    else return;
    e.preventDefault();
  });

  var resizeTimer = 0;
  window.addEventListener('resize', function () {
    clearTimeout(resizeTimer);
    if (!window.innerWidth) return;
    if (!phone.matches) sheetClose();
    resizeTimer = setTimeout(function () { render(); tick(); }, 80);
  });
  // ポータルの左の列で、目のアイコンを押したとき
  window.addEventListener('message', function (e) {
    var d = e.data;
    if (!inPortal || e.source !== window.parent || e.origin !== location.origin || !d || d.type !== 'review-inbox-portal-eye' || !projects[d.id]) return;
    (d.only ? showOnly : toggleEye)(d.id);
  });
  // 質問箱の側で、案件の名前や色を変えたとき
  window.addEventListener('storage', function (e) { if (e.key === 'portal-looks') tick(); });

  setHover(hover);
  render();
  (function loop() { tick().then(function () { setTimeout(loop, EVERY); }); })();
})();
