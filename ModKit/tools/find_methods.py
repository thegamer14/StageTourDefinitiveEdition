import sys
import dnfile

wanted = set(sys.argv[2:])
pe = dnfile.dnPE(sys.argv[1])
types = pe.net.mdtables.TypeDef
for t in types:
    if t is None:
        continue
    methods = getattr(t, 'MethodList', None)
    if not methods:
        continue
    names = []
    for m in methods:
        if m.row is None:
            continue
        names.append(str(m.row.Name))
    hits = [n for n in names if n in wanted]
    if hits:
        ns = t.TypeNamespace or ''
        print(t.TypeName, '|', ns, '|', ', '.join(sorted(set(hits))))
