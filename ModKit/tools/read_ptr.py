#!/usr/bin/env python3
"""Read memory from a running process module, read-only.

Usage: python read_ptr.py <process.exe> <module.dll> <rva_hex> [bytes]
"""
import ctypes
import sys
from ctypes import wintypes

sys.path.insert(0, __file__.rsplit("\\", 1)[0])
from dump_module import find_pid, find_module, k32, PROCESS_VM_READ, PROCESS_QUERY_INFORMATION


def main():
    if len(sys.argv) < 4:
        print("usage: read_ptr.py <process.exe> <module.dll> <rva_hex> [bytes]")
        raise SystemExit(2)
    process, module = sys.argv[1], sys.argv[2]
    rva = int(sys.argv[3], 16)
    count = int(sys.argv[4]) if len(sys.argv) > 4 else 16
    pid = find_pid(process)
    if not pid:
        print("process not found:", process)
        raise SystemExit(1)
    base, size = find_module(pid, module)
    if not base:
        print("module not found:", module)
        raise SystemExit(1)
    handle = k32.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, pid)
    if not handle:
        print("OpenProcess failed:", ctypes.get_last_error())
        raise SystemExit(1)
    try:
        buffer = ctypes.create_string_buffer(count)
        got = ctypes.c_size_t(0)
        ok = k32.ReadProcessMemory(ctypes.c_void_p(handle), ctypes.c_void_p(base + rva),
                                   buffer, count, ctypes.byref(got))
        if not ok:
            print("read failed:", ctypes.get_last_error())
            raise SystemExit(1)
        data = buffer.raw[:got.value]
        print("module", module, "base", hex(base), "rva", hex(rva), "=", hex(base + rva))
        print("bytes", data.hex())
        for i in range(0, len(data) - 7, 8):
            print("qword +%#x = %#x" % (i, int.from_bytes(data[i:i + 8], "little")))
    finally:
        k32.CloseHandle(ctypes.c_void_p(handle))


if __name__ == "__main__":
    main()
