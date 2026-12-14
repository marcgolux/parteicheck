import re, time, gzip, urllib.request
UA = "Mozilla/5.0 (compatible; parteicheck-presserevue/1.0; +https://parteicheck.lu)"
def get(u):
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=30); b = r.read(30_000_000)
        if b[:2] == b"\x1f\x8b": b = gzip.decompress(b)
        return r.status, b.decode("utf-8", "replace")
    except Exception as e: return str(e)[:80], ""
for u in ["https://www.reporter.lu/robots.txt", "https://www.reporter.lu/sitemap_index.xml", "https://www.reporter.lu/sitemap.xml", "https://www.reporter.lu/wp-sitemap.xml",
          "https://www.chd.lu/sitemap.xml?page=1", "https://www.chd.lu/sitemap.xml?page=3", "https://www.chd.lu/sitemap.xml?page=6"]:
    st, t = get(u); locs = re.findall(r"<loc>\s*([^<]+?)\s*</loc>", t); lms = re.findall(r"<lastmod>([^<]+)</lastmod>", t)
    print("=====", u, st, len(t), "locs", len(locs))
    if "robots" in u: print(t[:1500])
    for l in locs[:5] + locs[-3:]: print("   ", l)
    if locs: print("   actu:", sum('/actualite' in l or '/news' in l for l in locs), [l for l in locs if 'actualit' in l][:5])
    time.sleep(3)
