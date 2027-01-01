// 案件の頭文字と色。左の列（portal.js）と「全案件」の表（tasks.js）で同じものを使う。
// 質問箱のページは、設定で案件の名前・頭文字・色を変えられる。変えた値はそのページのブラウザにだけ残るので、
// ページがポータルの中で開いたときに送ってくる値を覚えておく。まだ開いていないページは、名前から作る
window.PortalLooks = (function () {
  'use strict';
  var KEY = 'portal-looks';
  function all() { try { return JSON.parse(localStorage.getItem(KEY) || '{}') || {}; } catch (e) { return {}; } }

  // 質問箱のページの review-hub.js と同じ決め方で、名前から頭文字と色を作る
  function initialsOf(name) {
    return Array.from(name.replace(/[\s　\-_.・:：/]+/g, '')).slice(0, 2).join('').toUpperCase() || '?';
  }
  function colorOf(name) {
    var x = 0x811c9dc5;
    Array.from(name).forEach(function (c) { x = Math.imul(x ^ c.codePointAt(0), 0x01000193) >>> 0; });
    var h = x % 360, s = 0.55, l = 0.42;
    var f = function (n) {
      var k = (n + h / 30) % 12;
      var v = l - s * Math.min(l, 1 - l) * Math.max(-1, Math.min(k - 3, 9 - k, 1));
      return ('0' + Math.round(v * 255).toString(16)).slice(-2);
    };
    return '#' + f(0) + f(8) + f(4);
  }

  return {
    // p は id と name のあるページ
    of: function (p) { return all()[p.id] || { name: p.name, initials: initialsOf(p.name), color: colorOf(p.name) }; },
    // 変わったら true
    remember: function (id, d) {
      if (typeof d.name !== 'string' || typeof d.initials !== 'string' || !/^#[0-9a-f]{6}$/i.test(d.color || '')) return false;
      var kept = all(), old = kept[id];
      var l = { name: d.name.slice(0, 80), initials: d.initials.slice(0, 2), color: d.color };
      if (old && old.name === l.name && old.initials === l.initials && old.color === l.color) return false;
      kept[id] = l;
      try { localStorage.setItem(KEY, JSON.stringify(kept)); } catch (e) { /* 残せなくても動く */ }
      return true;
    }
  };
})();
