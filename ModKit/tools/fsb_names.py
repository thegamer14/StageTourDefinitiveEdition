import struct, sys

p = sys.argv[1] if len(sys.argv) > 1 else "../../Mods/dump/nf_bank.fsb"
b = open(p, "rb").read()
print("file", p, "size", len(b))
print("magic", b[:4])
ver, nsub, hdr, namelen, datalen = struct.unpack_from("<IIIII", b, 4)
print("version", ver, "subsongs", nsub, "header", hdr, "namelen", namelen, "datalen", datalen)
o = 60 + hdr
end = o + namelen
names = []
while o < end:
    n = b.index(0, o)
    names.append(b[o:n].decode("utf-8", "replace"))
    o = n + 1
for i, n in enumerate(names):
    print(i, repr(n))
