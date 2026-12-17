"""Find ASCII names in the IL2CPP global-metadata.dat."""
import re
import sys

path = sys.argv[1]
needle = sys.argv[2].lower() if len(sys.argv) > 2 else ''
data = open(path, 'rb').read()
print('metadata size', len(data), 'header', data[:8].hex(' '))
for m in re.finditer(rb'[\x20-\x7e]{3,80}', data):
    text = m.group().decode('latin1')
    if needle in text.lower():
        print('%08x %s' % (m.start(), text))
