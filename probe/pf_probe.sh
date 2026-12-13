set -x
O=probe/out; mkdir -p $O/pdf $O/txt
UA="parteicheck.lu (nicht-kommerziell; Quellenangabe)"
curl -sS -A "$UA" https://www.chd.lu/robots.txt > $O/robots.txt
for p in fr/financement-partis-politiques en/funding-political-parties de/parteienfinanzierung fr/financement-des-partis-politiques; do
  curl -sS -L -A "$UA" -o "$O/$(echo $p|tr / _).html" -w "$p %{http_code} %{url_effective}\n" "https://www.chd.lu/$p" >> $O/pages.txt
done
cat $O/*.html | grep -oiE 'href="[^"]+\.pdf[^"]*"' | sed 's/href="//;s/"$//' | sort -u > $O/links.txt
wc -l $O/links.txt
while read -r u; do
  case "$u" in http*) ;; *) u="https://www.chd.lu$u";; esac
  f=$(basename "$u" | sed 's/%20/_/g;s/[^A-Za-z0-9._-]/_/g')
  curl -sS -L -A "$UA" -o "$O/pdf/$f" "$u" && pdftotext -layout "$O/pdf/$f" "$O/txt/$f.txt"
  echo "$f $(pdfinfo "$O/pdf/$f" 2>/dev/null | grep Pages) $(wc -c < "$O/txt/$f.txt")" >> $O/inventar.txt
  sleep 1
done < $O/links.txt
rm -rf $O/pdf
