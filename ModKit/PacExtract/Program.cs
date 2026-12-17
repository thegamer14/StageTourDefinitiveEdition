// Standalone STAGE TOUR songs.pac extractor.
//
// Decrypts every chart and audio bank in songs.pac and extracts the album art
// embedded in each chart.  It does not load AssetLoading.dll or any other game
// file.  The per-song key material is embedded in this app (keys.bin).
using System.Buffers.Binary;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;

namespace PacExtract;

internal static class Program
{
    private const string PacDefault = "StageTour_Data/StreamingAssets/songs.pac";
    private const string OutDefault = "extracted";
    private const long TableOffset = 0xA210C;
    private const uint PackageMagic = 0x63705453;
    private const uint PackageVersion = 0x018E488D;
    private const int SliceSize = 1024;
    private const int Pbkdf2Iterations = 10000;

    private static readonly byte[] Fixed8 =
        { 0x27, 0x76, 0x62, 0x27, 0xBC, 0x73, 0x2A, 0x41 };

    // The 32-byte constant is stored as a hex string in the game DLL; the
    // password builder uses its bytes directly.
    private static readonly byte[] Fixed32 = Convert.FromHexString(
        "4A04DA352A53E91B73867A203285E1CA6BD4E1BEF9F7328809207930E58189F9");

    private sealed class SongKey
    {
        public byte[] IdHash;
        public byte[] ChartSlice;
        public byte[] AudioSlice;
    }

    private sealed class SongRow
    {
        public string Id;
        public byte[] ChartMd5;
        public ulong ChartPos;
        public uint ChartLen;
        public byte[] AudioMd5;
        public ulong AudioPos;
        public uint AudioLen;
    }

    private static int Main(string[] args)
    {
        if (args.Any(a => a == "-h" || a == "--help"))
        {
            PrintHelp();
            return 0;
        }
        if (!ParseArgs(args, out string pacPath, out string outDir, out var wanted))
            return 2;
        if (!File.Exists(pacPath))
        {
            Console.Error.WriteLine("songs.pac not found: " + pacPath);
            Console.Error.WriteLine("Use --pac <path> or run from the game folder.");
            return 2;
        }
        Dictionary<string, SongKey> keys;
        try
        {
            keys = LoadKeys();
        }
        catch (Exception exc)
        {
            Console.Error.WriteLine("cannot read embedded key table: " + exc.Message);
            return 2;
        }
        Directory.CreateDirectory(Path.Combine(outDir, "charts"));
        Directory.CreateDirectory(Path.Combine(outDir, "audio"));
        Directory.CreateDirectory(Path.Combine(outDir, "art"));

        var report = new List<string>();
        int ok = 0, failed = 0, skipped = 0;
        try
        {
            using var pac = new FileStream(pacPath, FileMode.Open, FileAccess.Read, FileShare.Read);
            var rows = ReadSongTable(pac);
            if (wanted.Count > 0)
            {
                var known = new HashSet<string>(rows.Select(r => r.Id), StringComparer.Ordinal);
                var unknown = wanted.Where(id => !known.Contains(id)).OrderBy(id => id).ToList();
                if (unknown.Count > 0)
                {
                    Console.Error.WriteLine("unknown song id(s): " + string.Join(", ", unknown));
                    return 2;
                }
            }
            foreach (var row in rows)
            {
                if (wanted.Count > 0 && !wanted.Contains(row.Id))
                    continue;
                if (!keys.TryGetValue(row.Id, out var key))
                {
                    skipped++;
                    string line = "SKIP " + row.Id + " (no key)";
                    report.Add(line);
                    Console.WriteLine(line);
                    continue;
                }
                try
                {
                    byte[] chart = ReadRange(pac, row.ChartPos, row.ChartLen);
                    byte[] plainChart = Decrypt(chart, row.ChartMd5, key.IdHash, key.ChartSlice);
                    if (plainChart == null || !Md5Matches(plainChart, row.ChartMd5))
                    {
                        failed++;
                        string bad = "FAIL chart " + row.Id;
                        report.Add(bad);
                        Console.WriteLine(bad);
                        continue;
                    }
                    byte[] audio = ReadRange(pac, row.AudioPos, row.AudioLen);
                    byte[] plainAudio = Decrypt(audio, row.AudioMd5, key.IdHash, key.AudioSlice);
                    if (plainAudio == null || !Md5Matches(plainAudio, row.AudioMd5))
                    {
                        failed++;
                        string bad = "FAIL audio " + row.Id;
                        report.Add(bad);
                        Console.WriteLine(bad);
                        continue;
                    }
                    // Write only after both files pass their MD5 checks.
                    File.WriteAllBytes(Path.Combine(outDir, "charts", row.Id + ".stsg"), plainChart);
                    byte[] art = ExtractArt(plainChart);
                    if (art != null)
                        File.WriteAllBytes(Path.Combine(outDir, "art", row.Id + ".png"), art);
                    File.WriteAllBytes(Path.Combine(outDir, "audio", row.Id + ".fsb"), plainAudio);

                    ok++;
                    string good = string.Format("OK {0} chart={1} audio={2}", row.Id, plainChart.Length, plainAudio.Length);
                    report.Add(good);
                    Console.WriteLine(good);
                }
                catch (Exception exc)
                {
                    failed++;
                    string bad = "FAIL " + row.Id + " (" + exc.Message + ")";
                    report.Add(bad);
                    Console.WriteLine(bad);
                }
            }
        }
        catch (Exception exc)
        {
            Console.Error.WriteLine("cannot read songs.pac: " + exc.Message);
            return 2;
        }

        string reportPath = Path.Combine(outDir, "extract_report.txt");
        File.WriteAllLines(reportPath, report);
        Console.WriteLine("extracted {0}, failed {1}, skipped {2}, report: {3}",
            ok, failed, skipped, reportPath);
        return failed > 0 ? 1 : 0;
    }

    private static void PrintHelp()
    {
        Console.WriteLine("Usage: PacExtract [--pac <songs.pac>] [--out <folder>] [song id ...]");
        Console.WriteLine("Decrypts every chart and audio bank in songs.pac and writes");
        Console.WriteLine("charts/<id>.stsg, audio/<id>.fsb and art/<id>.png.");
        Console.WriteLine("With no song ids, all songs are extracted.");
    }

    private static bool ParseArgs(string[] args, out string pacPath, out string outDir, out HashSet<string> wanted)
    {
        pacPath = PacDefault;
        outDir = OutDefault;
        wanted = new HashSet<string>(StringComparer.Ordinal);
        for (int i = 0; i < args.Length; i++)
        {
            string arg = args[i];
            if (arg == "--pac" || arg == "-p")
            {
                if (i + 1 >= args.Length)
                {
                    Console.Error.WriteLine(arg + " needs a path");
                    return false;
                }
                pacPath = args[++i];
            }
            else if (arg == "--out" || arg == "-o")
            {
                if (i + 1 >= args.Length)
                {
                    Console.Error.WriteLine(arg + " needs a folder");
                    return false;
                }
                outDir = args[++i];
            }
            else if (arg.StartsWith("-"))
            {
                Console.Error.WriteLine("unknown option: " + arg);
                return false;
            }
            else
            {
                wanted.Add(arg);
            }
        }
        return true;
    }

    private static Dictionary<string, SongKey> LoadKeys()
    {
        var result = new Dictionary<string, SongKey>(StringComparer.Ordinal);
        var asm = Assembly.GetExecutingAssembly();
        using var stream = asm.GetManifestResourceStream("PacExtract.keys.bin")
            ?? throw new InvalidOperationException("embedded keys.bin not found");
        using var reader = new BinaryReader(stream);
        byte[] magic = reader.ReadBytes(4);
        if (magic.Length != 4 || Encoding.ASCII.GetString(magic) != "STPK")
            throw new InvalidOperationException("bad key table magic");
        uint version = reader.ReadUInt32();
        if (version != 1)
            throw new InvalidOperationException("bad key table version " + version);
        uint count = reader.ReadUInt32();
        for (uint i = 0; i < count; i++)
        {
            int idLen = reader.ReadByte();
            string id = Encoding.UTF8.GetString(ReadExact(reader, idLen));
            byte[] idHash = ReadExact(reader, 16);
            byte[] chartSlice = ReadExact(reader, SliceSize);
            byte[] audioSlice = ReadExact(reader, SliceSize);
            result[id] = new SongKey { IdHash = idHash, ChartSlice = chartSlice, AudioSlice = audioSlice };
        }
        return result;
    }

    private static byte[] ReadExact(BinaryReader reader, int count)
    {
        byte[] data = reader.ReadBytes(count);
        if (data.Length != count)
            throw new EndOfStreamException("key table is truncated");
        return data;
    }

    private static List<SongRow> ReadSongTable(FileStream pac)
    {
        var rows = new List<SongRow>();
        pac.Seek(TableOffset, SeekOrigin.Begin);
        using var reader = new BinaryReader(pac, Encoding.UTF8, leaveOpen: true);
        uint count = reader.ReadUInt32();
        for (uint i = 0; i < count; i++)
        {
            int nameLen = reader.ReadByte();
            string id = Encoding.UTF8.GetString(ReadExact(reader, nameLen));
            var row = new SongRow { Id = id };
            ReadExact(reader, 16); // album art MD5 (not needed to decrypt)
            row.ChartMd5 = ReadExact(reader, 16);
            row.ChartPos = reader.ReadUInt64();
            row.ChartLen = reader.ReadUInt32();
            row.AudioMd5 = ReadExact(reader, 16);
            row.AudioPos = reader.ReadUInt64();
            row.AudioLen = reader.ReadUInt32();
            rows.Add(row);
        }
        return rows;
    }

    private static byte[] ReadRange(FileStream pac, ulong position, uint length)
    {
        pac.Seek((long)position, SeekOrigin.Begin);
        byte[] data = new byte[length];
        int got = 0;
        while (got < data.Length)
        {
            int read = pac.Read(data, got, data.Length - got);
            if (read <= 0)
                throw new EndOfStreamException("songs.pac ended early");
            got += read;
        }
        return data;
    }

    // Recovered AssetLoading!Decrypt algorithm:
    //   pb_salt = file MD5 XOR id hash
    //   password = upper hex of the 80-byte key blob built from the fixed
    //              constants, SHA256 of the 1024-byte asset slice, and the
    //              package magic and version
    //   AES key = PBKDF2-HMAC-SHA256(password, pb_salt, 10000)[0:16]
    //   plain   = AES-128-CBC decrypt with IV = id hash, PKCS#7 padding
    private static byte[] Decrypt(byte[] cipher, byte[] fileMd5, byte[] idHash, byte[] slice)
    {
        byte[] pbSalt = new byte[16];
        for (int i = 0; i < 16; i++)
            pbSalt[i] = (byte)(fileMd5[i] ^ idHash[i]);

        byte[] sliceHash = SHA256.HashData(slice);
        byte[] blob = new byte[80];
        NibbleSwap(Fixed8, blob, 0);
        NibbleSwap(sliceHash, blob, 8);
        Buffer.BlockCopy(Fixed32, 0, blob, 40, 32);
        byte[] package = new byte[8];
        BinaryPrimitives.WriteUInt32LittleEndian(package.AsSpan(0, 4), PackageMagic);
        BinaryPrimitives.WriteUInt32LittleEndian(package.AsSpan(4, 4), PackageVersion);
        NibbleSwap(package, blob, 72);

        string password = Convert.ToHexString(blob);
        byte[] passwordBytes = Encoding.ASCII.GetBytes(password);
        byte[] aesKey;
        using (var kdf = new Rfc2898DeriveBytes(passwordBytes, pbSalt, Pbkdf2Iterations, HashAlgorithmName.SHA256))
            aesKey = kdf.GetBytes(16);

        try
        {
            using var aes = Aes.Create();
            aes.KeySize = 128;
            aes.Mode = CipherMode.CBC;
            aes.Padding = PaddingMode.PKCS7;
            aes.Key = aesKey;
            aes.IV = idHash;
            using var decryptor = aes.CreateDecryptor();
            return decryptor.TransformFinalBlock(cipher, 0, cipher.Length);
        }
        catch (CryptographicException)
        {
            return null;
        }
    }

    private static void NibbleSwap(byte[] source, byte[] destination, int offset)
    {
        for (int i = 0; i < source.Length; i++)
            destination[offset + i] = (byte)((source[i] << 4) | (source[i] >> 4));
    }

    private static bool Md5Matches(byte[] data, byte[] expected)
    {
        byte[] got = MD5.HashData(data);
        return got.AsSpan().SequenceEqual(expected);
    }

    private static byte[] ExtractArt(byte[] stsg)
    {
        if (stsg.Length < 56 || stsg[0] != 'S' || stsg[1] != 'T' || stsg[2] != 'S' || stsg[3] != 'G')
            return null;
        ulong chartOffset = BinaryPrimitives.ReadUInt64LittleEndian(stsg.AsSpan(24, 8));
        if (chartOffset <= 56 || chartOffset > (ulong)stsg.Length)
            return null;
        int artLen = (int)(chartOffset - 56);
        if (artLen < 8)
            return null;
        if (stsg[56] != 0x89 || stsg[57] != 0x50 || stsg[58] != 0x4E || stsg[59] != 0x47 ||
            stsg[60] != 0x0D || stsg[61] != 0x0A || stsg[62] != 0x1A || stsg[63] != 0x0A)
            return null;
        byte[] art = new byte[artLen];
        Buffer.BlockCopy(stsg, 56, art, 0, artLen);
        return art;
    }
}
