import re, time, gzip, urllib.request
UA = "Mozilla/5.0 (compatible; parteicheck-presserevue/1.0; +https://parteicheck.lu)"
def get(u, cap=20_000_000):
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=30)
        b = r.read(cap)
        if b[:2] == b"\x1f\x8b": b = gzip.decompress(b)
        return r.status, b.decode("utf-8", "replace")
    except Exception as e:
        return str(e)[:80], ""
for s in ["https://www.wort.lu", "https://www.luxtimes.lu", "https://www.virgule.lu", "https://www.contacto.lu"]:
    print("=====", s)
    st, t = get(s + "/robots.txt"); print("robots", st)
    for l in t.splitlines():
        if re.match(r"\s*(sitemap|crawl-delay)", l, re.I): print("  ", l.strip())
    time.sleep(2)
    st, h = get(s + "/"); print("home", st, len(h))
    for m in sorted(set(re.findall(r'<link[^>]+type="application/(?:rss|atom)\+xml"[^>]*>', h)))[:10]: print("  feedlink", m[:200])
    for m in sorted(set(re.findall(r'href="([^"]*(?:rss|feed)[^"]*)"', h, re.I)))[:15]: print("  href", m)
    for p in ["/rss", "/feed", "/rss.xml", "/feed.xml", "/rss/home", "/rss/luxembourg", "/rss/politique", "/sitemap.xml", "/sitemaps/news.xml", "/sitemap-news.xml", "/news-sitemap.xml"]:
        time.sleep(2)
        st, t = get(s + p)
        items = len(re.findall(r"<item|<entry|<url>|<sitemap>", t))
        print(f"  {p:22} {st} items={items} {t[:120]!r}" if st == 200 else f"  {p:22} {st}")
