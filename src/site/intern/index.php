<?php
// Private Besucherstatistik für parteicheck.lu. Nur mit Passwort.
// Erster Aufruf: Passwort festlegen (wird als Hash in ../private/pc-stats/zugang.json gespeichert).
// Passwort vergessen: zugang.json im Plesk-Dateimanager löschen (Ordner private/pc-stats), dann neu festlegen.
header('X-Robots-Tag: noindex, nofollow');
header('Cache-Control: no-store');
header("Content-Security-Policy: default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'");
$DIR = dirname(__DIR__, 2) . '/private/pc-stats';
if (!is_dir($DIR)) @mkdir($DIR, 0700, true);
$AUTH = "$DIR/zugang.json";
$FAIL = "$DIR/fehlversuche.json";

session_name('pcadm');
session_set_cookie_params(['lifetime' => 0, 'path' => '/intern/', 'secure' => true, 'httponly' => true, 'samesite' => 'Strict']);
session_start();
if (empty($_SESSION['csrf'])) $_SESSION['csrf'] = bin2hex(random_bytes(16));
$e = fn($s) => htmlspecialchars((string)$s, ENT_QUOTES, 'UTF-8');
$post = $_SERVER['REQUEST_METHOD'] === 'POST';
$csrf_ok = $post && hash_equals($_SESSION['csrf'], (string)($_POST['csrf'] ?? ''));
$msg = '';

function fails($f) { $a = is_file($f) ? (json_decode(file_get_contents($f), true) ?: []) : []; return array_values(array_filter($a, fn($t) => $t > time() - 3600)); }

if ($post && $csrf_ok && ($_POST['a'] ?? '') === 'logout') { $_SESSION = []; session_destroy(); header('Location: ./'); exit; }

if (!is_file($AUTH)) {                                   // Ersteinrichtung
    if ($post && $csrf_ok && ($_POST['a'] ?? '') === 'setup') {
        $pw = (string)($_POST['pw'] ?? '');
        if (strlen($pw) < 12) $msg = 'Mindestens 12 Zeichen.';
        elseif ($pw !== (string)($_POST['pw2'] ?? '')) $msg = 'Die beiden Eingaben stimmen nicht überein.';
        else {
            $fh = @fopen($AUTH, 'x');                        // nur anlegen, nie überschreiben
            if ($fh) { fwrite($fh, json_encode(['hash' => password_hash($pw, PASSWORD_DEFAULT), 'seit' => gmdate('c')])); fclose($fh); chmod($AUTH, 0600);
                session_regenerate_id(true); $_SESSION['ok'] = 1; header('Location: ./'); exit; }
            $msg = 'Konnte nicht gespeichert werden.';
        }
    }
    page('Statistik einrichten', '<p>Noch kein Passwort festgelegt. Lege jetzt dein Passwort fest (mindestens 12 Zeichen). Danach kann niemand sonst diese Seite einrichten.</p>'
        . ($msg ? '<p class="err">' . $e($msg) . '</p>' : '')
        . '<form method="post"><input type="hidden" name="a" value="setup"><input type="hidden" name="csrf" value="' . $_SESSION['csrf'] . '">'
        . '<label>Passwort <input type="password" name="pw" autocomplete="new-password" required minlength="12"></label>'
        . '<label>Wiederholen <input type="password" name="pw2" autocomplete="new-password" required minlength="12"></label><button>Festlegen</button></form>');
}

if (empty($_SESSION['ok'])) {                            // Anmeldung
    $f = fails($FAIL);
    if (count($f) >= 10) { page('Gesperrt', '<p class="err">Zu viele Fehlversuche. In einer Stunde erneut versuchen.</p>'); }
    if ($post && $csrf_ok && ($_POST['a'] ?? '') === 'login') {
        $auth = json_decode(file_get_contents($AUTH), true);
        if (password_verify((string)($_POST['pw'] ?? ''), $auth['hash'] ?? '')) { file_put_contents($FAIL, '[]'); session_regenerate_id(true); $_SESSION['ok'] = 1; header('Location: ./'); exit; }
        $f[] = time(); file_put_contents($FAIL, json_encode($f)); sleep(1); $msg = 'Falsches Passwort.';
    }
    page('Anmelden', ($msg ? '<p class="err">' . $e($msg) . '</p>' : '')
        . '<form method="post"><input type="hidden" name="a" value="login"><input type="hidden" name="csrf" value="' . $_SESSION['csrf'] . '">'
        . '<label>Passwort <input type="password" name="pw" autocomplete="current-password" required autofocus></label><button>Anmelden</button></form>');
}

// ---------- Auswertung
$tage = in_array((int)($_GET['d'] ?? 30), [7, 30, 90, 365], true) ? (int)($_GET['d'] ?? 30) : 30;
$days = []; $sum = ['v' => 0, 'u' => 0, 'p' => [], 'l' => [], 't' => [], 'r' => [], 'd' => []];
$cache = [];
for ($i = $tage - 1; $i >= 0; $i--) {
    $day = gmdate('Y-m-d', time() - 86400 * $i); $mon = substr($day, 0, 7);
    if (!isset($cache[$mon])) { $mf = "$DIR/m-$mon.json"; $cache[$mon] = is_file($mf) ? (json_decode(file_get_contents($mf), true) ?: []) : []; }
    $d = $cache[$mon][$day] ?? null;
    $days[$day] = [$d['u'] ?? 0, $d['v'] ?? 0];
    if (!$d) continue;
    $sum['v'] += $d['v']; $sum['u'] += $d['u'];
    foreach (['p', 'l', 't', 'r', 'd'] as $k) foreach ($d[$k] ?? [] as $n => $c) $sum[$k][$n] = ($sum[$k][$n] ?? 0) + $c;
}
$max = max(array_merge([1], array_column(array_values($days), 1)));
$bars = '';
foreach ($days as $day => [$u, $v]) {
    $bars .= '<div class="bar" title="' . $e(date('d.m.Y', strtotime($day)) . ": $u Besucher, $v Aufrufe") . '"><i style="height:' . round(100 * $v / $max) . '%"></i><b style="height:' . round(100 * $u / $max) . '%"></b></div>';
}
$NAMES = ['p' => ['index.html' => 'Startseite / Themen', 'statistik.html' => 'Statistik', 'gemeinden.html' => 'Gemeinden', 'stemmcheck.html' => 'Stëmmcheck'], 'l' => ['lb' => 'Lëtzebuergesch', 'de' => 'Deutsch', 'fr' => 'Français', '?' => 'ohne Sprache (Weiterleitung)']];
$table = function ($k, $title, $col) use ($sum, $e, $NAMES) {
    $a = $sum[$k]; arsort($a); $tot = max(1, array_sum($a)); $rows = '';
    foreach (array_slice($a, 0, 25, true) as $n => $c)
        $rows .= '<tr><td>' . $e($NAMES[$k][$n] ?? $n) . '</td><td class="n">' . $c . '</td><td class="pc"><span style="width:' . round(100 * $c / $tot) . '%"></span></td></tr>';
    return '<section><h2>' . $e($title) . '</h2>' . ($rows ? '<table><tr><th></th><th class="n">' . $e($col) . '</th><th></th></tr>' . $rows . '</table>' : '<p class="muted">Noch keine Daten.</p>') . '</section>';
};
// ---------- checki (KI-Chat): Statistik ohne Wortlaut aus ../private/pc-checki/s-YYYY-MM.json
$CK = dirname(__DIR__, 2) . '/private/pc-checki';
$ck = ['n' => 0, 'c' => 0, 'e' => 0, 's' => [], 'l' => [], 't' => [], 'p' => [], 'x' => [], 'm' => [], 'b' => [], 'bs' => [], 'bt' => [], 'bm' => []]; $ckc = [];
for ($i = $tage - 1; $i >= 0; $i--) {
    $day = gmdate('Y-m-d', time() - 86400 * $i); $mon = substr($day, 0, 7);
    if (!isset($ckc[$mon])) { $f = "$CK/s-$mon.json"; $ckc[$mon] = is_file($f) ? (json_decode(file_get_contents($f), true) ?: []) : []; }
    $d = $ckc[$mon][$day] ?? null; if (!$d) continue;
    foreach (['n', 'c', 'e'] as $k) $ck[$k] += $d[$k] ?? 0;
    foreach (['s', 'l', 't', 'p', 'x'] as $k) foreach ($d[$k] ?? [] as $n => $c) $ck[$k][$n] = ($ck[$k][$n] ?? 0) + $c;
    foreach ($d['b'] ?? [] as $n => $c) $ck['b'][$n] = ($ck['b'][$n] ?? 0) + $c;
    foreach (['bs', 'bt', 'bm'] as $k) foreach ($d[$k] ?? [] as $n => $vv) foreach ($vv as $v => $c) $ck[$k][$n][$v] = ($ck[$k][$n][$v] ?? 0) + $c;
    foreach ($d['m'] ?? [] as $m => $o) { $ck['m'][$m]['n'] = ($ck['m'][$m]['n'] ?? 0) + $o['n']; $ck['m'][$m]['usd'] = ($ck['m'][$m]['usd'] ?? 0) + $o['usd']; }
}
$ckUsd = array_sum(array_column($ck['m'], 'usd'));
$ckCfg = @include dirname(__DIR__, 2) . '/private/checki-config.php';
$ckBudget = (float)((is_array($ckCfg) ? $ckCfg : [])['budget_monat_usd'] ?? 30);
$ckMon = 0.0;
foreach ((json_decode((string)@file_get_contents("$CK/s-" . gmdate('Y-m') . '.json'), true) ?: []) as $d) foreach ($d['m'] ?? [] as $o) $ckMon += $o['usd'];
$ckPct = $ckBudget > 0 ? min(100, round(100 * $ckMon / $ckBudget)) : 0;
$THEMEN = [];
foreach ((json_decode((string)@file_get_contents(dirname(__DIR__) . '/data/stammdaten.json'), true) ?: [])['themen'] ?? [] as $t) $THEMEN[$t['id']] = $t['name'];
$PN = ['piraten' => 'Piraten', 'csv' => 'CSV', 'dp' => 'DP', 'lsap' => 'LSAP', 'adr' => 'ADR', 'greng' => 'Déi Gréng', 'lenk' => 'Déi Lénk'];
$ckTab = function ($a, $title, $col, $names = []) use ($e) {
    arsort($a); $tot = max(1, array_sum($a)); $rows = '';
    foreach (array_slice($a, 0, 25, true) as $n => $c) $rows .= '<tr><td>' . $e($names[$n] ?? $n) . '</td><td class="n">' . $e($c) . '</td><td class="pc"><span style="width:' . round(100 * $c / $tot) . '%"></span></td></tr>';
    return '<section><h2>' . $e($title) . '</h2>' . ($rows ? '<table><tr><th></th><th class="n">' . $e($col) . '</th><th></th></tr>' . $rows . '</table>' : '<p class="muted">Noch keine Daten.</p>') . '</section>';
};
// Bewertungen (Daumen hoch/runter) je Gruppe: Anzahl und Anteil „hilfreich“
$ckBew = function ($a, $title, $names = []) use ($e) {
    uasort($a, fn($x, $y) => array_sum($y) <=> array_sum($x)); $rows = '';
    foreach (array_slice($a, 0, 25, true) as $n => $v) {
        $p = $v['+'] ?? 0; $m = $v['-'] ?? 0; $q = round(100 * $p / max(1, $p + $m));
        $rows .= '<tr><td>' . $e($names[$n] ?? $n) . '</td><td class="n">' . $p . ' / ' . $m . '</td><td class="pc"><span style="width:' . $q . '%"></span></td></tr>';
    }
    return '<section><h2>' . $e($title) . '</h2>' . ($rows ? '<table><tr><th></th><th class="n">👍 / 👎</th><th>hilfreich</th></tr>' . $rows . '</table>' : '<p class="muted">Noch keine Bewertungen.</p>') . '</section>';
};
$ckModelle = [];
foreach ($ck['m'] as $m => $o) $ckModelle[$m . ' · ' . number_format($o['usd'], 2, ',', '.') . ' $'] = $o['n'];
$checki = '<h2 style="margin-top:28px;font-size:18px">checki (KI-Chat)</h2>'
    . '<div class="kpi"><div><b>' . $ck['n'] . '</b>Fragen</div><div><b>' . $ck['c'] . '</b>aus Zwischenspeicher (kostenlos)</div><div><b>' . number_format($ckUsd, 2, ',', '.') . ' $</b>API-Kosten (geschätzt)</div><div><b>'
    . number_format($ck['n'] - $ck['c'] > 0 ? 100 * $ckUsd / ($ck['n'] - $ck['c']) : 0, 1, ',', '.') . ' ¢</b>je neue Frage</div></div>'
    . '<section><h2>Monatsbudget ' . gmdate('m/Y') . '</h2><p><b>' . number_format($ckMon, 2, ',', '.') . ' $</b> von ' . number_format($ckBudget, 2, ',', '.') . ' $ (' . $ckPct . ' %)'
    . ($ckPct >= 100 ? ' · <b class="err">checki pausiert bis Monatsende</b>' : ($ckPct >= 80 ? ' · <b class="err">über 80 %</b>' : '')) . '</p>'
    . '<div class="pc" style="width:100%"><span style="width:' . $ckPct . '%;height:14px;' . ($ckPct >= 80 ? 'background:#b00020' : 'background:var(--l)') . '"></span></div>'
    . '<p class="muted">Budget und Warn-Mail in private/checki-config.php (budget_monat_usd, warn_mail). Geschätzt aus Token-Zahlen; zusätzlich ein hartes Limit in der Anthropic-Konsole setzen.</p></section>'
    . '<div class="grid">' . $ckTab($ck['t'], 'Themen der Fragen', 'Fragen', $THEMEN + ['(ohne)' => 'ohne festes Thema']) . $ckTab($ck['p'], 'Genannte Parteien', 'Fragen', $PN)
    . $ckTab($ck['s'], 'Schwierigkeit (Modellwahl)', 'Fragen', ['einfach' => 'einfach (Haiku)', 'mittel' => 'mittel (Sonnet)', 'komplex' => 'komplex (Opus)', 'abseits' => 'ohne Politikbezug'])
    . $ckTab($ck['l'], 'Sprache der Seite', 'Fragen', $NAMES['l']) . $ckTab($ckModelle, 'Modellaufrufe und Kosten', 'Aufrufe')
    . $ckTab($ck['x'], 'Abgelehnt', 'Anfragen', ['besucherlimit' => 'Tageslimit je Besucher', 'tageslimit' => 'Tageslimit gesamt', 'budget' => 'Monatsbudget erreicht']) . '</div>'
    . '<h2 style="margin-top:20px;font-size:16px">Bewertungen der Antworten: ' . ($ck['b']['+'] ?? 0) . ' 👍 · ' . ($ck['b']['-'] ?? 0) . ' 👎</h2>'
    . '<div class="grid">' . $ckBew($ck['bt'], 'nach Thema', $THEMEN + ['(ohne)' => 'ohne festes Thema'])
    . $ckBew($ck['bs'], 'nach Schwierigkeit', ['einfach' => 'einfach (Haiku)', 'mittel' => 'mittel (Sonnet)', 'komplex' => 'komplex (Opus)', 'abseits' => 'ohne Politikbezug'])
    . $ckBew($ck['bm'], 'nach Modell', ['?' => 'aus Zwischenspeicher']) . '</div>'
    . '<p class="muted">Gespeichert werden nur Zählungen (Thema, Partei, Schwierigkeit, Sprache, Token, Bewertungen), nie der Wortlaut der Fragen. Kosten sind aus den Token-Zahlen geschätzt; maßgeblich ist die Abrechnung in der Anthropic-Konsole.' . ($ck['e'] ? ' Fehlgeschlagene Antworten: ' . $ck['e'] . '.' : '') . '</p>';
$sel = implode(' ', array_map(fn($t) => $t === $tage ? "<b>$t Tage</b>" : "<a href=\"?d=$t\">$t Tage</a>", [7, 30, 90, 365]));
$today = $days[gmdate('Y-m-d')] ?? [0, 0];
page('Besucherstatistik', '<p class="sel">' . $sel . '</p>'
    . '<div class="kpi"><div><b>' . $sum['u'] . '</b>Besucher</div><div><b>' . $sum['v'] . '</b>Aufrufe</div><div><b>' . round($sum['u'] / $tage, 1) . '</b>Besucher pro Tag</div><div><b>' . $today[0] . '</b>Besucher heute</div></div>'
    . '<section><h2>Verlauf</h2><div class="bars">' . $bars . '</div><p class="muted"><span class="lg v"></span> Aufrufe <span class="lg u"></span> Besucher · ' . $e(date('d.m.', strtotime(array_key_first($days)))) . ' bis heute (UTC)</p></section>'
    . '<div class="grid">' . $table('p', 'Seiten', 'Aufrufe') . $table('t', 'Themen', 'Aufrufe') . $table('l', 'Sprache', 'Besucher') . $table('r', 'Herkunft (verlinkende Seiten)', 'Besucher') . $table('d', 'Gerät', 'Besucher') . '</div>'
    . $checki
    . '<p class="muted">Besucher = verschiedene Besucher pro Tag, über mehrere Tage aufsummiert (wer an 3 Tagen kommt, zählt 3-mal). Ohne Cookies, ohne gespeicherte IP-Adressen. Besucher mit „Do Not Track“/GPC und manchen Werbeblockern werden nicht gezählt. Deine eigenen Besuche von diesem Browser aus werden ab jetzt nicht mitgezählt.</p>'
    . '<form method="post"><input type="hidden" name="a" value="logout"><input type="hidden" name="csrf" value="' . $_SESSION['csrf'] . '"><button class="lo">Abmelden</button></form>'
    . "<script>try{localStorage.setItem('pc_nostat','1')}catch(e){}</script>");

function page($title, $body) {
    echo '<!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>' . htmlspecialchars($title) . ' · Parteicheck intern</title><style>
:root{--l:#482a7a;--b:#ece6f5}body{margin:0;font:15px/1.45 system-ui,sans-serif;color:#1d1530;background:#faf8fd}header{background:var(--l);color:#fff;padding:14px 20px}header a{color:#fff}h1{margin:0;font-size:20px}main{max-width:1100px;margin:0 auto;padding:16px 20px}
h2{font-size:15px;margin:0 0 8px;color:var(--l)}section{background:#fff;border:1px solid var(--b);border-radius:8px;padding:12px 14px;margin:0 0 14px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:0 14px}
.kpi{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:0 0 14px}.kpi div{background:#fff;border:1px solid var(--b);border-radius:8px;padding:10px 14px;color:#665c78}.kpi b{display:block;font-size:28px;color:var(--l)}
.bars{display:flex;align-items:flex-end;gap:2px;height:160px}.bar{flex:1;height:100%;position:relative}.bar i,.bar b{position:absolute;bottom:0;left:0;right:0;border-radius:2px 2px 0 0}.bar i{background:#cdbfe4}.bar b{background:var(--l);left:20%;right:20%}
.lg{display:inline-block;width:10px;height:10px;border-radius:2px;vertical-align:-1px}.lg.v{background:#cdbfe4}.lg.u{background:var(--l)}
table{width:100%;border-collapse:collapse}td,th{padding:3px 4px;border-top:1px solid #f1edf7;text-align:left;font-weight:normal}th{color:#665c78;font-size:12px;border:0}.n{text-align:right;width:60px;font-variant-numeric:tabular-nums}.pc{width:35%}.pc span{display:block;height:8px;background:#cdbfe4;border-radius:4px}
.muted{color:#665c78;font-size:13px}.err{color:#b00020}.sel a,.sel b{margin-right:12px}label{display:block;margin:10px 0}input{display:block;margin-top:4px;padding:8px;font:inherit;width:min(320px,100%)}button{padding:8px 16px;font:inherit;background:var(--l);color:#fff;border:0;border-radius:6px;cursor:pointer}.lo{background:#fff;color:var(--l);border:1px solid var(--l)}
</style></head><body><header><h1>Parteicheck · ' . htmlspecialchars($title) . '</h1></header><main>' . $body . '</main></body></html>';
    exit;
}
