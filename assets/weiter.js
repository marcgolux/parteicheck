/* Weiterleitung von /seite.html auf /<sprache>/seite.html (gemerkte Sprache, sonst Lëtzebuergesch). */
(function () {
  var l = 'lb';
  try { var s = localStorage.getItem('pc_lang'); if (['lb', 'de', 'fr'].indexOf(s) >= 0) l = s; } catch (e) {}
  var p = location.pathname.replace(/^\/+/, '');
  if (!/^[a-z0-9-]*(\.html)?$/.test(p)) p = '';
  location.replace('/' + l + '/' + p + location.search + location.hash);
})();
