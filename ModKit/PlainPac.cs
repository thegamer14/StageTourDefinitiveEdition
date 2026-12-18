using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Threading;
using BepInEx;
using BepInEx.Logging;
using RebirthClient.Common.Song;

namespace StageTourModKit
{
    public static class PlainPac
    {
        public const string HostId = "tut_D_B_1-Single_Pads";
        public const int ManifestLength = 0;
        public static readonly string CopyPath = Path.Combine(Paths.GameRootPath, "Mods", "songs_plain.pac");
        public static bool Ready;
        public static bool Used;

        private static readonly ManualLogSource Log = BepInEx.Logging.Logger.CreateLogSource("plainpac");
        private static IntPtr _block;
        private static IntPtr _freshBlock;
        private static IntPtr _readBlock;
        public static long ReadArmedFlag => _readBlock == IntPtr.Zero ? 0 : Marshal.ReadInt64(_readBlock, 2272);
        public static long ReadHits => _readBlock == IntPtr.Zero ? 0 : Marshal.ReadInt64(_readBlock, 2240);
        public static long ReadBytes => _readBlock == IntPtr.Zero ? 0 : Marshal.ReadInt64(_readBlock, 2248);
        public static long ReadCalls => _readBlock == IntPtr.Zero ? 0 : Marshal.ReadInt64(_readBlock, 2256);
        public static long ReadLastLen => _readBlock == IntPtr.Zero ? 0 : Marshal.ReadInt64(_readBlock, 2264);

        public static long HookCalls => _block == IntPtr.Zero ? 0 : Marshal.ReadInt64(_block, 1024);
        public static long HookMatches => _block == IntPtr.Zero ? 0 : Marshal.ReadInt64(_block, 1032);
        public static long FreshCalls => _freshBlock == IntPtr.Zero ? 0 : Marshal.ReadInt64(_freshBlock, 1040);
        public static long FreshBanks => _freshBlock == IntPtr.Zero ? 0 : Marshal.ReadInt64(_freshBlock, 2112);
        public static long FreshLastPosition => _freshBlock == IntPtr.Zero ? 0 : Marshal.ReadInt64(_freshBlock, 2120);
        public static long FreshLastLength => _freshBlock == IntPtr.Zero ? 0 : Marshal.ReadInt64(_freshBlock, 2128);
        public static long FreshPositionHits => _freshBlock == IntPtr.Zero ? 0 : Marshal.ReadInt64(_freshBlock, 2136);
        public static long FreshHitPosition => _freshBlock == IntPtr.Zero ? 0 : Marshal.ReadInt64(_freshBlock, 2152);
        public static long FreshHitLength => _freshBlock == IntPtr.Zero ? 0 : Marshal.ReadInt64(_freshBlock, 2160);
        public static long FreshArmedHits => _freshBlock == IntPtr.Zero ? 0 : Marshal.ReadInt64(_freshBlock, 2176);
        public static long FreshChartHits => _freshBlock == IntPtr.Zero ? 0 : Marshal.ReadInt64(_freshBlock, 2184);
        public static long FreshLengthHits => _freshBlock == IntPtr.Zero ? 0 : Marshal.ReadInt64(_freshBlock, 2192);
        public static long FreshExactHits => _freshBlock == IntPtr.Zero ? 0 : Marshal.ReadInt64(_freshBlock, 2200);

        public static long DecryptCalls => _block == IntPtr.Zero ? 0 : Marshal.ReadInt64(_block, 1080);
        public static long DecryptChartHits => _block == IntPtr.Zero ? 0 : Marshal.ReadInt64(_block, 1048);
        public static long DecryptBankHits => _block == IntPtr.Zero ? 0 : Marshal.ReadInt64(_block, 1056);
        public static long DecryptBankLenHits => _block == IntPtr.Zero ? 0 : Marshal.ReadInt64(_block, 1064);
        public static long DecryptLastLength => _block == IntPtr.Zero ? 0 : Marshal.ReadInt64(_block, 1072);

        public static readonly long BankPosition = CustomSongData.AudioPosition;
        public const long ChartPosition = 3032719360L;

        public static void SetBankArmed(bool armed)
        {
            if (_freshBlock == IntPtr.Zero) return;
            Marshal.WriteInt64(_freshBlock, 2168, armed ? 1 : 0);
        }

        public static void SetReadArmed(bool armed)
        {
            if (_readBlock == IntPtr.Zero) return;
            Marshal.WriteInt64(_readBlock, 2272, armed ? 1 : 0);
        }

        [DllImport("ucrtbase.dll", SetLastError = false)]
        private static extern IntPtr calloc(UIntPtr count, UIntPtr size);

        private static readonly byte[] Prologue =
        {
            0x55, 0x57, 0x56, 0x53, 0x48, 0x81, 0xEC, 0xA8, 0x00, 0x00, 0x00,
            0x48, 0x89, 0xCB, 0x89, 0xD6, 0x4C, 0x89, 0xC7, 0x4C, 0x89, 0xC9
        };

        [DllImport("kernel32.dll", CharSet = CharSet.Ansi, SetLastError = true)]
        private static extern IntPtr GetModuleHandle(string name);

        [DllImport("kernel32.dll", CharSet = CharSet.Ansi, SetLastError = true)]
        private static extern IntPtr GetProcAddress(IntPtr module, string name);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr VirtualAlloc(IntPtr address, IntPtr size, uint type, uint protect);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool VirtualProtect(IntPtr address, IntPtr size, uint protect, out uint old);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool FlushInstructionCache(IntPtr process, IntPtr address, IntPtr size);

        public static void Prepare()
        {
            try
            {
                if (!File.Exists(CopyPath))
                {
                    Log.LogInfo("package copy not found: " + CopyPath);
                    return;
                }
                var pick = Path.Combine(Paths.GameRootPath, "Mods", "pac_name.txt");
                if (!File.Exists(pick) || File.ReadAllText(pick).Trim() != "songs_plain.pac")
                {
                    Log.LogInfo("plain package is not active; decrypt hook is off");
                    return;
                }
                var chart = ReadHash(CustomSongData.StsgPath);
                var bank = Convert.FromHexString("73E016154D895D96ACA2D12FA9E72C5F");
                if (chart == null || bank == null)
                {
                    Log.LogWarning("song files are not ready");
                    return;
                }
                if (!Install(chart, bank, CustomSongData.BankLength)) return;
                Ready = true;
                Log.LogInfo("decrypt pass-through ready for The Search");
            }
            catch (Exception ex) { Log.LogWarning("prepare failed: " + ex); }
        }

        private static byte[] ReadHash(string path)
        {
            if (!File.Exists(path)) return null;
            using var md5 = MD5.Create();
            using var stream = File.OpenRead(path);
            return md5.ComputeHash(stream);
        }

        private static bool Install(byte[] chart, byte[] bank, int bankLength)
        {
            var module = GetModuleHandle("AssetLoading.dll");
            if (module == IntPtr.Zero)
            {
                Log.LogWarning("AssetLoading.dll is not loaded");
                return false;
            }
            var target = GetProcAddress(module, "Decrypt");
            if (target == IntPtr.Zero)
            {
                Log.LogWarning("Decrypt export not found");
                return false;
            }
            Log.LogInfo("Decrypt prologue " + Bytes(target, 48));
            var fresh = GetProcAddress(module, "DecryptFresh");
            if (fresh != IntPtr.Zero) Log.LogInfo("DecryptFresh at 0x" + fresh.ToInt64().ToString("x") +
                                                   " prologue " + Bytes(fresh, 48));

            var block = VirtualAlloc(IntPtr.Zero, (IntPtr)4096, 0x3000, 0x40);
            if (block == IntPtr.Zero)
            {
                Log.LogWarning("hook memory failed");
                return false;
            }
            _block = block;

            var code = BuildBlock(chart, bank, bankLength, block.ToInt64(), target.ToInt64());
            Marshal.Copy(code, 0, block, code.Length);
            FlushInstructionCache(GetModuleHandle(null), block, (IntPtr)code.Length);

            var patch = new byte[22];
            patch[0] = 0x48;
            patch[1] = 0xB8;
            BitConverter.GetBytes((ulong)block.ToInt64()).CopyTo(patch, 2);
            patch[10] = 0xFF;
            patch[11] = 0xE0;
            for (var i = 12; i < patch.Length; i++) patch[i] = 0x90;

            if (!VirtualProtect(target, (IntPtr)patch.Length, 0x40, out var old))
            {
                Log.LogWarning("code page is not writable");
                return false;
            }
            Marshal.Copy(patch, 0, target, patch.Length);
            VirtualProtect(target, (IntPtr)patch.Length, old, out _);
            FlushInstructionCache(GetModuleHandle(null), target, (IntPtr)patch.Length);
            Log.LogInfo("Decrypt hook at 0x" + target.ToInt64().ToString("x") +
                        " block 0x" + block.ToInt64().ToString("x") + " len " + code.Length +
                        " chart " + Convert.ToHexString(chart) + " bank " + Convert.ToHexString(bank));
            InstallFresh(module);
            return true;
        }

        private static void InstallFresh(IntPtr module)
        {
            try
            {
                var target = GetProcAddress(module, "DecryptFresh");
                if (target == IntPtr.Zero) { Log.LogWarning("DecryptFresh export not found"); return; }
                if (!File.Exists(CustomSongData.BankPath)) { Log.LogWarning("bank file missing for fresh hook"); return; }
                var bankData = File.ReadAllBytes(CustomSongData.BankPath);
                var chartFile = File.ReadAllBytes(CustomSongData.StsgPath);
                if (chartFile.Length < 4 || chartFile[0] != (byte)'S') { Log.LogWarning("chart file missing for fresh hook"); return; }
                var chartData = chartFile;
                var chartPtr = calloc((UIntPtr)1, (UIntPtr)chartData.Length);
                if (chartPtr == IntPtr.Zero) { Log.LogWarning("chart buffer allocation failed"); return; }
                Marshal.Copy(chartData, 0, chartPtr, chartData.Length);
                var bankPtr = calloc((UIntPtr)1, (UIntPtr)bankData.Length);
                if (bankPtr == IntPtr.Zero) { Log.LogWarning("bank buffer allocation failed"); return; }
                Marshal.Copy(bankData, 0, bankPtr, bankData.Length);

                var block = VirtualAlloc(IntPtr.Zero, (IntPtr)4096, 0x3000, 0x40);
                if (block == IntPtr.Zero) { Log.LogWarning("fresh hook memory failed"); return; }

                var saved = new byte[21];
                Marshal.Copy(target, saved, 0, saved.Length);
                var code = new List<byte>();
                void B(params byte[] b) => code.AddRange(b);
                void Mov10(long v) { B(0x49, 0xBA); code.AddRange(BitConverter.GetBytes((ulong)v)); }
                var bankLen = bankData.Length;
                var body = target.ToInt64() + saved.Length;

                void Inc(long offset) { Mov10(block.ToInt64() + offset); B(0x49, 0xFF, 0x02); }
                void StoreRdx(long offset) { Mov10(block.ToInt64() + offset); B(0x49, 0x89, 0x12); }
                void StoreR8(long offset)
                {
                    Mov10(block.ToInt64() + offset);
                    B(0x44, 0x89, 0xC0);
                    B(0x49, 0x89, 0x02);
                }
                Inc(1040);
                StoreRdx(2120);
                StoreR8(2128);

                B(0x81, 0xFA); code.AddRange(BitConverter.GetBytes(unchecked((int)ChartPosition)));
                B(0x75, 0); var jneChart = code.Count - 1;
                Inc(2184);
                B(0xE9); var jmpChartReturn = code.Count; B(0, 0, 0, 0);
                var chartDone = code.Count;
                code[jneChart] = (byte)(sbyte)(chartDone - (jneChart + 1));

                Mov10(block.ToInt64() + 2168); B(0x49, 0x83, 0x3A, 0x00);
                B(0x0F, 0x84); var jeDisarmed = code.Count; B(0, 0, 0, 0);
                Inc(2176);

                B(0x81, 0xFA); code.AddRange(BitConverter.GetBytes(unchecked((int)BankPosition)));
                B(0x0F, 0x84); var jePos = code.Count; B(0, 0, 0, 0);

                B(0x89, 0xD0);
                B(0x2D); code.AddRange(BitConverter.GetBytes(unchecked((int)BankPosition)));
                B(0x3D); code.AddRange(BitConverter.GetBytes(bankLen));
                B(0x0F, 0x83); var jaeLen = code.Count; B(0, 0, 0, 0);
                Inc(2136);
                B(0x49, 0x89, 0xD3);
                Mov10(BankPosition);
                B(0x4D, 0x29, 0xD3);
                B(0xE9); var jmpReturn = code.Count; B(0, 0, 0, 0);

                var lengthAt = code.Count;
                B(0x41, 0x81, 0xF8); code.AddRange(BitConverter.GetBytes(bankLen - 16));
                B(0x0F, 0x82); var jbNormal = code.Count; B(0, 0, 0, 0);
                B(0x41, 0x81, 0xF8); code.AddRange(BitConverter.GetBytes(bankLen + 16));
                B(0x0F, 0x87); var jaNormal = code.Count; B(0, 0, 0, 0);
                Inc(2192);
                B(0x45, 0x31, 0xDB);

                var returnAt = code.Count;
                Inc(2112);
                Mov10(block.ToInt64() + 2144); B(0x49, 0xC7, 0x02, 1, 0, 0, 0);
                StoreRdx(2152);
                StoreR8(2160);
                Mov10(block.ToInt64() + 2168); B(0x49, 0xC7, 0x02, 0, 0, 0, 0);

                B(0x41, 0xBA); code.AddRange(BitConverter.GetBytes(bankLen));
                B(0x45, 0x29, 0xDA);
                B(0x45, 0x85, 0xC0);
                B(0x74, 0x07);
                B(0x45, 0x39, 0xD0);
                B(0x45, 0x0F, 0x42, 0xD0);
                B(0x4D, 0x85, 0xC9);
                B(0x74, 0x03);
                B(0x45, 0x89, 0x11);
                Mov10(block.ToInt64() + 2104); B(0x49, 0x8B, 0x02);
                B(0x4C, 0x01, 0xD8);
                B(0xC3);

                var posAt = code.Count;
                Inc(2200);
                B(0x45, 0x31, 0xDB);
                B(0xE9); var jmpReturn2 = code.Count; B(0, 0, 0, 0);

                var chartAt = code.Count;
                Inc(2208);
                B(0x53, 0x57);
                B(0x48, 0x83, 0xEC, 0x28);
                B(0x4C, 0x89, 0xCB);
                B(0xB9, 1, 0, 0, 0);
                B(0xBA); code.AddRange(BitConverter.GetBytes(chartData.Length));
                Mov10(block.ToInt64() + 2224); B(0x49, 0x8B, 0x02);
                B(0xFF, 0xD0);
                B(0x48, 0x85, 0xC0);
                B(0x74, 0); var jzAlloc = code.Count - 1;
                B(0x48, 0x89, 0xC7);
                B(0x48, 0x89, 0xF9);
                Mov10(block.ToInt64() + 2216); B(0x49, 0x8B, 0x12);
                B(0x41, 0xB8); code.AddRange(BitConverter.GetBytes(chartData.Length));
                Mov10(block.ToInt64() + 2232); B(0x49, 0x8B, 0x02);
                B(0xFF, 0xD0);
                B(0x48, 0x89, 0xF8);
                B(0x48, 0x85, 0xDB);
                B(0x74, 0); var jzNoLen = code.Count - 1;
                B(0xC7, 0x03); code.AddRange(BitConverter.GetBytes(chartData.Length));
                var chartDoneAt = code.Count;
                code[jzNoLen] = (byte)(sbyte)(chartDoneAt - (jzNoLen + 1));
                B(0x48, 0x83, 0xC4, 0x28);
                B(0x5F, 0x5B);
                B(0xC3);
                var allocFailAt = code.Count;
                code[jzAlloc] = (byte)(sbyte)(allocFailAt - (jzAlloc + 1));
                B(0x31, 0xC0);
                B(0x48, 0x85, 0xDB);
                B(0x74, 0); var jzNoLenFail = code.Count - 1;
                B(0xC7, 0x03, 0, 0, 0, 0);
                var allocFailDone = code.Count;
                code[jzNoLenFail] = (byte)(sbyte)(allocFailDone - (jzNoLenFail + 1));
                B(0x48, 0x83, 0xC4, 0x28);
                B(0x5F, 0x5B);
                B(0xC3);

                var normal = code.Count;
                code.AddRange(saved);
                Mov10(body); B(0x41, 0xFF, 0xE2);

                void SetJump(int at, int dest)
                {
                    var bytes = BitConverter.GetBytes(dest - (at + 4));
                    for (var i = 0; i < 4; i++) code[at + i] = bytes[i];
                }
                SetJump(jbNormal, normal);
                SetJump(jaNormal, normal);
                SetJump(jmpReturn, returnAt);
                SetJump(jmpReturn2, returnAt);
                SetJump(jaeLen, lengthAt);
                SetJump(jmpChartReturn, chartAt);
                SetJump(jeDisarmed, normal);
                var jeBytes = BitConverter.GetBytes(posAt - (jePos + 4));
                for (var i = 0; i < 4; i++) code[jePos + i] = jeBytes[i];
                while (code.Count < 1024) code.Add(0x90);

                var ucrt = GetModuleHandle("ucrtbase.dll");
                var callocAddr = ucrt == IntPtr.Zero ? IntPtr.Zero : GetProcAddress(ucrt, "calloc");
                var rtlMove = GetProcAddress(GetModuleHandle("ntdll.dll"), "RtlMoveMemory");
                if (callocAddr == IntPtr.Zero || rtlMove == IntPtr.Zero)
                {
                    Log.LogWarning("fresh alloc helpers missing: calloc=" + callocAddr.ToInt64().ToString("x") +
                                   " copy=" + rtlMove.ToInt64().ToString("x"));
                    return;
                }
                Marshal.Copy(code.ToArray(), 0, block, code.Count);
                Marshal.WriteInt64(block, 2104, bankPtr.ToInt64());
                Marshal.WriteInt64(block, 2216, chartPtr.ToInt64());
                Marshal.WriteInt64(block, 2224, callocAddr.ToInt64());
                Marshal.WriteInt64(block, 2232, rtlMove.ToInt64());
                FlushInstructionCache(GetModuleHandle(null), block, (IntPtr)code.Count);

                var patch = new byte[saved.Length];
                patch[0] = 0x48; patch[1] = 0xB8;
                BitConverter.GetBytes((ulong)block.ToInt64()).CopyTo(patch, 2);
                patch[10] = 0xFF; patch[11] = 0xE0;
                for (var i = 12; i < patch.Length; i++) patch[i] = 0x90;
                if (!VirtualProtect(target, (IntPtr)patch.Length, 0x40, out var old)) return;
                Marshal.Copy(patch, 0, target, patch.Length);
                VirtualProtect(target, (IntPtr)patch.Length, old, out _);
                FlushInstructionCache(GetModuleHandle(null), target, (IntPtr)patch.Length);
                _freshBlock = block;
                SetBankArmed(true);
                Log.LogInfo("DecryptFresh hook at 0x" + target.ToInt64().ToString("x") +
                            " chart " + chartData.Length + " at " + ChartPosition +
                            " bank " + bankLen + " at host " + BankPosition + " ptr 0x" +
                            bankPtr.ToInt64().ToString("x") + " head " + Convert.ToHexString(bankData, 0, 4));
                InstallReadHook(module, bankPtr, bankLen);
                StartFreshWatch();
            }
            catch (Exception ex) { Log.LogWarning("fresh hook failed: " + ex.Message); }
        }

        private static void InstallReadHook(IntPtr module, IntPtr bankPtr, int bankLen)
        {
            try
            {
                var target = GetProcAddress(module, "ReadReencryption");
                if (target == IntPtr.Zero) { Log.LogWarning("ReadReencryption export not found"); return; }
                var saved = new byte[15];
                Marshal.Copy(target, saved, 0, saved.Length);
                var expected = "41554154555756534881EC88000000";
                if (Convert.ToHexString(saved) != expected)
                {
                    Log.LogWarning("ReadReencryption prologue changed: " + Convert.ToHexString(saved));
                    return;
                }
                var block = VirtualAlloc(IntPtr.Zero, (IntPtr)4096, 0x3000, 0x40);
                if (block == IntPtr.Zero) { Log.LogWarning("read hook memory failed"); return; }
                var code = new List<byte>();
                void B(params byte[] b) => code.AddRange(b);
                void Mov10(long v) { B(0x49, 0xBA); code.AddRange(BitConverter.GetBytes((ulong)v)); }
                void Rel32(int at, int dest)
                {
                    var bytes = BitConverter.GetBytes(dest - (at + 4));
                    for (var i = 0; i < 4; i++) code[at + i] = bytes[i];
                }

                Mov10(block.ToInt64() + 2264);
                B(0x8B, 0x41, 0x08);
                B(0x49, 0x89, 0x02);
                Mov10(block.ToInt64() + 2256);
                B(0x49, 0xFF, 0x02);

                Mov10(block.ToInt64() + 2272);
                B(0x49, 0x83, 0x3A, 0x00);
                B(0x0F, 0x84, 0, 0, 0, 0);
                var jeUnarmed = code.Count - 4;

                B(0x3D); code.AddRange(BitConverter.GetBytes(bankLen - 16));
                B(0x0F, 0x84, 0, 0, 0, 0);
                var jeCustom = code.Count - 4;

                var normalAt = code.Count;
                code.AddRange(saved);
                Mov10(target.ToInt64() + saved.Length);
                B(0x41, 0xFF, 0xE2);

                var customAt = code.Count;
                Rel32(jeUnarmed, normalAt);
                Rel32(jeCustom, customAt);
                B(0x41, 0x54, 0x41, 0x55);
                B(0x48, 0x83, 0xEC, 0x28);
                B(0x49, 0x89, 0xD4);
                B(0x44, 0x8B, 0x12);
                B(0x41, 0x81, 0xFA);
                code.AddRange(BitConverter.GetBytes(bankLen));
                B(0x0F, 0x83, 0, 0, 0, 0);
                var jaeZero = code.Count - 4;
                B(0x41, 0xBB);
                code.AddRange(BitConverter.GetBytes(bankLen));
                B(0x45, 0x29, 0xD3);
                B(0x45, 0x89, 0xCD);
                B(0x45, 0x39, 0xDD);
                B(0x45, 0x0F, 0x47, 0xEB);
                B(0x45, 0x85, 0xED);
                B(0x0F, 0x84, 0, 0, 0, 0);
                var jzZero = code.Count - 4;

                B(0x45, 0x8B, 0x1C, 0x24);
                Mov10(block.ToInt64() + 2104);
                B(0x49, 0x8B, 0x02);
                B(0x4C, 0x01, 0xD8);
                B(0x48, 0x89, 0xC2);
                B(0x4C, 0x89, 0xC1);
                B(0x45, 0x89, 0xE8);
                Mov10(block.ToInt64() + 2232);
                B(0x49, 0x8B, 0x02);
                B(0xFF, 0xD0);

                Mov10(block.ToInt64() + 2240);
                B(0x49, 0xFF, 0x02);
                Mov10(block.ToInt64() + 2248);
                B(0x4D, 0x01, 0x2A);
                B(0x45, 0x01, 0x2C, 0x24);
                B(0x44, 0x89, 0xE8);
                B(0x48, 0x83, 0xC4, 0x28);
                B(0x41, 0x5D, 0x41, 0x5C);
                B(0xC3);

                var zeroAt = code.Count;
                Rel32(jaeZero, zeroAt);
                Rel32(jzZero, zeroAt);
                B(0x31, 0xC0);
                B(0x48, 0x83, 0xC4, 0x28);
                B(0x41, 0x5D, 0x41, 0x5C);
                B(0xC3);

                while (code.Count < 512) code.Add(0x90);
                var rtlMove = GetProcAddress(GetModuleHandle("ntdll.dll"), "RtlMoveMemory");
                if (rtlMove == IntPtr.Zero) { Log.LogWarning("read hook copy helper missing"); return; }
                Marshal.Copy(code.ToArray(), 0, block, code.Count);
                Marshal.WriteInt64(block, 2104, bankPtr.ToInt64());
                Marshal.WriteInt64(block, 2232, rtlMove.ToInt64());
                Marshal.WriteInt64(block, 2272, 1);
                FlushInstructionCache(GetModuleHandle(null), block, (IntPtr)code.Count);

                var patch = new byte[15];
                patch[0] = 0x48; patch[1] = 0xB8;
                BitConverter.GetBytes((ulong)block.ToInt64()).CopyTo(patch, 2);
                patch[10] = 0xFF; patch[11] = 0xE0;
                for (var i = 12; i < patch.Length; i++) patch[i] = 0x90;
                if (!VirtualProtect(target, (IntPtr)patch.Length, 0x40, out var old)) { Log.LogWarning("read hook protect failed"); return; }
                Marshal.Copy(patch, 0, target, patch.Length);
                VirtualProtect(target, (IntPtr)patch.Length, old, out _);
                FlushInstructionCache(GetModuleHandle(null), target, (IntPtr)patch.Length);
                _readBlock = block;
                Log.LogInfo("ReadReencryption hook at 0x" + target.ToInt64().ToString("x") +
                            " block 0x" + block.ToInt64().ToString("x") + " bankPtr 0x" + bankPtr.ToInt64().ToString("x") +
                            " len " + bankLen);
            }
            catch (Exception ex) { Log.LogWarning("read hook failed: " + ex.Message); }
        }

        private static Timer _freshWatch;
        private static string _watchedFresh = "";

        private static void StartFreshWatch()
        {
            _freshWatch = new Timer(FreshWatchTick, null, 1000, 1000);
        }

        private static void FreshWatchTick(object state)
        {
            try
            {
                var calls = FreshCalls;
                var hits = FreshBanks;
                var pos = FreshLastPosition;
                var len = FreshLastLength;
                var chart = FreshChartHits;
                var exact = FreshExactHits;
                var lenHits = FreshLengthHits;
                var dCalls = DecryptCalls;
                var dChart = DecryptChartHits;
                var dBank = DecryptBankHits;
                var dBytes = DecryptBankLenHits;
                var dLast = DecryptLastLength;
                var now = calls + ":" + hits + ":" + pos + ":" + len + ":" + chart + ":" + exact + ":" +
                          lenHits + ":" + dCalls + ":" + dChart + ":" + dBank + ":" + dBytes + ":" + dLast +
                          ":" + ReadCalls + ":" + ReadHits + ":" + ReadBytes + ":" + ReadLastLen + ":" + ReadArmedFlag;
                if (now == _watchedFresh) return;
                _watchedFresh = now;
                Log.LogInfo("fresh watch: calls=" + calls + " hits=" + hits + " poshits=" + FreshPositionHits +
                            " exact=" + exact + " lenhits=" + lenHits + " chart=" + chart +
                            " armed=" + FreshArmedHits + " lastPos=" + pos + " lastLen=" + len +
                            " hitPos=" + FreshHitPosition + " hitLen=" + FreshHitLength +
                            " | decrypt: calls=" + dCalls + " matches=" + HookMatches +
                            " chart=" + dChart + " bank=" + dBank + " banklen=" + dBytes +
                            " lastLen=" + dLast + " | reenc: calls=" + ReadCalls + " hits=" + ReadHits +
                            " bytes=" + ReadBytes + " lastLen=" + ReadLastLen + " armed=" + ReadArmedFlag);
            }
            catch { }
        }

        private static string Bytes(IntPtr at, int count)
        {
            var buffer = new byte[count];
            Marshal.Copy(at, buffer, 0, count);
            return Convert.ToHexString(buffer);
        }

        private static byte[] BuildBlock(byte[] chart, byte[] bank, int bankLength, long blockAt, long target)
        {
            var c = new List<byte>();
            var jumps = new List<(int at, int dest, byte op)>();
            var longs = new List<(int at, ulong value, bool blockRelative, int offset)>();
            var saltJumps = new List<(int at, int dest)>();

            void B(params byte[] bytes) => c.AddRange(bytes);
            void MovRax(ulong value) { B(0x48, 0xB8); c.AddRange(BitConverter.GetBytes(value)); }
            void MovR10(ulong value) { B(0x49, 0xBA); c.AddRange(BitConverter.GetBytes(value)); }
            void Jump(byte op, int dest)
            {
                var at = c.Count;
                if (op == 0x84 || op == 0x85)
                {
                    B(0x0F, op, 0, 0, 0, 0);
                    jumps.Add((at, dest, 0));
                }
                else
                {
                    B(op, 0);
                    jumps.Add((at, dest, 1));
                }
            }
            int Here() => c.Count;

            var bankLen = bankLength;
            int jbSalt, jaSalt;
            MovR10((ulong)(blockAt + 1080)); B(0x49, 0xFF, 0x02);
            B(0x89, 0xD0);
            MovR10((ulong)(blockAt + 1072)); B(0x49, 0x89, 0x02);

            B(0x81, 0xFA); c.AddRange(BitConverter.GetBytes(bankLen - 16));
            jbSalt = c.Count; B(0x0F, 0x82, 0, 0, 0, 0);
            B(0x81, 0xFA); c.AddRange(BitConverter.GetBytes(bankLen + 16));
            jaSalt = c.Count; B(0x0F, 0x87, 0, 0, 0, 0);
            MovR10((ulong)(blockAt + 1064)); B(0x49, 0xFF, 0x02);
            B(0x41, 0xC7, 0x00); c.AddRange(BitConverter.GetBytes(bankLen));
            B(0xB8, 0x01, 0x00, 0x00, 0x00);
            B(0xC3);
            var saltEntry = Here();
            saltJumps.Add((jbSalt, saltEntry));
            saltJumps.Add((jaSalt, saltEntry));

            B(0x4D, 0x85, 0xC9);
            var jeDefault = Here();
            Jump(0x84, 0);

            MovR10(0);
            longs.Add((Here() - 8, 1024, true, 0));
            B(0x49, 0xFF, 0x02);

            MovRax(0);
            longs.Add((Here() - 8, 0, false, 0));
            B(0x49, 0x39, 0x01);
            var jne1 = Here(); Jump(0x75, 0);
            MovRax(0);
            longs.Add((Here() - 8, 8, false, 0));
            B(0x49, 0x39, 0x41, 0x08);
            var jeSalt1 = Here(); Jump(0x84, 0);

            var bankAt = Here();
            MovRax(0);
            longs.Add((Here() - 8, 0, false, 1));
            B(0x49, 0x39, 0x01);
            var jne2 = Here(); Jump(0x75, 0);
            MovRax(0);
            longs.Add((Here() - 8, 8, false, 1));
            B(0x49, 0x39, 0x41, 0x08);
            var jeSalt2 = Here(); Jump(0x84, 0);

            var braceAt = Here();
            B(0x81, 0xFA);
            c.AddRange(BitConverter.GetBytes(ManifestLength));
            var jne3 = Here(); Jump(0x85, 0);
            var jne4 = jne3;

            MovR10(0);
            longs.Add((Here() - 8, 1032, true, 0));
            B(0x49, 0xFF, 0x02);
            B(0x41, 0xC7, 0x00);
            c.AddRange(BitConverter.GetBytes(ManifestLength));
            B(0xB8, 0x01, 0x00, 0x00, 0x00);
            B(0xC3);
            var manifestEnd = Here();

            var saltPath = Here();
            MovR10(0);
            longs.Add((Here() - 8, 1032, true, 0));
            B(0x49, 0xFF, 0x02);
            B(0x41, 0x89, 0x10);
            B(0xB8, 0x01, 0x00, 0x00, 0x00);
            B(0xC3);

            var chartHit = Here();
            MovR10((ulong)(blockAt + 1048)); B(0x49, 0xFF, 0x02);
            B(0xE9); var chartBack = c.Count; c.AddRange(BitConverter.GetBytes(saltPath - (chartBack + 4)));
            var bankHit = Here();
            MovR10((ulong)(blockAt + 1056)); B(0x49, 0xFF, 0x02);
            B(0xE9); var bankBack = c.Count; c.AddRange(BitConverter.GetBytes(saltPath - (bankBack + 4)));

            var defaultPath = Here();
            var defaultImm = Here() + 2;
            MovRax(0);
            B(0xFF, 0xE0);

            var prologueAt = Here();
            B(Prologue);
            MovRax((ulong)(target + 22));
            B(0xFF, 0xE0);

            var code = c.ToArray();
            foreach (var (at, dest, op) in jumps)
            {
                var to = dest;
                if (to == 0) continue;
                var rel = to - (at + (op == 1 ? 2 : 6));
                if (op == 1)
                {
                    code[at + 1] = (byte)(sbyte)rel;
                }
                else
                {
                    BitConverter.GetBytes(rel).CopyTo(code, at + 2);
                }
            }
            void SetJump(int at, int dest)
            {
                var rel = dest - (at + 6);
                BitConverter.GetBytes(rel).CopyTo(code, at + 2);
            }
            SetJump(jeDefault, defaultPath);
            code[jne1 + 1] = (byte)(sbyte)(bankAt - (jne1 + 2));
            SetJump(jeSalt1, chartHit);
            code[jne2 + 1] = (byte)(sbyte)(braceAt - (jne2 + 2));
            SetJump(jeSalt2, bankHit);
            SetJump(jne3, defaultPath);
            SetJump(jne4, defaultPath);

            foreach (var (at, dest) in saltJumps)
                BitConverter.GetBytes(dest - (at + 6)).CopyTo(code, at + 2);

            foreach (var (at, value, blockRelative, which) in longs)
            {
                ulong resolved;
                if (blockRelative) resolved = (ulong)(blockAt + (long)value);
                else if (value == 1024 || value == 1032) resolved = (ulong)(blockAt + (long)value);
                else
                {
                    var source = which == 0 ? chart : bank;
                    resolved = BitConverter.ToUInt64(source, (int)value);
                }
                BitConverter.GetBytes(resolved).CopyTo(code, at);
            }
            BitConverter.GetBytes((ulong)(blockAt + prologueAt)).CopyTo(code, defaultImm);
            return code;
        }
    }
}
