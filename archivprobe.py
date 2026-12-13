import re, sys, time, gzip, urllib.request, xml.etree.ElementTree as ET
from collections import Counter
UA = "Mozilla/5.0 (compatible; parteicheck-presserevue/1.0; +https://parteicheck.lu)"
SITES = ["https://www.rtl.lu","https://today.rtl.lu","https://www.tageblatt.lu","https://www.lessentiel.lu",
 "https://www.reporter.lu","https://land.lu","https://www.woxx.lu","https://www.100komma7.lu","https://journal.lu",
 "https://journal24.lu","https://luxtoday.lu","https://www.chd.lu","https://gouvernement.lu"]
def get(u, cap=60_000_000):
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=40)
        b = r.read(cap)
        if u.endswith(".gz") or b[:2] == b"\x1f\x8b": b = gzip.decompress(b)
        return r.status, b
    except Exception as e:
        return str(e)[:80], b""
def locs(b):
    try: root = ET.fromstring(b)
    except Exception as e: return None, []
    tag = root.tag.split("}")[-1]
    out = []
    for el in root:
        loc = lm = None
        for c in el.iter():
            t = c.tag.split("}")[-1]
            if t == "loc" and loc is None: loc = (c.text or "").strip()
            if t in ("lastmod", "publication_date") and lm is None: lm = (c.text or "").strip()
        if loc: out.append((loc, lm))
    return tag, out
def yr(loc, lm):
    m = re.search(r"(19|20)\d\d", lm or "") or re.search(r"/((?:19|20)\d\d)[/-]", loc) or re.search(r"(19|20)\d\d", loc)
    return m.group(0)[:4] if m else "?"
for s in SITES:
    print("=" * 70, "\n#", s, flush=True)
    st, b = get(s + "/robots.txt")
    txt = b.decode("utf-8", "replace")
    print("robots", st, len(txt))
    for l in txt.splitlines():
        if re.match(r"\s*(sitemap|crawl-delay|disallow:\s*/\s*$|user-agent:\s*\*)", l, re.I): print("  ", l.strip()[:150])
    sms = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", txt) or [s + "/sitemap.xml", s + "/sitemap_index.xml"]
    seen = 0
    for sm in sms[:6]:
        time.sleep(2)
        st, b = get(sm); tag, L = locs(b)
        print(" SM", sm, st, tag, len(L))
        if tag == "sitemapindex":
            for loc, lm in L[:4] + L[-4:]: print("    ", loc, lm)
            ys = Counter(yr(l, m) for l, m in L); print("    child-years", sorted(ys.items()))
            # sample oldest-looking child
            cand = sorted(L, key=lambda x: (x[1] or "9999", x[0]))[:1] + [L[-1]] if L else []
            for loc, lm in cand[:2]:
                if seen >= 4: break
                seen += 1; time.sleep(3)
                st2, b2 = get(loc); t2, L2 = locs(b2)
                print("   child", loc, st2, t2, len(L2))
                for x in L2[:3]: print("      ", x)
                print("      years", sorted(Counter(yr(l, m) for l, m in L2).items())[:12])
        elif L:
            for x in L[:3]: print("    ", x)
            print("    years", sorted(Counter(yr(l, m) for l, m in L).items())[:15])
