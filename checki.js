/* checki – KI-Chat von parteicheck.lu. Fragt /checki.php; Antworten werden ohne innerHTML als DOM aufgebaut
   (nur Absätze, Listen, **fett** und Links mit http(s) oder /). Vor jeder Frage löst der Browser eine kleine
   Rechenaufgabe (SHA-256 Proof-of-Work) gegen Bots. Der Verlauf liegt nur im sessionStorage dieses Tabs. */
(function () {
  'use strict';
  var lang = (document.documentElement.lang || 'lb').slice(0, 2);
  if (['lb', 'de', 'fr'].indexOf(lang) < 0) lang = 'lb';
  var S = {
    lb: {
      btn: 'Frot checki', sub: 'KI-Assistent · äntwert aus den Donnéeë vu parteicheck.lu', neu: 'Nei', zu: 'Zoumaachen',
      hallo: 'Moien, ech sinn checki! Ech sichen an de Walprogrammer, Koalitiounsaccorden, Ofstëmmungen, Rieden a parlamentaresche Froen no Äntwerten, mat Quellen. Wat wëlls de wëssen?',
      ex: ['Wéi hunn d’Parteien iwwer Cannabis ofgestëmmt?', 'Wat versprécht d’CSV beim Wunnengsbau?', 'Wéi eng Motioune goufen et zum Index?'],
      ph: 'Deng Fro …', send: 'Schécken', wait: 'checki sicht an den Donnéeën …',
      foot: 'KI kann Feeler maachen, kuck d’Quellen no. Deng Fro gëtt fir d’Äntwert un Anthropic (Claude) geschéckt; mir späicheren de Wortlaut net.', dsgvo: 'Dateschutz',
      rest: 'Nach {n} Froen haut.', cache: '', gut: 'Hëllefräich', schlecht: 'Net hëllefräich', merci: 'Merci!',
      thema: ['Wat soen d’Parteien zum Thema „{t}“?', 'Wéi hunn d’Parteien beim Thema „{t}“ ofgestëmmt?', 'Wat steet am Koalitiounsaccord zum Thema „{t}“?'],
      err: { limit_besucher: 'Du hues haut d’Limit vu Froen erreecht. Muer geet et weider.', limit_gesamt: 'checki mécht fir haut Paus, well vill Froe gestallt goufen. Muer geet et weider.', budget: 'checki mécht Paus bis Enn vum Mount. Merci fir däin Interessi!', nicht_eingerichtet: 'checki gëtt grad nach agericht. Probéier et geschwënn nees.', laenge: 'Deng Fro ass ze kuerz oder ze laang.', x: 'Dat huet net geklappt. Probéier et w.e.g. nach eng Kéier.' }
    },
    de: {
      btn: 'Frag checki', sub: 'KI-Assistent · antwortet aus den Daten von parteicheck.lu', neu: 'Neu', zu: 'Schließen',
      hallo: 'Hallo, ich bin checki! Ich suche in Wahlprogrammen, Koalitionsabkommen, Abstimmungen, Reden und parlamentarischen Fragen nach Antworten, mit Quellen. Was willst du wissen?',
      ex: ['Wie haben die Parteien zu Cannabis abgestimmt?', 'Was verspricht die CSV beim Wohnungsbau?', 'Welche Motionen gab es zum Index?'],
      ph: 'Deine Frage …', send: 'Senden', wait: 'checki sucht in den Daten …',
      foot: 'KI kann Fehler machen, prüfe die Quellen. Deine Frage wird für die Antwort an Anthropic (Claude) übermittelt; wir speichern den Wortlaut nicht.', dsgvo: 'Datenschutz',
      rest: 'Noch {n} Fragen heute.', gut: 'Hilfreich', schlecht: 'Nicht hilfreich', merci: 'Danke!',
      thema: ['Was sagen die Parteien zum Thema „{t}“?', 'Wie haben die Parteien beim Thema „{t}“ abgestimmt?', 'Was steht im Koalitionsabkommen zum Thema „{t}“?'],
      err: { limit_besucher: 'Du hast heute die Höchstzahl an Fragen erreicht. Morgen geht es weiter.', limit_gesamt: 'checki macht für heute Pause, weil sehr viele Fragen gestellt wurden. Morgen geht es weiter.', budget: 'checki macht bis Monatsende Pause. Danke für dein Interesse!', nicht_eingerichtet: 'checki wird gerade noch eingerichtet. Versuch es bald wieder.', laenge: 'Deine Frage ist zu kurz oder zu lang.', x: 'Das hat nicht geklappt. Bitte versuch es noch einmal.' }
    },
    fr: {
      btn: 'Demande à checki', sub: 'Assistant IA · répond à partir des données de parteicheck.lu', neu: 'Nouveau', zu: 'Fermer',
      hallo: 'Bonjour, je suis checki ! Je cherche des réponses dans les programmes électoraux, les accords de coalition, les votes, les discours et les questions parlementaires, avec les sources. Que veux-tu savoir ?',
      ex: ['Comment les partis ont-ils voté sur le cannabis ?', 'Que promet le CSV en matière de logement ?', 'Quelles motions y a-t-il eu sur l’index ?'],
      ph: 'Ta question …', send: 'Envoyer', wait: 'checki cherche dans les données …',
      foot: 'L’IA peut se tromper, vérifie les sources. Ta question est transmise à Anthropic (Claude) pour la réponse ; nous n’en conservons pas le texte.', dsgvo: 'Protection des données',
      rest: 'Encore {n} questions aujourd’hui.', gut: 'Utile', schlecht: 'Pas utile', merci: 'Merci !',
      thema: ['Que disent les partis sur le thème « {t} » ?', 'Comment les partis ont-ils voté sur le thème « {t} » ?', 'Que dit l’accord de coalition sur le thème « {t} » ?'],
      err: { limit_besucher: 'Tu as atteint le nombre maximal de questions pour aujourd’hui. À demain !', limit_gesamt: 'checki fait une pause pour aujourd’hui, beaucoup de questions ont été posées. À demain !', budget: 'checki fait une pause jusqu’à la fin du mois. Merci de ton intérêt !', nicht_eingerichtet: 'checki est encore en cours d’installation. Réessaie bientôt.', laenge: 'Ta question est trop courte ou trop longue.', x: 'Cela n’a pas marché. Réessaie, s’il te plaît.' }
    }
  }[lang];
  var KEY = 'checki_verlauf';
  var AVATAR = '/checki-avatar.svg';

  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

  // ---------- Oberfläche
  var btn = el('button', 'ck-btn'); btn.type = 'button'; btn.setAttribute('aria-haspopup', 'dialog');
  var bimg = el('img'); bimg.src = AVATAR; bimg.alt = ''; btn.append(bimg, el('span', '', S.btn));
  var box = el('section', 'ck'); box.hidden = true; box.setAttribute('role', 'dialog'); box.setAttribute('aria-label', 'checki');
  var head = el('div', 'ck-head'); var himg = el('img'); himg.src = AVATAR; himg.alt = '';
  var ht = el('div'); ht.append(el('b', '', 'checki'), el('small', '', S.sub));
  var bNeu = el('button', '', S.neu); bNeu.type = 'button';
  var bZu = el('button', '', '✕'); bZu.type = 'button'; bZu.setAttribute('aria-label', S.zu); bZu.title = S.zu;
  head.append(himg, ht, bNeu, bZu);
  var log = el('div', 'ck-log'); log.setAttribute('aria-live', 'polite');
  var form = el('form', 'ck-form');
  var ta = el('textarea'); ta.rows = 1; ta.maxLength = 600; ta.placeholder = S.ph; ta.setAttribute('aria-label', S.ph);
  var hp = el('input', 'ck-hp'); hp.type = 'text'; hp.name = 'web'; hp.tabIndex = -1; hp.autocomplete = 'off'; hp.setAttribute('aria-hidden', 'true');
  var bSend = el('button', '', S.send); bSend.type = 'submit';
  form.append(ta, hp, bSend);
  var foot = el('div', 'ck-foot', S.foot + ' ');
  var dl = el('a', '', S.dsgvo); dl.href = '/' + lang + '/#impressum'; foot.append(dl);
  box.append(head, log, form, foot);
  document.body.append(btn, box);

  // ---------- Antworttext sicher als DOM aufbauen
  function inline(parent, text) {
    var re = /\*\*([^*]+)\*\*|\[([^\]]+)\]\(([^)\s]+)\)/g, last = 0, m;
    while ((m = re.exec(text))) {
      if (m.index > last) parent.append(document.createTextNode(text.slice(last, m.index)));
      if (m[1] != null) parent.append(el('strong', '', m[1]));
      else if (/^https?:\/\//i.test(m[3]) || /^\/(?!\/)/.test(m[3])) {
        var a = el('a', '', m[2]); a.href = m[3];
        if (!/^\/(?!\/)|^https:\/\/(www\.)?parteicheck\.lu\//i.test(m[3])) { a.target = '_blank'; a.rel = 'noopener noreferrer'; }
        parent.append(a);
      } else parent.append(document.createTextNode(m[2]));
      last = re.lastIndex;
    }
    if (last < text.length) parent.append(document.createTextNode(text.slice(last)));
  }
  function render(text, into) {
    text.replace(/\r/g, '').split(/\n\s*\n/).forEach(function (block) {
      var lines = block.split('\n').filter(function (l) { return l.trim(); });
      if (!lines.length) return;
      var list = null;
      lines.forEach(function (l) {
        var b = /^\s*(?:[-*•]|(\d+)[.)])\s+(.*)$/.exec(l);
        if (b) {
          var tag = b[1] ? 'ol' : 'ul';
          if (!list || list.tagName.toLowerCase() !== tag) { list = el(tag); into.append(list); }
          var li = el('li'); inline(li, b[2]); list.append(li);
        } else {
          list = null;
          var last = into.lastElementChild;
          var p = last && last.tagName === 'P' && last.dataset.open ? last : null;
          if (p) p.append(el('br')); else { p = el('p'); p.dataset.open = '1'; into.append(p); }
          inline(p, l.replace(/^#+\s*/, ''));
        }
      });
      Array.prototype.forEach.call(into.querySelectorAll('p[data-open]'), function (p) { delete p.dataset.open; });
    });
  }
  function bubble(r, t) {
    var d = el('div', 'ck-m ' + (r === 'u' ? 'ck-u' : 'ck-a'));
    if (r === 'u') d.textContent = t; else render(t, d);
    log.append(d); return d;
  }
  function bewerten(d, fb) {
    if (!fb) return;
    var row = el('div', 'ck-fb');
    [['+', '👍', S.gut], ['-', '👎', S.schlecht]].forEach(function (x) {
      var b = el('button', '', x[1]); b.type = 'button'; b.title = x[2]; b.setAttribute('aria-label', x[2]);
      b.addEventListener('click', function () {
        row.textContent = S.merci;
        post({ a: 'bewertung', fb: fb, v: x[0] }).catch(function () {});
      });
      row.append(b);
    });
    d.append(row);
  }
  function info(t) { var d = el('div', 'ck-err', t); log.append(d); return d; }
  function scroll() { log.scrollTop = log.scrollHeight; }

  // ---------- Verlauf
  var verlauf = [];
  try { verlauf = JSON.parse(sessionStorage.getItem(KEY) || '[]') || []; } catch (e) { verlauf = []; }
  function save() { try { sessionStorage.setItem(KEY, JSON.stringify(verlauf.slice(-20))); } catch (e) {} }
  // Seite, auf der der Besucher gerade ist (nur Pfad und Anker, z. B. /de/#thema-wohnen), damit checki „hier“ versteht
  function seite() { return (location.pathname + location.hash).slice(0, 160); }
  function themaName() {
    var m = /^#thema-([a-z0-9-]+)$/.exec(location.hash), a = m && document.querySelector('.tchip[data-t="' + m[1] + '"]');
    return a && a.firstChild ? a.firstChild.textContent.replace(/^\d+\.\s*/, '').trim() : '';
  }
  function beispiele() {
    var t = themaName();
    if (!t) return S.ex;
    return S.thema.map(function (q) { return q.replace('{t}', t); });
  }
  function start() {
    log.textContent = '';
    bubble('a', S.hallo);
    if (!verlauf.length) {
      var ex = el('div', 'ck-ex');
      beispiele().forEach(function (q) { var b = el('button', '', q); b.type = 'button'; b.addEventListener('click', function () { ask(q); }); ex.append(b); });
      log.append(ex);
    }
    verlauf.forEach(function (m) { bubble(m.r, m.t); });
    scroll();
  }

  // ---------- Proof-of-Work (SHA-256, führende Null-Bits)
  var K = new Uint32Array([0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2]);
  var W = new Uint32Array(64);
  // erstes 32-Bit-Wort von SHA-256 eines ASCII-Texts (reicht für bis zu 32 Null-Bits)
  var BUF = new Uint8Array(256);
  function sha0(s) {
    var n = s.length, blocks = ((n + 9 + 63) >> 6), L = blocks * 64, h0 = 0x6a09e667, h1 = 0xbb67ae85, h2 = 0x3c6ef372, h3 = 0xa54ff53a, h4 = 0x510e527f, h5 = 0x9b05688c, h6 = 0x1f83d9ab, h7 = 0x5be0cd19;
    BUF.fill(0, 0, L);
    for (var q = 0; q < n; q++) BUF[q] = s.charCodeAt(q);
    BUF[n] = 0x80; BUF[L - 4] = (n >>> 21) & 255; BUF[L - 3] = (n >>> 13) & 255; BUF[L - 2] = (n >>> 5) & 255; BUF[L - 1] = (n << 3) & 255;
    for (var b = 0; b < blocks; b++) {
      for (var i = 0; i < 16; i++) { var o = b * 64 + i * 4; W[i] = (BUF[o] << 24) | (BUF[o + 1] << 16) | (BUF[o + 2] << 8) | BUF[o + 3]; }
      for (i = 16; i < 64; i++) {
        var x = W[i - 15], y = W[i - 2];
        W[i] = (((x >>> 7) | (x << 25)) ^ ((x >>> 18) | (x << 14)) ^ (x >>> 3)) + W[i - 7] + (((y >>> 17) | (y << 15)) ^ ((y >>> 19) | (y << 13)) ^ (y >>> 10)) + W[i - 16];
      }
      var a = h0, bb = h1, cc = h2, d = h3, e = h4, f = h5, g = h6, h = h7;
      for (i = 0; i < 64; i++) {
        var t1 = (h + (((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7))) + ((e & f) ^ (~e & g)) + K[i] + W[i]) | 0;
        var t2 = ((((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10))) + ((a & bb) ^ (a & cc) ^ (bb & cc))) | 0;
        h = g; g = f; f = e; e = (d + t1) | 0; d = cc; cc = bb; bb = a; a = (t1 + t2) | 0;
      }
      h0 = (h0 + a) | 0; h1 = (h1 + bb) | 0; h2 = (h2 + cc) | 0; h3 = (h3 + d) | 0; h4 = (h4 + e) | 0; h5 = (h5 + f) | 0; h6 = (h6 + g) | 0; h7 = (h7 + h) | 0;
    }
    return h0 >>> 0;
  }
  function post(body) {
    return fetch('/checki.php', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), credentials: 'omit', cache: 'no-store' })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (j) { j._status = r.status; return j; }); });
  }
  var aufgabe = null;
  function neueAufgabe() {
    aufgabe = post({ a: 'aufgabe' }).then(function (c) {
      if (!c.salt) throw new Error('aufgabe');
      return new Promise(function (res) {
        var n = 0, shift = 32 - c.bits, pre = c.salt + ':';
        (function chunk() {
          for (var k = 0; k < 30000; k++, n++) if ((sha0(pre + n) >>> shift) === 0) { c.n = String(n); return res(c); }
          setTimeout(chunk, 0);
        })();
      });
    });
    aufgabe.catch(function () { aufgabe = null; });
    return aufgabe;
  }

  // ---------- Fragen
  var busy = false;
  function ask(q) {
    q = (q || '').trim();
    if (busy || q.length < 3) return;
    busy = true; bSend.disabled = true;
    var ex = log.querySelector('.ck-ex'); if (ex) ex.remove();
    bubble('u', q); ta.value = '';
    var wait = el('div', 'ck-wait'); wait.append(el('i'), el('i'), el('i'), el('span', '', S.wait)); log.append(wait); scroll();
    var hist = verlauf.slice(-6);
    (aufgabe || neueAufgabe()).then(function (pow) {
      aufgabe = null;
      return post({ a: 'frage', q: q, lang: lang, seite: seite(), verlauf: hist, web: hp.value, pow: { salt: pow.salt, exp: pow.exp, bits: pow.bits, sig: pow.sig, n: pow.n } });
    }).then(function (r) {
      wait.remove();
      if (r.antwort) {
        bewerten(bubble('a', r.antwort), r.fb);
        verlauf.push({ r: 'u', t: q }, { r: 'a', t: r.antwort }); save();
        if (typeof r.rest === 'number' && r.rest <= 5) info(S.rest.replace('{n}', r.rest));
      } else info(S.err[r.fehler] || S.err.x);
    }).catch(function () { wait.remove(); info(S.err.x); })
      .then(function () { busy = false; bSend.disabled = false; scroll(); neueAufgabe(); });
  }
  form.addEventListener('submit', function (e) { e.preventDefault(); ask(ta.value); });
  ta.addEventListener('keydown', function (e) { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); ask(ta.value); } });
  ta.addEventListener('input', function () { ta.style.height = 'auto'; ta.style.height = Math.min(120, ta.scrollHeight) + 'px'; });

  function open() { box.hidden = false; btn.hidden = true; if (!log.childNodes.length) start(); if (!aufgabe) neueAufgabe(); ta.focus(); try { sessionStorage.setItem('checki_offen', '1'); } catch (e) {} }
  function close() { box.hidden = true; btn.hidden = false; btn.focus(); try { sessionStorage.removeItem('checki_offen'); } catch (e) {} }
  btn.addEventListener('click', open);
  bZu.addEventListener('click', close);
  bNeu.addEventListener('click', function () { verlauf = []; save(); start(); ta.focus(); });
  box.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });
  try { if (sessionStorage.getItem('checki_offen')) open(); } catch (e) {}
})();
