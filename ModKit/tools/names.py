import re, sys, pathlib

for path in sys.argv[1:]:
    data = pathlib.Path(path).read_bytes()
    text = data.decode('latin-1')
    # ASCII strings of 4 or more printable chars
    found = set(re.findall(r'[A-Za-z_][A-Za-z0-9_<>`]{3,}', text))
    keys = [s for s in found if re.search(r'(Music|Library|Quick|Open|Show|Enter|Panel|Page|Screen)', s)]
    print('==', path, len(found))
    for s in sorted(keys):
        print(s)
