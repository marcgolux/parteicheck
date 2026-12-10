/* Gemeinsames Skript aller Seiten (statt Inline-Skripten, wegen Content-Security-Policy).
   1. Sprachumschalter: gewählte Sprache merken, Sprungmarke mitnehmen.
   2. Besucherzähler (siehe /z.php): ohne Cookies; zählt nicht bei Do-Not-Track/GPC
      und nicht in Browsern, in denen die interne Statistik geöffnet wurde (localStorage pc_nostat). */
(function () {
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('.langsw a[hreflang]');
    if (!a) return;
    try { localStorage.setItem('pc_lang', a.getAttribute('hreflang')); } catch (x) {}
    a.href = a.href.split('#')[0] + location.hash;
  });

  try { if (navigator.globalPrivacyControl || navigator.doNotTrack === '1' || localStorage.getItem('pc_nostat')) return; } catch (x) {}
  var last = '', first = 1;
  function s() {
    var h = location.hash.slice(1), t = /^thema-[a-z0-9-]+$/.test(h) ? h.slice(6) : '', k = location.pathname + '|' + t;
    if (k === last) return; last = k;
    var r = '';
    if (first) { first = 0; try { var u = new URL(document.referrer); if (u.host !== location.host) r = u.host; } catch (x) {} }
    var b = JSON.stringify({p: location.pathname, t: t, r: r, w: innerWidth});
    try { navigator.sendBeacon('/z.php', b); } catch (x) {}
  }
  s(); addEventListener('hashchange', s);
})();
