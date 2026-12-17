import re, sys, os

pat = re.compile(rb'[\x20-\x7e]{4,}')
keys = [k.lower() for k in sys.argv[2:]]
data = open(sys.argv[1], 'rb').read()
seen = set()
for m in pat.finditer(data):
    s = m.group().decode('ascii', 'ignore')
    low = s.lower()
    if any(k in low for k in keys) and s not in seen:
        seen.add(s)
        print(s)
