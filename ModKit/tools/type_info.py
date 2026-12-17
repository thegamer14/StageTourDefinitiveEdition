import sys
import dnfile

want = sys.argv[2]
pe = dnfile.dnPE(sys.argv[1])
for t in pe.net.mdtables.TypeDef:
    if t is None or str(t.TypeName) != want:
        continue
    print("type", t.TypeName, "ns", t.TypeNamespace)
    fl = t.FieldList
    if fl:
        print("fields:")
        for f in fl:
            if f.row is not None:
                print("  ", f.row.Name)
    ml = t.MethodList
    if ml:
        print("methods:")
        for m in ml:
            if m.row is not None:
                print("  ", m.row.Name)
