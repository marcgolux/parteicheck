<?php
// Besucherzähler für parteicheck.lu: ohne Cookies, ohne gespeicherte IP-Adressen.
// Speichert nur Tagessummen (Aufrufe, Seiten, Themen, Sprachen, Herkunftsseiten, Geräteart).
// Tagesbesucher werden über einen Hash aus IP + Browserkennung + täglich neuem Zufallssalz gezählt;
// Salz und Hashliste werden am Folgetag gelöscht, damit sind Besucher nicht über Tage hinweg wiedererkennbar.
// Daten liegen außerhalb des Webordners in ../private/pc-stats (nicht im Repo, nicht öffentlich).
header('Cache-Control: no-store');
header('X-Robots-Tag: noindex');
http_response_code(204);
if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') exit;
$origin = $_SERVER['HTTP_ORIGIN'] ?? '';
if ($origin !== '' && !preg_match('#^https?://(www\.)?parteicheck\.lu$#', $origin)) exit;
$ua = substr($_SERVER['HTTP_USER_AGENT'] ?? '', 0, 400);
if ($ua === '' || preg_match('/bot|crawl|spider|slurp|headless|lighthouse|preview|monitor|curl|wget|python|scrapy|phantom/i', $ua)) exit;
$in = json_decode(substr(file_get_contents('php://input', false, null, 0, 2000), 0, 2000), true);
if (!is_array($in)) exit;

$path = (string)($in['p'] ?? '');
if (preg_match('#^/(lb|de|fr)/([a-z0-9-]+\.html)?$#', $path, $m)) { $lang = $m[1]; $page = ($m[2] ?? '') ?: 'index.html'; }
elseif (preg_match('#^/([a-z0-9-]+\.html)?$#', $path, $m)) { $lang = '?'; $page = ($m[1] ?? '') ?: 'index.html'; }
else exit;
$topic = (string)($in['t'] ?? '');
if (!preg_match('/^[a-z0-9-]{1,40}$/', $topic)) $topic = '';
$ref = strtolower((string)($in['r'] ?? ''));
$ref = preg_replace('/^www\./', '', $ref);
if (!preg_match('/^[a-z0-9.-]{1,80}$/', $ref) || substr($ref, -14) === 'parteicheck.lu') $ref = '';
$w = (int)($in['w'] ?? 0);
$dev = $w <= 0 ? '?' : ($w < 768 ? 'Handy' : ($w < 1100 ? 'Tablet' : 'Computer'));

$dir = dirname(__DIR__) . '/private/pc-stats';
if (!is_dir($dir) && !@mkdir($dir, 0700, true)) exit;
$lock = @fopen("$dir/.lock", 'c');
if (!$lock || !flock($lock, LOCK_EX)) exit;

$day = gmdate('Y-m-d');
$saltf = "$dir/salt-$day";
if (!is_file($saltf)) {
    foreach (glob("$dir/{salt,seen}-*", GLOB_BRACE) ?: [] as $old) @unlink($old);
    file_put_contents($saltf, bin2hex(random_bytes(32)));
}
$h = substr(hash_hmac('sha256', ($_SERVER['REMOTE_ADDR'] ?? '') . '|' . $ua, file_get_contents($saltf)), 0, 16);
$seenf = "$dir/seen-$day";
$seen = is_file($seenf) ? file_get_contents($seenf) : '';
$neu = strpos($seen, $h) === false;
if ($neu) file_put_contents($seenf, "$h\n", FILE_APPEND);

$mf = "$dir/m-" . substr($day, 0, 7) . '.json';
$all = is_file($mf) ? (json_decode(file_get_contents($mf), true) ?: []) : [];
$d = $all[$day] ?? ['v' => 0, 'u' => 0, 'p' => [], 'l' => [], 't' => [], 'r' => [], 'd' => []];
$inc = function (array &$a, string $k) { if ($k === '') return; if (!isset($a[$k]) && count($a) >= 300) $k = '(andere)'; $a[$k] = ($a[$k] ?? 0) + 1; };
$d['v']++;
if ($neu) { $d['u']++; $inc($d['l'], $lang); $inc($d['d'], $dev); $inc($d['r'], $ref); }
$inc($d['p'], $page);
$inc($d['t'], $topic);
$all[$day] = $d;
file_put_contents("$mf.tmp", json_encode($all, JSON_UNESCAPED_UNICODE));
rename("$mf.tmp", $mf);
flock($lock, LOCK_UN);
