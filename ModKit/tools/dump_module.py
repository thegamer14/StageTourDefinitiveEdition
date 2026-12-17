#!/usr/bin/env python3
"""Dump one loaded module of a running 64-bit process, read-only.

Usage: python dump_module.py <process.exe> <module.dll> <out.bin>

The dump starts at the module base, so file offset == RVA. This is used for
AssetLoading.dll, which is packed on disk (Themida) and unpacked in memory.
"""
import ctypes
import os
import sys
from ctypes import wintypes

PROCESS_VM_READ = 0x10
PROCESS_QUERY_INFORMATION = 0x400
TH32CS_SNAPPROCESS = 0x2
TH32CS_SNAPMODULE = 0x8
TH32CS_SNAPMODULE32 = 0x10
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
k32.OpenProcess.restype = ctypes.c_void_p
k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.CloseHandle.argtypes = [ctypes.c_void_p]
k32.ReadProcessMemory.restype = wintypes.BOOL
k32.ReadProcessMemory.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                  ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]


class PROCESSENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_char * 260),
    ]


class MODULEENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("th32ModuleID", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("GlblcntUsage", wintypes.DWORD),
        ("ProccntUsage", wintypes.DWORD),
        ("modBaseAddr", ctypes.c_void_p),
        ("modBaseSize", wintypes.DWORD),
        ("hModule", ctypes.c_void_p),
        ("szModule", ctypes.c_char * 256),
        ("szExePath", ctypes.c_char * 260),
    ]


def find_pid(name):
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE:
        raise OSError("process snapshot failed")
    try:
        entry = PROCESSENTRY32()
        entry.dwSize = ctypes.sizeof(entry)
        more = k32.Process32First(ctypes.c_void_p(snap), ctypes.byref(entry))
        while more:
            if entry.szExeFile.decode(errors="replace").lower() == name.lower():
                return entry.th32ProcessID
            more = k32.Process32Next(ctypes.c_void_p(snap), ctypes.byref(entry))
    finally:
        k32.CloseHandle(ctypes.c_void_p(snap))
    return 0


def find_module(pid, name):
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid)
    if snap == INVALID_HANDLE_VALUE:
        raise OSError("module snapshot failed for pid " + str(pid))
    try:
        entry = MODULEENTRY32()
        entry.dwSize = ctypes.sizeof(entry)
        more = k32.Module32First(ctypes.c_void_p(snap), ctypes.byref(entry))
        while more:
            if entry.szModule.decode(errors="replace").lower() == name.lower():
                return entry.modBaseAddr, entry.modBaseSize
            more = k32.Module32Next(ctypes.c_void_p(snap), ctypes.byref(entry))
    finally:
        k32.CloseHandle(ctypes.c_void_p(snap))
    return None, None


def read(handle, address, size):
    buffer = ctypes.create_string_buffer(size)
    got = ctypes.c_size_t(0)
    if not k32.ReadProcessMemory(ctypes.c_void_p(handle), ctypes.c_void_p(address),
                                 buffer, size, ctypes.byref(got)):
        return None
    return buffer.raw[:got.value]


def main():
    if len(sys.argv) != 4:
        print("usage: dump_module.py <process.exe> <module.dll> <out.bin>")
        raise SystemExit(2)
    process, module, out = sys.argv[1], sys.argv[2], sys.argv[3]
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
        with open(out, "wb") as f:
            position = 0
            while position < size:
                chunk = min(0x100000, size - position)
                data = read(handle, base + position, chunk)
                if data is None:
                    data = b"\x00" * chunk
                f.write(data)
                position += chunk
        print("dump", module, "base", hex(base), "size", size, "->", out)
        with open(out, "rb") as f:
            f.seek(0x1F40)
            print("bytes at rva 0x1f40:", f.read(24).hex())
    finally:
        k32.CloseHandle(ctypes.c_void_p(handle))
    if not os.path.exists(out):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
