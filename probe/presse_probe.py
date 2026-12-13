import re, sys, json, urllib.request, urllib.parse, ssl
UA = "Mozilla/5.0 (compatible; parteicheck-presse/1.0; +https://parteicheck.lu)"
SITES = ["www.rtl.lu","today.rtl.lu","www.wort.lu","www.luxtimes.lu","www.contacto.lu","www.tageblatt.lu","www.lequotidien.lu","www.reporter.lu","www.journal.lu","www.lessentiel.lu","www.virgule.lu","paperjam.lu","delano.lu","www.100komma7.lu","www.radio100komma7.lu","www.woxx.lu","www.land.lu","www.zeitung.lu","www.forum.lu","www.eldoradio.lu","www.lequotidien.lu","luxtoday.lu","www.chronicle.lu","www.luxprivat.lu","www.gouvernement.lu","www.ara.lu","www.revue.lu","www.telecran.lu","www.gazeta.lu","www.radiolatina.lu","www.bigfm.lu","www.lux-post.lu","www.mywort.lu","www.moien.lu","www.luxemburger-wort.lu","www.piraten.lu","www.zlv.lu","www.eldo.lu","www.gemengen.lu","www.luxemburger-wort.lu","news24.lu","www.news24.lu","journal24.lu","www.journal24.lu","jornal24.lu","www.jornal24.lu"]
PATHS = ["/rss","/feed","/rss.xml","/feed.xml","/rss/","/feed/","/atom.xml","/rss/all","/de/rss","/fr/rss","/lb/rss","/rss/fr","/rss/de","/rss.xml?lang=de","/rss/headlines","/rss/politik","/rss/politique","/sitemap.xml","/news-sitemap.xml","/sitemap_news.xml"]
def get(url, n=200000):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            return r.status, r.headers.get("content-type",""), r.geturl(), r.read(n).decode("utf-8","replace")
    except urllib.error.HTTPError as e:
        return e.code, "", url, ""
    except Exception as e:
        return 0, str(e)[:80], url, ""
out = {}
def probe(h):
    base = "https://" + h
    d = {}
    s, ct, fin, body = get(base + "/robots.txt", 60000)
    d["robots_status"] = s
    d["robots"] = body[:4000] if s == 200 else ""
    s, ct, fin, home = get(base + "/", 400000)
    d["home"] = [s, fin]
    links = re.findall(r'<link[^>]+(?:rss|atom)\+xml[^>]*>', home, re.I)
    d["alt_links"] = [re.search(r'href=["\']([^"\']+)', l).group(1) for l in links if re.search(r'href=["\']([^"\']+)', l)][:15]
    d["home_feed_hrefs"] = sorted(set(re.findall(r'href=["\']([^"\']*(?:rss|feed)[^"\']*)["\']', home, re.I)))[:30]
    d["paywall_hints"] = sorted(set(m.lower() for m in re.findall(r'(paywall|abonn\w*|premium|piano|isAccessibleForFree["\s:]+\w+|subscribe|plus\+?)', home, re.I)))[:15]
    feeds = {}
    for p in PATHS + [urllib.parse.urljoin(base+"/", x) for x in d["alt_links"]]:
        u = p if p.startswith("http") else base + p
        s, ct, fin, body = get(u, 300000)
        if s == 200 and re.search(r'<(rss|feed|urlset|sitemapindex)\b', body[:3000]):
            items = re.findall(r'<(?:item|entry|url)\b', body)
            titles = re.findall(r'<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>', body)[1:4]
            dates = re.findall(r'<(?:pubDate|updated|lastmod|news:publication_date)>(.*?)<', body)[:2]
            desc = re.findall(r'<(?:description|summary)>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</(?:description|summary)>', body, re.S)[1:2]
            feeds[u] = {"final": fin, "n": len(items), "titles": titles, "dates": dates, "desc_len": [len(x) for x in desc], "desc": [x[:200] for x in desc]}
    d["feeds"] = feeds
    out[h] = d
    print(h, d["robots_status"], d["home"][0], len(feeds), file=sys.stderr, flush=True)
    json.dump(out, open(sys.argv[1], "w"), ensure_ascii=False, indent=1)
from concurrent.futures import ThreadPoolExecutor
import threading
_l = threading.Lock()
def safe(h):
    try: probe(h)
    except Exception as e: print(h, "FEHLER", e, file=sys.stderr)
with ThreadPoolExecutor(12) as ex: list(ex.map(safe, dict.fromkeys(SITES)))
json.dump(out, open(sys.argv[1], "w"), ensure_ascii=False, indent=1)
