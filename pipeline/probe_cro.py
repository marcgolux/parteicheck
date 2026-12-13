"""Probe: lädt die Comptes rendus (CRO_<n>_2023-2028_Internet.pdf) von chd.lu/sites/default/files und speichert den Text.
Nur für den Aufbau des Stëmmcheck-Fragenpools; Branch wird danach gelöscht."""
import gzip, os, subprocess, sys, time, urllib.request
OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True)
UA = {'User-Agent': 'Mozilla/5.0 (parteicheck.lu; Stemmcheck-Quellen)'}
months = ['2023-12'] + [f'{y}-{m:02d}' for y in (2024, 2025, 2026) for m in range(1, 13)]
def try_get(u):
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=20) as r: return r.read()
    except Exception: return None
start_m = 0
T0 = time.time(); LOG = open(f'{OUT}/log.txt', 'a')
for n in range(12, 75):
    if os.path.exists(f'{OUT}/CRO_{n:02d}.txt.gz'): continue
    if time.time() - T0 > 1800: print('Zeitbudget erreicht', file=LOG); break
    got = None
    est = round((n - 1) * 0.55) if n < 23 else 14 + round((n - 23) * 0.47)
    order = sorted(range(max(0, est - 4), min(len(months), est + 5)), key=lambda i: abs(i - est))
    for i in order:
        for name in ((f'cro_{n:02d}_2023-2028.pdf',) if n >= 23 else ()) + (f'CRO_{n:02d}_2023-2028_Internet.pdf', f'CRO_{n:02d}_2023-2028_internet.pdf', f'CRO_{n}_2023-2028_Internet.pdf', f'cro_{n:02d}_2023-2028.pdf'):
            u = f'https://www.chd.lu/sites/default/files/{months[i]}/{name}'
            b = try_get(u)
            if b and b[:4] == b'%PDF': got = (u, b, i); break
        if got: break
    if not got: print('nicht gefunden', n, months[start_m], file=LOG, flush=True); continue
    u, b, start_m = got; start_m = max(0, start_m - 1)
    open('/tmp/c.pdf', 'wb').write(b)
    subprocess.run(['pdftotext', '/tmp/c.pdf', '/tmp/c.txt'], check=False)
    t = open('/tmp/c.txt', encoding='utf-8', errors='replace').read()
    with gzip.open(f'{OUT}/CRO_{n:02d}.txt.gz', 'wt', encoding='utf-8') as f: f.write(u + '\n' + t)
    print(n, u, len(t), file=LOG, flush=True); time.sleep(1)
