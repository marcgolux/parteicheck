import sys, time
sys.argv = ['x', 'site']; sys.path.insert(0, 'srcrepo/pipeline')
import presse_import as P
pers, gem = P.lade_personen(), P.lade_gemeinden()
for u in ['https://www.wort.lu/rss', 'https://www.luxtimes.lu/rss', 'https://www.virgule.lu/rss', 'https://www.contacto.lu/rss']:
    xs = P.rss(u); time.sleep(3)
    rein = [(a, P.zuordnen(a, pers, gem)) for a in xs]
    print(u, len(xs), 'premium', sum(a['prem'] for a in xs), 'politisch', sum(1 for a, z in rein if z[0]))
    for a, z in rein:
        if z[0]: print('   ', 'PW' if a['prem'] else '  ', a['d'], a['t'][:80], z[1], z[2], z[3])
