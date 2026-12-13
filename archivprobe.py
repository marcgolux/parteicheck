import re, time, gzip, urllib.request
UA = "Mozilla/5.0 (compatible; parteicheck-presserevue/1.0; +https://parteicheck.lu)"
def get(u, cap=60_000_000):
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=40)
        b = r.read(cap)
        if b[:2] == b"\x1f\x8b": b = gzip.decompress(b)
        return r.status, b.decode("utf-8", "replace")
    except Exception as e:
        return str(e)[:80], ""
for u in ["https://www.tageblatt.lu/robots.txt", "https://www.lessentiel.lu/robots.txt", "https://www.100komma7.lu/robots.txt", "https://www.chd.lu/robots.txt", "https://www.reporter.lu/robots.txt"]:
    st, t = get(u); print("=====", u, st); print(t[:4000]); time.sleep(2)
for u in ["https://www.reporter.lu/sitemap_index.xml", "https://www.reporter.lu/sitemap.xml", "https://www.chd.lu/sitemap.xml",
          "https://www.rtl.lu/sitemap-201312.xml", "https://www.rtl.lu/sitemap-200911.xml", "https://www.tageblatt.lu/Sitemap_Archiv_2018_12.xml.gz",
          "https://www.tageblatt.lu/Sitemap_Archiv_2024_3.xml.gz", "https://www.lessentiel.lu/sitemaps/fr/articles-2019.xml", "https://land.lu/post-sitemap10.xml",
          "https://www.woxx.lu/wp-sitemap-posts-post-1.xml", "https://luxtoday.lu/sitemaps/news/sitemap.xml"]:
    time.sleep(3)
    st, t = get(u)
    locs = re.findall(r"<loc>\s*([^<]+?)\s*</loc>", t)
    lms = re.findall(r"<lastmod>\s*([^<]+?)\s*</lastmod>", t)
    print("=====", u, st, "locs", len(locs), "lastmods", len(lms), "titles", len(re.findall(r"<(?:news|image):title", t)))
    print("  tags:", sorted(set(re.findall(r"<([a-z]+:?[a-z]+)[ >]", t)))[:20])
    for i in (0, 1, len(locs)//2, len(locs)-1):
        if 0 <= i < len(locs): print("  ", locs[i], lms[i] if i < len(lms) else "")
    if len(lms) > 5: print("  lastmod range", min(lms), max(lms))
    m = re.search(r"<url>.*?</url>", t, re.S)
    if m: print("  first:", m.group(0)[:700].replace("\n", " "))
