import json, time, urllib.request, urllib.parse, os
UA = "parteicheck-bot/1.0 (https://parteicheck.lu)"
os.makedirs("out", exist_ok=True)
pages = {"fr": ["Gouvernement Juncker-Asselborn I", "Gouvernement Juncker-Asselborn II", "Gouvernement Bettel I", "Gouvernement Bettel II", "Gouvernement Frieden"],
         "de": ["Regierung Juncker-Asselborn I", "Regierung Juncker-Asselborn II", "Regierung Bettel I", "Regierung Bettel II", "Regierung Frieden"]}
for lang, ps in pages.items():
    for p in ps:
        u = f"https://{lang}.wikipedia.org/w/api.php?" + urllib.parse.urlencode({"action": "parse", "page": p, "prop": "wikitext", "format": "json", "redirects": 1})
        try:
            d = json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=30))
            t = d["parse"]["wikitext"]["*"]
            open(f"out/{lang}_{p.replace(' ', '_')}.wiki", "w").write(t); print(lang, p, len(t))
        except Exception as e:
            print(lang, p, "ERR", e)
        time.sleep(1)
