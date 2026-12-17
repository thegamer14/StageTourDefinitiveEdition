"""Disassemble a function in GameAssembly.dll by RVA.

Usage: python disasm.py <rva_hex> [count]
"""

import sys
import pefile
from capstone import *


def main():
    rva = int(sys.argv[1], 16)
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 500

    pe = pefile.PE("GameAssembly.dll", fast_load=True)
    off = pe.get_offset_from_rva(rva)
    data = pe.__data__
    code = data[off:off + count * 15]

    md = Cs(CS_ARCH_X86, CS_MODE_64)
    n = 0
    for ins in md.disasm(code, rva):
        line = f"{ins.address:08x}  {ins.mnemonic:8s} {ins.op_str}"
        print(line)
        n += 1
        if n >= count:
            break


if __name__ == "__main__":
    main()
