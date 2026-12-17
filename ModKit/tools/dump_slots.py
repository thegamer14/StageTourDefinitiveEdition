#!/usr/bin/env python3
"""Read the Themida export slots and dump the code they point to.

Usage: python dump_slots.py [process.exe] [module.dll]

The packed AssetLoading.dll exports are `jmp qword ptr [rip+disp]` stubs. The
slot values at 0x17F340000 / 0x17F350000 (Decrypt / DecryptFresh) point to
the real unpacked code. This script reads them and dumps 256 KB there, with
the absolute address in the file name, so Ghidra can import the region.
"""
import ctypes
import os
import sys
import time
from ctypes import wintypes

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dump_module import find_pid, find_module, k32, PROCESS_VM_READ, PROCESS_QUERY_INFORMATION

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT = os.path.join(ROOT, "Mods", "dump")


def read(handle, address, size):
    buffer = ctypes.create_string_buffer(size)
    got = ctypes.c_size_t(0)
    ok = k32.ReadProcessMemory(ctypes.c_void_p(handle), ctypes.c_void_p(address),
                               buffer, size, ctypes.byref(got))
    if not ok:
        return None
    return buffer.raw[:got.value]


def qword(handle, address):
    data = read(handle, address, 8)
    if data is None or len(data) < 8:
        return None
    return int.from_bytes(data, "little")


def dump_at(handle, address, name, size=0x40000):
    data = read(handle, address, size)
    if data is None:
        print("unreadable", hex(address), name)
        return None
    path = os.path.join(OUT, "slot_%s_%x.bin" % (name, address))
    with open(path, "wb") as f:
        f.write(data)
    print("dumped", hex(address), len(data), "->", path)
    return path


def main():
    process = sys.argv[1] if len(sys.argv) > 1 else "StageTour.exe"
    module = sys.argv[2] if len(sys.argv) > 2 else "AssetLoading.dll"
    pid = find_pid(process)
    if not pid:
        print("process not found:", process)
        raise SystemExit(1)
    base, size = find_module(pid, module)
    if not base:
        print("module not found:", module)
        raise SystemExit(1)
    print("pid", pid, "module", module, "base", hex(base), "size", hex(size))
    handle = k32.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, pid)
    if not handle:
        print("OpenProcess failed:", ctypes.get_last_error())
        raise SystemExit(1)
    try:
        for rva, name in ((0x1480, "Decrypt"), (0x1610, "DecryptFresh"), (0x1F40, "Init")):
            data = read(handle, base + rva, 24)
            print(name, "at", hex(base + rva), "bytes", data.hex() if data else "unreadable")
        # Fixed Themida slots seen in the loaded image.
        for slot, name in ((0x17F340000, "Decrypt_slot"), (0x17F350000, "DecryptFresh_slot")):
            target = qword(handle, slot)
            print(name, "slot", hex(slot), "->", hex(target) if target else "unreadable")
            if target:
                dump_at(handle, target, name)
        # Also dump the module's packed region if it is readable.
        dump_at(handle, base + 0x1000, "module_text", 0x40000)
    finally:
        k32.CloseHandle(ctypes.c_void_p(handle))
    print("done")
    raise SystemExit(0)


if __name__ == "__main__":
    main()
