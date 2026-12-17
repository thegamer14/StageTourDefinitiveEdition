# PacExtract

PacExtract is a standalone .NET 6 console app that decrypts STAGE TOUR's
`songs.pac`. It does not load `AssetLoading.dll` or any other game file.
The only file it reads is `songs.pac`.

It decrypts every chart and audio bank and extracts the album art that is
inside each chart. The output matches `ModKit/tools/decrypt_pac.py` byte for
byte.

## Build

`keys.bin` is generated from your own game copy and is not stored in this
repository. It needs `StageTour_Data/StreamingAssets/songs.pac`,
`Mods/dump/idhashes.txt` and `Mods/dump/assets/<song>.png` from your game
folder. Build the table first, then build the app:

```
python ModKit/tools/make_pac_keys.py
cd ModKit/PacExtract
dotnet build -c Release
```

The built app is `bin/Release/net6.0/PacExtract.exe`. The small `keys.bin`
table is embedded in `PacExtract.dll`. Keep the whole
`bin/Release/net6.0` folder together (`PacExtract.exe`, `PacExtract.dll`,
`PacExtract.runtimeconfig.json`, `PacExtract.deps.json`). The app is
framework-dependent and needs the .NET 6 runtime. You do not need to copy
`keys.bin`.

## Run

From the game folder:

```
ModKit/PacExtract/bin/Release/net6.0/PacExtract.exe
```

This reads `StageTour_Data/StreamingAssets/songs.pac` and writes to
`extracted/` in the current folder. Options:

```
PacExtract [--pac <songs.pac>] [--out <folder>] [song id ...]
  --pac, -p <path>   songs.pac path (default: StageTour_Data/StreamingAssets/songs.pac)
  --out, -o <folder> output folder (default: extracted)
  -h, --help         show this help
```

With no song ids, the app extracts all 128 songs. With song ids, it extracts
only those songs:

```
PacExtract --pac "C:/Games/STAGE TOUR/StageTour_Data/StreamingAssets/songs.pac" --out C:/out muse_starlight
```

Output:

```
<out>/charts/<song>.stsg   decrypted chart
<out>/audio/<song>.fsb     decrypted audio bank
<out>/art/<song>.png       album art from the chart
<out>/extract_report.txt   one OK, FAIL or SKIP line per song
```

Every decrypted file is checked against the MD5 in `songs.pac`. A bad file
is not written. The exit code is 0 when every selected song works, 1 when a
song fails, and 2 for a usage or file error.

To split a `.fsb` bank into WAV stems, use `ModKit/tools/extract_stems.py`.
The Search (NF) is not in `songs.pac`; it comes from its own files.

## The recovered decrypt function

`AssetLoading.dll` is packed with Themida. Its `Decrypt` function runs these
steps:

1. `pb_salt = file_md5 XOR id_hash` (both 16-byte values).
2. Find the 1024-byte asset slice:

   ```
   offset = (sum(pb_salt bytes) * (asset_length - 1024)) >> 12
   slice  = asset[offset : offset + 1024]
   ```

3. `slice_hash = SHA256(slice)`.
4. Build an 80-byte blob `W`:

   ```
   W[0:8]   = nibble_swap(27 76 62 27 BC 73 2A 41)
   W[8:40]  = nibble_swap(slice_hash)
   W[40:72] = 4A 04 DA 35 2A 53 E9 1B 73 86 7A 20 32 85 E1 CA
              6B D4 E1 BE F9 F7 32 88 09 20 79 30 E5 81 89 F9
   W[72:80] = nibble_swap(package_magic LE || package_version LE)
   ```

   `nibble_swap` swaps the two 4-bit halves of each byte. The constants are
   `package_magic = 0x63705453` and `package_version = 0x018E488D`.
5. The password is the uppercase hex string of `W` (160 ASCII bytes).
6. `aes_key = PBKDF2-HMAC-SHA256(password, pb_salt, 10000)[0:16]`.
7. `plain = AES-128-CBC decrypt(cipher, aes_key, IV = id_hash)`, then remove
   PKCS#7 padding. The game also computes an HMAC-SHA256 keyed with the
   password over `pb_salt` and a 4-byte little-endian `1`. That value is not
   needed to decrypt the data.
8. The plain chart starts with `STSG`. Its album art is the bytes from offset
   56 to the `u64` chart offset at byte 24. A plain audio bank starts with
   `FSB5`.

The `Decrypt` / `DecryptFresh` exports take these values from the game:
`salt` (file MD5 plus padding), `mask` (id hash plus file MD5) and `iv` (same
buffer). Only `salt[0:16] XOR mask[0:16]` is used for `pb_salt`, and `iv[0:16]`
is the AES IV. The id hash and the decryption asset images come from game
data; PacExtract carries the needed values in its embedded `keys.bin`.

## Key table

`keys.bin` holds, for each of the 128 songs, the id hash and the two 1024-byte
asset slices (one for the chart MD5, one for the audio MD5). It is 267,154
bytes. Rebuild it from the dumped game data with:

```
python ModKit/tools/make_pac_keys.py
```

That script reads `StageTour_Data/StreamingAssets/songs.pac`,
`Mods/dump/idhashes.txt` and `Mods/dump/assets/<song>.png`.
