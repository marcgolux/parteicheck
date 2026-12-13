import re, urllib.request
UA = "Mozilla/5.0 (compatible; parteicheck-presserevue/1.0; +https://parteicheck.lu)"
t = urllib.request.urlopen(urllib.request.Request("https://www.wort.lu/rss", headers={"User-Agent": UA}), timeout=30).read().decode()
print(t[:600]); items = re.findall(r"<item>.*?</item>", t, re.S)
for it in items[:3]: print("----\n", re.sub(r"<content:encoded>.*?</content:encoded>", "<content:encoded>[…%d]</content:encoded>", it, flags=re.S)[:1500])
print("tags", sorted(set(re.findall(r"<([a-zA-Z:]+)[ >]", "".join(items)))))
print("categories", sorted(set(re.findall(r"<category[^>]*>(.*?)</category>", t)))[:40])
print("premium-ish", len(re.findall(r"premium|abo|paywall|plus", t, re.I)))
