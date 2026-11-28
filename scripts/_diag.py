import urllib.request,urllib.error,time
U="https://dlr-web-daten1.aspdienste.de/cgi-bin/wetter.min5.pl?c=9&sid=23&t=1,2,6,9,7,8&hh=24"
variants={
 "curl-like":{"User-Agent":"Mozilla/5.0 (wetter-berghausen probe)"},
 "ua-compatible":{"User-Agent":"Mozilla/5.0 (compatible; wetter-berghausen/1.0; +https://github.com/schuhmi2/wetter-berghausen)"},
 "ua-plus-accept":{"User-Agent":"Mozilla/5.0 (wetter-berghausen)","Accept":"text/html,application/xhtml+xml","Accept-Language":"de"},
 "ua-plus-referer":{"User-Agent":"Mozilla/5.0 (wetter-berghausen)","Referer":"https://www.wetter.rlp.de/"},
}
for k,h in variants.items():
    try:
        with urllib.request.urlopen(urllib.request.Request(U,headers=h),timeout=30) as r: print(k,r.status,len(r.read()))
    except urllib.error.HTTPError as e: print(k,e.code,e.read()[:200])
    time.sleep(3)
