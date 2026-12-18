# Chart format tools

Tools to read the song data that the game decrypts at runtime.

## How to get a dump

1. Put a song id in `Mods\dump\probe_id.txt` (for example `jeffbuckley_grace`).
   If the file is missing, the mod uses `calibration_track`.
2. Start the game with the mod installed.
3. The mod loads that song's chart and writes:
   - `Mods\dump\songdata_<id>.bin` — decrypted song data (album art + chart)
   - `Mods\dump\notes_<id>.txt` — note counts and the first 40 guitar notes, read from the loaded chart
   - `Mods\dump\decrypt\` — one ciphertext/plaintext pair, the cover image, the salt and IV values

The song list and its metadata come from `Mods\dump\manifest.json`.

## Scripts

| Script | What it does |
|---|---|
| `decode_guitar.py <file> [notes.txt] [out.json]` | Finds the prefix and the note blocks, names the tracks and writes the guitar notes as JSON. |
| `trackprefix.py` | Reads and writes the six metadata lists at the start of a five-fret track. |
| `midi_chart.py <notes.mid>` | Prints the tracks, the tempo map and the note counts of a Clone Hero chart. |
| `chart_file.py <notes.chart>` | Prints the tracks, the tempo map and the note counts of a Clone Hero / YARG `.chart` file. |
| `write_notes.py <notes.mid> <prefix> [--wrap file] [--base songdata.bin]` | Writes the six metadata lists and the four guitar note blocks, then a test STSG or a full song with `--base`. Reads both back. |
| `chartformat.py <file> [out.json]` | Reads the `STSG` container and lists its tracks. |
| `decode_notes.py <file>` | Prints the first varints of every track. Used to find the note layout. |
| `find_layout.py <file> <notes.txt>` | Tries record layouts (1–2 varints plus 0–8 bytes) against the note times. It cannot express the block layout below. |
| `three_blocks.py <file> <notes.txt>` | Tries N tick varints, then N microsecond varints, then the elements. No match on the dumped song. |
| `compare_arrays.py <file> <arrays_prefix>` | Searches the dumped file for the note arrays read from memory. |
| `convert_character.py` | Scans and converts GHWTDE character mods into Stage Tour character packs (see below). |
| `import_character.py` | Imports a skinned or static model (glTF/GLB/OBJ) into a Stage Tour character pack and auto-rigs it (see below). |
| `character_rig.py` | Shared rig code for character packs: carrier loader, joint name matching, static auto-weights, neck/hand/shoulder auto-fixes. |

## Format notes

### Song data (`STSG`)

```
'STSG' | u32 version | u64 headerSize (56)
       | u64 albumLength | u64 chartOffset | u64 chartLength
       | i64 extraOffset | u64 extraLength
album art (PNG, starts at byte 56, albumLength bytes)
chart block at chartOffset, chartLength bytes:
  'STct' | u32 version | u32 ticksPerBeat (480) | u64 chartValue
  'STtk' | u32 payloadLength | payload      (repeated, 10 tracks)
extra block at extraOffset, extraLength bytes:
  'STlp' | u32 version | u32 length | data   (lip sync frames)
```

`extraOffset` is -1 when there is no extra block. The chart slice that
`Chart.LoadCompiled` reads starts at `'STct'`. Its 8-byte `chartValue` is read
and kept but not checked by the loader.

### Numbers and strings

- Numbers are 7-bit varints, the same as .NET `Read7BitEncodedInt`.
- Strings are a varint length plus UTF-8 bytes.

### Confirmed

- Tempo track: `u32 count`, then one `varint tickDelta` and one `int32
  microsecondsPerBeat` per entry. `667691` µs = 89.9 BPM; `468486` µs =
  128.06 BPM. The Grace sync track has 161 entries.
- Section track: strings such as `Intro`, `PreVerse 1`, `Verse 1`.
- Note struct (`GuitarNote`) fields: `LaneMask`, `LaneCount`, `Style`, `SustainIndex`, `SustainCount`.
- Note containers (`TimedCollection<T>`) keep three arrays: `Ticks`, `Microseconds`, `Elements`.

### In-memory note arrays

`TimedCollection<T>` keeps three separate arrays: `Ticks` (int64),
`Microseconds` (int64) and `Elements` (T). A `GuitarNote` element is 8 bytes:

```
byte 0-0  LaneMask      2 Green, 4 Red, 8 Yellow, 16 Blue, 32 Orange
                        chords combine masks (10 = Green+Yellow, 20 = Red+Blue)
byte 1    LaneCount     1, 2 or 3
byte 2    Style         0 Strum, 1 Hopo, 2 Tap
byte 3    SustainCount
bytes 4-7 SustainIndex  int32, index into the sustain list
```

Example head (guitar Expert): `02 01 00 .. | 04 01 01 .. | 08 01 01 ..`.

### Track prefix (confirmed)

Every five-fret track starts with six lists, then the four note blocks. The
native parser `FiveFretTrack.LoadFromDat` at RVA `0x4c3b130` reads the lists
first, from these fields:

```
InstrumentTrack:  Difficulties, Powers, Solos
FiveFretTrack:    FaceOffPlayer1, FaceOffPlayer2, FretPositions,
                  ActiveInstrumentEvents
```

Each field is a `NativeList`. The file holds them in field order:

```
u32 count
repeat: varint startDelta, varint length    -> Powers
... Solos, FaceOffPlayer1, FaceOffPlayer2 (same layout)
u32 count
repeat: varint timeDelta, byte value        -> FretPositions
... ActiveInstrumentEvents (same layout)
```

Spans are cumulative microseconds: `start = previous end + startDelta`, then
`end = start + length`. Event times are cumulative too. `FretPositions` values
are fret numbers 0-9. `ActiveInstrumentEvents` values are `SongStem` bytes.

Grace guitar has 881 prefix bytes:

```
Powers 12 (star power phrases)   Solos 0   FaceOffPlayer1 0
FaceOffPlayer2 0                 FretPositions 181 (fret hand moves)
ActiveInstrumentEvents 0
```

Grace rhythm has 886 prefix bytes: Powers 12, FretPositions 182.

### Guitar note blocks (confirmed)

The native parser is `FiveFretTrack.LoadFromDat` at RVA `0x4c3b130` in
`GameAssembly.dll` (found at runtime, see `native_addrs.txt`). For each note it
reads the time varint, the lane byte and the hold varint.

Guitar track `0x7a710` holds one block per difficulty, after the 881-byte
prefix. Each block starts right where the one before it ends (offsets inside
the track payload):

```
block   start   records   ends at
Easy     881      384      3222
Medium  3222      575      6530
Hard    6530      892     11443
Expert 11443     1510     19605  (end of payload)
```

Each block is:

```
u32 noteCount
varint firstUs
repeat noteCount times:
    byte lane        bits 0-5 lane mask (2 Green, 4 Red, 8 Yellow, 16 Blue, 32 Orange)
                     bit 6 (0x40) hopo
    varint holdUs    sustain length in microseconds, 0 for a plain note
    varint deltaUs   gap to the next note, absent on the last record
```

A record takes 1 byte plus two varints: 5 to 9 bytes in this file, 11 at most.
The last record has no delta, so the block ends exactly on its hold varint.
There is no separate end byte and no padding: the next block count follows at
once. Here is the end of Easy and the start of Medium:

```
3212: 04 00 9a f5 1c   last full record (Red, no hold, delta 473,754)
3217: 02 b0 e0 e4 01   last record (Green, hold 3,747,888, no delta)
3222: 3f 02 00 00      Medium count 575
3226: b0 e0 e4 01      Medium first note time
3230: 02 00 f4 88 13   Medium first record
```

### Why the block says 1510 but the game holds 1506

Some records share a time with the record before them. The game joins such
records into one chord note. Expert has four of them, so 1510 - 4 = 1506.
For example record 48 is `0c` (Red+Yellow, hold 3,733,312 us) and record 49 is
`10` (Blue) at the same time; the game holds one Red+Yellow+Blue chord.
Easy, Medium and Hard have no such pairs, so their record count equals their
note count.

The earlier count of 1509 was a fault in the reader, not in the file: it read a
delta after the last record and ran one byte into the next block.

### Proof

- All 892 Hard times match the game's `Microseconds` array exactly.
- All 892 Hard lane masks and all 892 hopo bits match the game's elements.
- All 1506 Expert notes match in order. The 4 extra records are the pairs
  above.
- Every block ends on the next block start (see the table).
- The guitar prefix ends at 881, exactly where Easy starts. The rhythm prefix
  ends at 886, exactly where its Easy starts.
- The game's loader on the vanilla dump reports `Powers=12` and
  `FretPositions=181` for the guitar, the same counts the decoder reads from
  the 881 prefix bytes.
- `write_notes.py` writes a 90-byte prefix and 5254 note bytes for the NF
  chart. The game's `Chart.LoadCompiled` reads that track and reports
  `Powers=9` and Easy 173, Medium 208, Hard 291, Expert 297.
- The game loader reads the Expert-only test with Easy 0, Medium 0, Hard 0 and
  Expert 8, so a zero-count block is valid.
- The same layout also finds the rhythm track `0x7f3ad` (267/374/460/533) and
  the drum track `0x81e64` (604/885/1199/1539), which match the game's counts.
- `decode_guitar.py` reads the six lists and the four blocks directly when a
  track has the prefix. Without a prefix it falls back to the rule above: a
  block must end on another block's count, or on the end of the track.

### Drum track (confirmed)

The native parser is `FourLaneDrumTrack.LoadFromDat` at RVA `0x4c5ae10`.
The payload has eight span lists, three metadata lists, four note blocks, then
a DrumFlags list.

The first eight lists are spans: `u32 count`, then per entry `varint startDelta`,
`varint length`. Spans are cumulative: `start = previous end + startDelta`,
then `end = start + length`. The eight span lists are Powers, Solos,
SingleLanes, DoubleLanes, Activations, DiscoFlips, FaceOffPlayer1 and
FaceOffPlayer2. Drum fills are the `Activations` list at index 4. The next list
is `u32 count`, then per entry `varint timeDelta`, `byte value`, `float32 value`.
The last two lists are `u32 count`, then per entry `varint timeDelta`, `byte
value`.

Each difficulty block is:

```
u32 noteCount
repeat noteCount times:
    varint deltaUs      first delta is absolute; later deltas are from the note before
    byte laneMask       DrumLaneMask
    byte dynamics       DrumDynamicsMask
```

The four blocks are Easy, Medium, Hard, Expert. After them is the DrumFlags
list: `u32 count`, then per entry `varint timeDelta`, `byte flags`. The flags
attach to notes at the cumulative times; they are not fills. Observed values
are 1 PlusKickOnly, 2 NonPlusKickOnly and 4 Flam (5 is 1 and 4). Drum fills
are the `Activations` spans, not this list.

Drum lane bits:

```
1 Kick          2 Snare
4 YellowPad     8 BluePad      16 GreenPad
32 YellowCymbal 64 BlueCymbal  128 GreenCymbal
```

The Search has six `Activations` spans from source note 120: 90-92, 98-100,
106-108, 114-116, 154-156 and 162-164 seconds. Its other prefix lists and the
after-block DrumFlags list are empty. Its four blocks have 85/181/200/354
records. The game's `Chart.LoadCompiled` reads it and reports `drums=354`.

### Clone Hero / YARG drum mapping

`export_clone_hero.py` writes a Pro Drums `PART DRUMS` track:

```
main notes     96 Kick, 97 Snare, 98 Yellow, 99 Blue, 100 Green (Expert)
               one octave lower for Easy, Medium and Hard
               each hit note is a 1/64 note long (30 ticks at TPB 480)
tom marker     110 Yellow tom, 111 Blue tom, 112 Green tom
cymbal         no marker: yellow, blue and green notes are cymbals by default
fill           notes 120-124, one note on every lane, starting at the game
               Activations span start and ending at the last drum note in the
               span when the raw activation end has no note
```

When the `Activations` span end has no note (24 spans in the 129 charts), the
fill end moves back to the last drum note inside the span. 23 of those spans
snap back to that note; `driveways_octoberforever` has no notes inside its
span, so it keeps the raw `Activations` end. This makes an early crash end the
fill at the last note instead of the measure line.

Note 101 is not used. It is a 5-lane green note, not a 4-lane drum note.
Every folder with a drum chart sets `pro_drums = True` in `song.ini`, so a
chart with cymbals but no toms still reads as Pro Drums.

The source MIDI uses the same rules. `build_search_chart.py` reads tom markers
110/111/112 and writes the matching pad bits. The Search has one green tom
marker from tick 40320 to 180600, so its green notes are green pads, not
cymbals.

A MIDI tom marker covers every difficulty at its tick. A few charts have a tom
and a cymbal of one color at the same tick in different difficulties. The tom
wins there. This affects 9 notes in Def Leppard - Photograph and 1 note in
ZZ Top - Sharp Dressed Man.

### Vocal track (confirmed)

The vocal notes and lyrics are in their own chart track, not in the `STlp`
extra block. `STlp` holds lip-sync frames only. The native loader is
`VocalsTrack.LoadLeadFromDat` at RVA `0x4c4fde0` in `GameAssembly.dll`
(found from the Il2CppInterop method map). A lead track has one part; a
harmony chart has three. The payload is:

```
u32 count     -> VocalPhrases 1
repeat: varint startDelta, varint length, byte type    (0 Vocal, 1 Powered, 2 Percussion)
u32 count     -> VocalPhrases 2 for a lead, HarmonyLines (start/length) for 3 parts
u32 count     -> RangeShifts (startDelta, length)
u32 count     -> LyricShifts (timeDelta)
u32 count     -> PowerWindows (startDelta, length)
u32 count     -> PowerPhrases (startDelta, length)
u32           -> TuningInMidiCents
for each part:
    u32 count -> Lyrics: varint timeDelta, byte length, UTF-8 text
    u32 count -> NoteSpline: varint timeDelta, byte rawValue
u32 count     -> PlayablePercussion (timeDelta)
u32 count     -> SoundOnlyPercussion (timeDelta)
u32 count     -> KeySignatures: int64 time, int64 key, byte mode
```

Times are cumulative microseconds. A spline raw value keeps the state in bit
7 and the pitch in bits 0-6: `0xB2` is pitch 50 with state On, `0x32` is pitch
50 with state Off. Pitch 0 is unpitched (talkie). An On point starts a note; an
On point with no lyric is a pitch change inside the syllable.

Grace has 48 phrases, 12 power phrases, 579 lyrics and 1158 spline points (903
On, 255 Off). Its first lyric is "There's" at 29.397 s and the last spline
point is at 323.021 s, the chart end. 95 pac charts have a real vocal track.
The Search chart is its own full chart: guitar, bass, drums and vocals. Its
keys track is empty because the source chart has no keys. The folder writes all
four real instrument charts.

The Clone Hero / YARG writer maps the track as follows:

```
lyric text      -> FF 05 text event at the note's tick
pitch 36-84     -> note of that number
pitch 0         -> note 60, lyric ends with # (unpitched / talkie)
pitch change    -> separate note with the lyric +
phrase          -> note 105 on/off
power phrase    -> note 116 on/off
percussion      -> note 96 (playable) or 97 (sound only)
range shift     -> note 0, lyric shift -> note 1
```

Vocal notes that touch the next note are shortened by a 1/64 note (30 ticks at
TPB 480) to leave a gap. Note starts do not move. This covers 17,448 touching
pairs in the 129 charts. 817 of those pairs have notes 1/64 long or shorter;
those notes become one tick long and keep the largest possible gap, which is
shorter than 1/64. Gaps already under 1/64 that did not touch are left
unchanged. No vocal notes touch or overlap.

### Track names and JSON

The tool reads the `counts <name> E/M/H/X = a/b/c/d` lines in the notes dump
and gives a track the name whose counts agree. The Expert count may be up to
16 higher, because of the chord joins above. Result for `jeffbuckley_grace`:

```
track 0x07a710 guitar
  prefix 0..881: Powers 12, Solos 0, FaceOffPlayer1 0, FaceOffPlayer2 0,
                 FretPositions 181, ActiveInstrumentEvents 0
  Easy 384  Medium 575  Hard 892  Expert 1510
track 0x07f3ad rhythm
  prefix 0..886: Powers 12, FretPositions 182
  Easy 267  Medium 374  Hard 460  Expert 533
track 0x081e64 drums         Easy 604  Medium 885  Hard 1199  Expert 1539
track 0x08a3f0 four-lane pad 345/664/1030/1447
track 0x08f07c five-lane pad 327/720/1098/1563
```

The game counts do not name the last two tracks. The tool names them from
the lane bits they use: `0x0F` (lanes 1, 2, 4, 8) is a four-lane pad and
`0x1F` (lanes 1, 2, 4, 8, 16) is a five-lane pad. The names come from the
`FourLanePad` and `FiveLanePad` entries in the song manifest. Guitar, rhythm
and drum tracks use other lane bits (`0x3E` and the drum set), so the rule
cannot name them wrongly.

A track with one block that does not reach the end of its payload is not a
note track and is not printed.

With an output path, the tool writes only the guitar track, keyed by
difficulty:

```
{"Easy": [384 records], "Medium": [575], "Hard": [892], "Expert": [1510]}
```

If the counts name no guitar track, the tool writes no JSON and exits with 1.
A chart file with only one five-fret track (one six-list prefix) needs no
counts: the tool names it `guitar`.

### Writing a chart

`write_notes.py` turns a Clone Hero guitar chart into the four note blocks.

```
python ModKit/tools/write_notes.py <notes.mid> <out-prefix> [--wrap out.stsg] [--base songdata.bin]
```

It reads `PART GUITAR` and these note numbers: Easy 60-64, Medium 72-76,
Hard 84-88, Expert 96-100, in lane order Green, Red, Yellow, Blue, Orange.
It changes ticks to microseconds with the tempo map. A note length of 60 ticks
or less (1/8 of a beat) counts as a plain note, so its hold is 0. Notes at one
time with one hold become one chord record with the lanes or-ed. A note is a
HOPO when the gap to the last note is 161 ticks or less, the lane changes and
the note is not part of a chord.

It writes the six metadata lists too. `Powers` comes from note 116 (star
power phrases with a length). The other five lists are empty. The track payload
is the prefix followed by the four blocks. A difficulty with no notes is a
zero-count block (4 bytes), not a missing block.

Outputs:

| File | Contents |
|---|---|
| `<prefix>_blocks.bin` | the four note blocks |
| `<prefix>_prefix.bin` | the six metadata lists |
| `<prefix>_track.bin` | prefix + blocks (one complete track payload) |
| `<prefix>_notes.json` | the records as written |

With `--wrap` it writes an STSG file. Without `--base` that file has one track
and is for `decode_guitar.py`. With `--base <dumped song>` it is a full song
file: the base song with its guitar track replaced. It keeps the base album
art, sync track, beat map, other instruments and lip sync.

At the end it decodes its own blocks and prefix with the reader. A mismatch
exits with 1.

Result for `NF - The Search/notes.mid`:

```
Easy   records= 173 holds=   3 hopos=   0 first=10.000s last=203.000s bytes=896
Medium records= 208 holds=   3 hopos=   0 first=10.000s last=203.000s bytes=1070
Hard   records= 291 holds=  73 hopos=   0 first=10.000s last=203.000s bytes=1625
Expert records= 297 holds=  77 hopos=   0 first=10.000s last=203.000s bytes=1663
notes in PART GUITAR: 1477, in the lane ranges: 1311, skipped: 166
prefix 90 bytes: Powers 9, Solos 0, FaceOffPlayer1 0, FaceOffPlayer2 0,
                 FretPositions 0, ActiveInstrumentEvents 0
check ok: wrapped guitar track has 90 prefix bytes and 5254 note bytes
check ok: 969 records read back the same
```

The chart runs from 10.000 s to 203.000 s. `decode_guitar.py` reads the test
file back with the same prefix, the same four blocks and the same 969 records,
and its JSON is equal to `search_notes.json`.

The 166 skipped notes are numbers 42-47 (153), the star power phrases (116),
the solo marker (102) and the three force markers (66, 78, 90). This chart has
no gap of 161 ticks or less, so it has no HOPOs; every note is a strum.

`search_game.stsg` is the full The Search chart built by `build_search_chart.py`.
The game's own `Chart.LoadCompiled` reads it and reports `Powers=9` and the same
guitar note counts: Easy 173, Medium 208, Hard 291, Expert 297. The note times
are the same; the ticks use The Search's 120 BPM tempo.

A chart with only Expert notes gives Easy 0, Medium 0, Hard 0, Expert 8. The
game loader reads `search_empty.stsg` with those counts, so the zero-count
block is valid.

The native package builder below supplies the audio, manifest entry and table
row. The chart format and its track prefix are no longer a blocker.

## Ground truth from the game

`notes_<id>.txt` gives real values to match against the bytes, for example:

```
guitar expert notes=1506
0  tick=3840  us=3747888  mask=Green  count=1  style=Strum  sus=0/0
1  tick=4000  us=3904106  mask=Red    count=1  style=Hopo   sus=0/0
```

## Decrypting the shipped songs

`songs.pac` starts with a plaintext table at `0xA210C`: 128 records. Each record holds the id, the album-art MD5, the chart MD5, the chart offset and length, the audio MD5, and the audio offset and length. The data is encrypted with the game's AES-128-CBC scheme. The decryptor reads the key material for each file from the table, the node id hash and the song's album art.

The native path also needs two values that are not in the table:

- the node's 16-byte `_idHash`
- the song's album-art PNG

The plugin dumps these to `Mods/dump/idhashes.txt` and `Mods/dump/assets/<id>.png`.

For each file, the native decrypt takes:

```
salt = file MD5 (chart MD5 for the chart, audio MD5 for the bank)
iv   = idHash + file MD5
mask = iv buffer
asset = album-art PNG
```

### Scripts

| Script | What it does |
|---|---|
| `decrypt_pac.py [id ...]` | Decrypts all (or the named) charts and audio banks into `Mods/dump/charts`, `Mods/dump/audio` and `Mods/dump/art`, and checks every MD5. It reads the table directly from `songs.pac` and calls `AssetLoading.dll`. |
| `make_pac_keys.py` | Builds the per-song key table (id hash and two 1024-byte asset slices per song) from `songs.pac`, `Mods/dump/idhashes.txt` and `Mods/dump/assets`. |
| `parse_song_table.py` | Rebuilds `song_table.json` from the plaintext table in `songs.pac`. Optional; the decryptor parses the table itself. |
| `extract_stems.py <id> [folder]` | Splits one decrypted bank into its FSB5 stems as WAV files with the bundled vgmstream. Banks hold 1 to 6 stems. |
| `extract_all_stems.py` | Splits every bank in `Mods/dump/audio` into WAV stems with 6 workers, checks the file count and RIFF header, and writes `Mods/dump/stems_report.txt`. |
| `chart_report.py` | Checks all 128 STSG charts (header, album art, chart block, 10 track blocks) and writes `Mods/dump/charts_report.txt`. |
| `make_index.py` | Writes `Mods/dump/songs_index.csv`: song, chart size/tracks/ticks, art, audio, stream count, stem files, stem bytes and duration. |
| `export_notes.py` | Writes note-level JSON for all 128 charts to `Mods/dump/notes/<song>.json` and an index with note counts. |
| `export_clone_hero.py` | Builds Clone Hero / YARG folders in `Mods/clone_hero`: `notes.mid` with star power, Pro Drums, drum fills on notes 120-124 and `PART VOCALS` (lyrics, pitch notes and phrases), `song.ogg`, `guitar.ogg`, `bass.ogg`, `drums.ogg`, `vocals.ogg`, `album.png`, `stagetour.png`, `stagetour_white.png`, `song.ini`. Sets `charter` from manifest `Chart.Author`, imports difficulty ratings from manifest `Difficulty`, sets `icon = stagetour`, and sets `loading_phrase = Brought to you by Pteryla`. Includes The Search with its full guitar, bass, drums and vocal chart. |
| `convert_chart.py <notes.mid or notes.chart> <album> <out.stsg>` | Converts any Clone Hero / YARG MIDI or `.chart` chart to a full ten-track STSG chart with tempo, beat map, sections, drums, vocals, keys and an upright 512x512 cover. Also used by `build_search_chart.py` and `import_song.py`. |
| `import_song.py [folder]` | Converts a Clone Hero / YARG song folder (`notes.chart`, `notes.mid`, `song.ini`, `album.png`, audio) or a Rock Band `.con` package into a STSG chart and FSB5 bank, builds the manifest entry from `song.ini`, the `.chart` metadata or `songs.dta`, and writes `Mods/songs_custom.pac`. |
| `con_file.py <song.con>` | Reads Rock Band `.con` (Xbox 360 CON, LIVE or PIRS STFS) packages: extracts files, parses `songs.dta`, decrypts MOGG audio types `0x0B` to `0x10`, decodes `.png_xbox`/`.png_ps3` DXT album art with `hmx_image.py`, splits the channels into stem WAVs with ffmpeg, and makes temporary Clone Hero style folders for `import_song.py`. Rock Band 4 MOGG audio (type `0x11`) is rejected. |
| `mogg_crypto.py` | Decrypts Rock Band MOGG audio types `0x0B` to `0x10` to Ogg Vorbis for `con_file.py`. The key schedule follows the MIT-licensed Nautilus MOGG reader and MakeMogg research. |
| `hmx_image.py` | Decodes Rock Band `.png_xbox` and `.png_ps3` Xbox/PS3 DXT1/DXT3 album art textures to PNG for `con_file.py`. |
| `build_search_chart.py` | Builds `Mods/dump/search_game.stsg` from the supplied full The Search `notes.mid` with `convert_chart.py`: guitar, bass, drums, vocals, empty keys and the NF cover. Fills go in the drum `Activations` span list. |
| `pac_crypto.py` | Encrypts and decrypts song files and the manifest with the recovered package cipher. Also finds a song block in the manifest text. |
| `build_custom_pac.py` | Builds `Mods/songs_custom.pac`: valid encrypted manifest, table row, chart and 6-stream audio bank. Reads song metadata from `--meta` (or uses The Search values). Verifies the readback. |
| `validate_clone_hero.py` | Checks every built folder: required files, every source stem, star power count, note counts, drum note lengths and fills, vocal notes and gaps, lyrics, charter, difficulty ratings, icon tag, loading phrase, both icon copies, audio duration and chart end, plus the Clone Hero and YARG icon images, then writes `Mods/clone_hero/report.txt`. |

Example:

```
python ModKit/tools/decrypt_pac.py muse_starlight
python ModKit/tools/extract_stems.py muse_starlight
```

The latter writes `Mods/dump/stems/muse_starlight/{bass,count-in,drums,guitar,song,vocals}.wav`.

To split every song, run:

```
python ModKit/tools/extract_all_stems.py
python ModKit/tools/chart_report.py
```

### Note-level data and Clone Hero / YARG

```
python ModKit/tools/export_notes.py
python ModKit/tools/export_clone_hero.py
python ModKit/tools/validate_clone_hero.py
```

`Mods/dump/notes/<song>.json` holds every instrument track and all four
difficulties. Each note has its microsecond time, lane mask, lane names, hopo
flag and sustain length.

`Mods/clone_hero/<song>/` is a ready song folder for Clone Hero and YARG. Copy
a folder into the game's songs folder. Guitar becomes `PART GUITAR`, rhythm or
bass becomes `PART BASS`, drums become `PART DRUMS`, and a five-lane pad becomes
`PART KEYS`. Drums are Pro Drums: yellow, blue and green cymbals are plain
notes, and toms get marker 110, 111 or 112. Drum hits last a 1/64 note. Fills
use the game `Activations` spans and write notes 120-124 on all five lanes; if
an activation end has no note, the fill ends at the last drum note in the span.
`song.ini` sets `pro_drums = True`, `charter` to the names in manifest
`Chart.Author` (or the source ini for The Search), `icon = stagetour` and
`loading_phrase = Brought to you by Pteryla`.
Difficulty ratings come from the manifest `Difficulty` values (`Expert.Rating`
for instruments, `Rating` for Vocals), rounded to the nearest whole number:
- `diff_guitar`: `LeadGuitar` (`RhythmGuitar` when a lone five-fret chart has no
  `LeadGuitar` rating)
- `diff_bass`: `RhythmGuitar` (the second five-fret track is `PART BASS`)
- `diff_drums`: `Drums`
- `diff_drums_real`: `ProDrums` (hidden tutorial charts use `Drums`, because
  their manifest `ProDrums` value is a fixed placeholder 5)
- `diff_keys`: `FiveLanePad`
- `diff_vocals`: `Vocals`
- `diff_band`: highest present part rating, written only when the chart has
  more than one instrument part, counting vocals

Only diff keys for parts in the chart are written; absent parts are omitted.
Values are not clamped: the shipped ratings run from 1 to 16 (15.67 rounds to
16), so Clone Hero and YARG show values above 6 as numbers. This keeps the
game's own scale instead of the chart-spec 0 to 10 recommendation. The Search
uses the diff values from `nf_thesearch_source.ini` and its `song.ini`:
`diff_band=8`, `diff_guitar=3`, `diff_bass=3`, `diff_drums=5`,
`diff_drums_real=5` and `diff_vocals=8`. These are STAGE TOUR intensity
values: the game radar gives 2.774 for LeadGuitar, 3.485 for RhythmGuitar and
5.464 for Drums, and vocal rating 8 follows the same scale (the game's vocal
radar returns zero, so it is set by hand). The importer writes the values from
`song.ini` into the manifest `Difficulty` block.

No loose icon file was in the dump. `StageTour.exe` has a 256x256 colour Stage
Tour icon; `Mods/icons/clone_hero/stagetour.png` is that icon resized to
128x128 for Clone Hero. `Mods/icons/yarg/stagetour.png` is a pure white 256x256
icon made from the supplied transparent Stage Tour icon (visible pixels set to
RGB 255,255,255, alpha unchanged). Both icons are also copied into every song
folder as `stagetour.png` and `stagetour_white.png`. Copy the Clone Hero icon
to `Custom/Game Icons/stagetour.png` in the Clone Hero custom folder, and the
YARG icon to `custom/icons/stagetour.png` in YARG's save folder (on Windows
usually `%USERPROFILE%/AppData/LocalLow/YARC/YARG/release/custom/icons/`).
Neither game reads icons from song folders.

Star power phrases are the `Powers` lists at the start of the five-fret tracks
(times in microseconds). Each phrase becomes MIDI note 116 on and off events.
Clone Hero and YARG read note 116 as star power.

The vocal track becomes `PART VOCALS`: a text event for each syllable, a pitch
note for each point on the pitch curve, note 105 for each phrase, and note 116
for each vocal star power phrase. Pitch 0 is an unpitched (talkie) note; it is
written as note 60 with `#` on the lyric. A pitch change inside a syllable gets
the lyric `+`. Touching vocal notes are shortened by a 1/64 note so they never
touch. 95 pac folders have a vocal chart. The Search also has a full chart:
guitar, bass, drums and vocals. Its keys track is empty because the source
chart has no keys.

Every folder holds the full mix `song.ogg` and the stems of its bank:
`guitar.ogg`, `bass.ogg`, `drums.ogg` and `vocals.ogg`. The empty `count-in`
stream is skipped. Tutorials have no full mix; `song.ogg` is a mix of the stems
they do have. Four tutorials have no note data; their chart is empty.

Every folder also holds both icon copies: `stagetour.png` is the Clone Hero
icon and `stagetour_white.png` is the YARG icon. Both are copied from
`Mods/icons/clone_hero/stagetour.png` and `Mods/icons/yarg/stagetour.png`.
Games do not read these files from song folders, so copy them to the game icon
folders as described in `Mods/clone_hero/README.txt`.

The Search has one folder, `nf_thesearch/`, with the full mix, all four stems,
the full chart, the NF cover and the ini file. The chart has guitar, bass,
drums and vocals. Its keys track is empty because the source chart has no
keys. STAGE TOUR offers The Search in the guitar, rhythm, drums and vocal
sections. `build_search_chart.py` writes the game chart from the supplied
source MIDI, `export_clone_hero.py nf_thesearch` builds the YARG folder, and
`validate_clone_hero.py` checks it.

## Characters

Stage Tour character packs live in `Mods/Characters/<Pack>/`: `manifest.json`,
`model.bin` (SGTC v1) and `textures/*.png`. The Mod Kit plugin
(`CharacterPort.cs`) loads every pack, clones the `EldricVeyne` carrier
character (`Character.EldricVeyne.Default`), adds it to Collection > CHARACTERS
and swaps the spawned rig body and head meshes when the character is shown.
A pack can hold only a body or only a head; the plugin hides the carrier mesh
of the slot the pack does not replace.

### Rigging notes from the game binaries

The Stage Tour rig was read from the shipped `GameAssembly.dll` with
Il2CppDumper (metadata version 39) and Ghidra. The metadata type and method
dump gives the names and fields; `ModKit/tools/ghidra_scripts/DecompileRig.java`
renames the character functions and their callees from the metadata method
table (a TSV of RVA, name, signature) and decompiles them in a Ghidra project.
The functions that drive a character:

| Function | RVA | Role |
| --- | --- | --- |
| `CharacterCosmeticInfo.MoveAllChildrenToParent` | `0x4A1B770` | Moves the cosmetic children (model parts) under the character root |
| `CharacterRigTypeConfig.ApplyTo*Animator`, `Instantiate*IKRig` | | Applies the rig type's animator overrides and IK rig prefabs per role (guitarist, vocalist, drummer) |
| `CharacterAnimationDatabase.Initialize`, `TryGetCharacterEntry` | `0x49FC220`, `0x49FC5C0` | Builds the lookup of animation entries (CharacterName, RigType, menu clips) |
| `CharacterSelectionPersonaTemplate.Initialize` | `0x4A2B530` | Builds the Collection preview model under `Geometry`/`LOD_00` and its animator |
| `GuitaristPersonaTemplate.Initialize`, `VocalistPersonaTemplate.Initialize`, `DrummerPersonaTemplate.Initialize` | `0x4A2D500`, `0x4A2C760`, `0x4A2EF20` | Spawn the role persona model on the rig |
| `Persona.SetCosmetic`, `CosmeticInstance.MoveTo`, `CollectionsCosmeticSpawner.ShowCosmetic` | `0x4B14500`, `0x49FC7E0`, `0x491F030` | Select the cosmetic and show its instance in the Collection |

A character is defined by `CharacterCosmeticInfo`: a root, a `RigType`
(`FemaleAverage`, `MaleAverage`, `MaleLarge`, `MaleSmall`) and a
`CharacterRigTypeConfig` with the role IK rig prefabs, animator overrides and
drummer animation config. The spawned rig has two skinned mesh renderers,
`LOD00_Body` and `LOD00_Head`, on the carrier skeleton (`BodyBones` 64 bones,
`HeadBones` 16 bones in `converter_data/character_carrier.json`). Custom
authors clone the carrier cosmetic, reuse its animation entry and rig type,
and replace the two meshes with meshes weighted to the carrier bones. This is
what `CharacterPort.cs` does for every pack.

### Converting GHWTDE character mods

`convert_character.py` turns Guitar Hero World Tour Definitive Edition
character mods into Stage Tour character packs. A GHWTDE character mod folder
has a `character.ini` and a matching `.skin.xen` model with a `.tex.xen`
texture file under its `Content` folder. The script retargets the weighted
model to the Stage Tour MaleLarge carrier skeleton (`EldricVeyne`) and writes
`manifest.json`, `model.bin` (SGTC v1) and `textures/*.png`:

```
python ModKit/tools/convert_character.py --scan "DATA/MODS" [--library DIR] [--json]
python ModKit/tools/convert_character.py --convert "DATA/MODS" [--library DIR] [--replace]
```

`MODS_DIR` is the GHWTDE `DATA/MODS` folder. `--convert` adds new packs;
installed packs are skipped unless `--replace` is set. It needs Python 3 with
Pillow and the extracted data files
`converter_data/character_carrier.json` and
`converter_data/ghwt_rocker_skeleton.json` (not in this repository).

GHWTDE finger bones (`Bone_Hand_<Finger>_<Base|Mid|Top>_<L|R>`) map to the
carrier finger bones. The GHWTDE hand mesh is a complete hand at GHWT size and
pose, so `character_rig.fit_hands` moves the palm (wrist anchor to the carrier
wrist, knuckles to the carrier knuckles), maps each finger along its carrier
finger chain and rebuilds the finger weights along Finger1..Finger4 (joints
shared 50/50). The palm follows only the wrist bone. A wrist skin band between
the sleeve and the hand (a cuff part: at least 90 % Wrist and Elbow weights) is
stretched with the hand: its hand-side end follows the moved hand and its
sleeve-side end stays with the sleeve, so the wrist stays closed. The band is
split into rings along its axis in the source mesh (`_band_rings`); each ring
moves as one, the ring centres are spaced evenly from the sleeve end to the
hand end, and the rings turn to face the new band axis, so the band stays a
tube and does not fold. The hand and cuff normals and tangents are rebuilt
from the fitted geometry (`recompute_normals`), so the moved hand and band
shade smoothly. The GHWTDE
leg bones sit at the inner edge of the leg mesh, so `convert_character.py`
aims the Hip, Knee, Ankle and Toes offsets at the centre of the leg mesh
slice at each joint height (`_refine_leg_shifts`) instead of the GHWT bone
positions; this keeps the legs at the carrier leg bones and stops them from
spreading apart. After the model is fitted to the carrier,
`character_rig.apply_autofixes` also lowers the head so the chin sits at
`Head_M.y - 0.10`, widens the neck skin 15 % and blends the shirt shoulder cap
from Scapula to Shoulder with a smooth falloff on |x| (0.11 m to 0.19 m) so the
cap stays under the sleeve when the arm lowers and the collar and chest stay
still. The carrier torso (hip to neck) is longer than the GHWT torso, so a
shirt weighted to the torso bones stretches with it. `_fit_shirt_length` in
`convert_character.py` finds the shirt parts (body parts weighted to the upper
torso bones that span the torso in the source) and scales their torso vertices
below the shoulder line so the shirt keeps its source length relative to the
body height; sleeve and lower-leg vertices stay on the carrier limbs, the hem
stays below the top of the leg parts, and the shirt normals are rebuilt.

### Importing a model (auto-rig)

`import_character.py` builds the same kind of pack from a model that was never
made for Stage Tour:

```
python ModKit/tools/import_character.py --import MODEL [--name NAME] [--library DIR] [--replace] [--json]
```

`MODEL` can be:

- a skinned or static `.glb` / `.gltf` file,
- a static `.obj` file (with its `.mtl` and texture files next to it),
- a folder that holds one model file,
- a GHWTDE mod folder with `character.ini` (passed to `convert_character.py`).

The importer fits the model to the carrier rig and writes a normal character
pack in `Mods/Characters`:

1. Orientation and placement: glTF and OBJ are right-handed (a model facing
   +Z has its left side at +X) while the carrier rig has its left side at -X.
   Node transforms are baked into the geometry, the model is mirrored on X
   (face winding reversed), then scaled to 1.96 m, set on the ground and
   centred on the carrier axis. OBJ models that are taller in Z than in Y
   (Blender Z-up export) are rotated first.
2. Skinned models: source joints are matched to the carrier bones by name
   (Mixamo `mixamorig:*` including Spine/Spine1..3, LeftLeg, toes and fingers;
   Unity, Unreal, Blender and VRM/Daz-style names; plain names such as `hips`,
   `spine1`, `left_arm`, `hand_l`). Inverse bind matrices are used when
   present. Each joint keeps its own offset to its carrier bone and rotates
   its bone direction onto the carrier direction, so a short or tall source
   skeleton is remapped bone by bone and stays closed at weight boundaries;
   several source joints can share one carrier bone. Joints with no name match
   fall back to the nearest carrier bone. Vertices weighted mostly to `Head_M`
   go to the head slot, the rest to the body slot.
3. Static models: every vertex gets geometric auto-weights
   (`character_rig.auto_weight_static`) from the nearest limb chain: arm and
   finger bones for the arms, leg bones for the legs, spine and neck for the
   torso. Head-slot vertices (above the collar and near the head axis) blend
   between `Neck_M` and `Head_M`.
4. Both paths then run the same auto-fixes as the GHWTDE converter: neck
   length and the shoulder blend. The hand geometry fit is skipped because
   imported hands are already retargeted or auto-weighted to the carrier hand.

`--name` sets the display name (default: file name), `--replace` rebuilds an
existing `Imported_<Name>` pack, and `--json` prints the result for scripts.
The tuning constants (`NECK_CHIN_DROP`, `NECK_WIDEN`, `SHOULDER_BLEND_*`,
`FINGER_*`) are at the top of `character_rig.py`; `LEG_GHWT` is just above
`_refine_leg_shifts` in `convert_character.py`.

## Converting a custom track

The installed converter is `StageTourConverter.exe` (source: `convert_song.py`).
It is self-contained and needs no Python install. It adds a Clone Hero / YARG
song folder or a Rock Band `.con` package to `Mods/songs_custom.pac`, selects
that package in `Mods/native_pac.txt`, and has modes to list, remove and merge
tracks:

```
ModKit\tools\StageTourConverter.exe <song folder | song.con> [--out PATH]
    [--work DIR] [--fresh] [--host ID] [--no-activate] [--chart PATH]
    [--album PATH] [--stems DIR]
ModKit\tools\StageTourConverter.exe --list [--json] [--out PATH]
ModKit\tools\StageTourConverter.exe --remove HOST [--out PATH]
ModKit\tools\StageTourConverter.exe --merge OTHER.pac [OTHER.pac ...] [--out PATH]
ModKit\tools\StageTourConverter.exe --scan-instruments MODS_DIR [--library DIR] [--json]
ModKit\tools\StageTourConverter.exe --convert-instruments MODS_DIR [--library DIR] [--replace]
```

`--pac` picks the base `songs.pac` (default
`StageTour_Data/StreamingAssets/songs.pac`).

`--scan-instruments` and `--convert-instruments` handle Guitar Hero World Tour
Definitive Edition instrument mods (`convert_instrument.py`). `MODS_DIR` is the
GHWTDE `DATA/MODS` folder; the default library is `Mods/Instruments`. Only
GHWTDE mods work: a folder with `instrument.ini`, a `.skin.xen` model and a
`.tex.xen` texture file. Installed packs are skipped unless `--replace` is set,
which rebuilds `model.bin` and `textures` in matched packs and keeps their
`manifest.json` and `src` folder. `--json` prints the scan result for the
launcher.

The exe bundles a Python runtime, Pillow, cryptography and `converter_data`.
It decodes audio with the bundled `ModKit/tools/bin/ffmpeg.exe` (or with
`STAGE_TOUR_FFMPEG`, or `ffmpeg` in `PATH`). License notices for the bundled
components are in `ModKit/tools/THIRD-PARTY-NOTICES.txt` and
`ModKit/tools/licenses`. The `.py` files are the converter
source; running them directly needs Python 3 with Pillow and cryptography.
Build the exe with `python Installer/build_converter.py`; `Installer/build.py`
does it when the exe is missing or older than its sources. It finds
`notes.chart`, `notes.mid` (or `song.mid`/`notes.midi`), reads `song.ini` when
present, looks for album art (`album.png`, `album.jpg`, `cover.png` or
`folder.jpg`) and needs song audio. MIDI charts and Clone Hero / YARG `.chart`
files are both supported. For `.chart` files, open notes (lane 7) become green
notes, forced and tap modifiers (lanes 5 and 6) are skipped, drum toms and
cymbals follow the cymbal modifiers, drum fills become fill spans, and lyrics
become unpitched (talkie) vocal notes because `.chart` files have no vocal
pitch track. If no album art exists, it makes a simple placeholder cover.

Rock Band `.con` packages with STFS magic `CON `, `LIVE` or `PIRS` work by
giving the `.con` file as the song source. `con_file.py` extracts the package
with its STFS file table and SHA-1 block chains, reads `songs.dta`
(`name`, `artist`, `album_name`, `genre`, `year_released`, `preview`,
`song_length`, `rank`, `tracks`, `crowd_channels`, `vols`, `midi_file` and
`mogg_file`), copies the chart and album art, splits the MOGG channels into
`song`, `guitar`, `bass`, `drums`, `vocals`, `keys` and `crowd` WAV stems, and
builds a `song.ini` with difficulty tiers from the Rock Band ranks. Every song
in the package is converted in turn. MOGG files can be a plain `OggS` stream,
type `0x0A` or encrypted types `0x0B` to `0x10`; the converter decrypts those
with `mogg_crypto.py` and splits the channels into stems. Stereo channel
pairs are averaged into mono stems so full-scale audio does not clip. Album
art stored as `.png_xbox` or `.png_ps3` DXT textures is decoded to PNG by
`hmx_image.py`. Rock
Band 4 MOGG audio (type `0x11`) is not supported: the converter stops with a
clear error. For those, use an unencrypted `.con`, a Clone Hero / YARG folder,
or pass `--stems DIR` with the song audio (single-song `.con` only).
`--chart` and `--album` also override the chart and art for a single-song
`.con`. A folder that already holds `songs.dta` is read as an extracted `.con`.

Audio follows the YARG / Clone Hero stem names. In normal YARG folders `song`
is the background music and plays together with the stems:

- `guitar` goes to the guitar stream; `rhythm` fills a missing bass, else a
  missing guitar. If both guitar and bass exist, `rhythm` mixes into the `song`
  stream so the audio layer is kept.
- `drums` or numbered `drums_1..drums_4`: numbered drums win and are mixed into
  the drums stream.
- `vocals` or numbered `vocals_1..vocals_2` (and higher numbers): numbered
  vocals win and are mixed into the vocals stream.
- `song`, `keys` and `crowd` are mixed into the `song` stream without scaling.
  The game fades the other streams in and out.
- `count-in` is kept when present; a missing `count-in` becomes half a second
  of silence.
- A folder with one audio file (any supported name) uses it as the full mix in
  the `song` stream. Files named `preview.*` are ignored, and when the same
  stem exists in several types the first type in this order wins: `.opus`,
  `.ogg`, `.mp3`, `.wav`, `.aiff`, `.aif`, `.flac`, `.m4a`, `.aac`.

Note: the dev folders in `Mods/clone_hero` made by `export_clone_hero.py`
hold a synthesized full-mix `song.ogg` plus the stems. Do not use those
tutorial folders to check stem mixing; their `song.ogg` is not background
audio.

Each conversion adds the track to the next free hidden tutorial slot. One
package holds 29 tracks. Converting the same Name and Artist again replaces
that track. The manifest entry uses `song.ini` (name, artist, album, genre,
year, charter, preview times, `diff_*` ratings). Generated `.stsg`, `.fsb` and
metadata JSON files go to `Mods/convert/<folder name>` by default. The
template files (`manifest.json`, `idhashes.txt`, 29 tutorial host PNGs and
default package art) live in `ModKit/tools/converter_data`, so conversion does
not need the analysis files in `Mods/dump`. The Mod Launcher **Convert track**
tab runs the bundled converter, shows its log, lists the tracks, and can remove
or import tracks. Use `--no-activate` to keep `Mods/native_pac.txt` unchanged.
`--remove HOST` deletes the track in that slot; removing the last track deletes
the package file and clears `Mods/native_pac.txt` when it points there.
`--merge` adds tracks from other packages (copies a track that keeps its slot,
re-encrypts it if the slot is taken) and skips tracks already in the package
by Name and Artist.

## Importing a Clone Hero / YARG song

`import_song.py` is the importer source behind `StageTourConverter.exe` (the
exe runs it for a song folder). It turns one Clone Hero / YARG song folder into
a STAGE TOUR track and adds it to the package. It uses the same checks and
defaults as `convert_song.py`; its `--data-dir` selects the template folder
(`ModKit/tools/converter_data` when present, else `Mods/dump`) and
`--no-activate` skips writing `Mods/native_pac.txt`. The commands below run the
source scripts directly (development only: Python 3 with Pillow and
cryptography, and `ffmpeg` at `ModKit/tools/bin` or in `PATH`):

```
python ModKit/tools/import_song.py Mods/clone_hero/nf_thesearch
python ModKit/tools/import_song.py <song folder | song.con> [--chart PATH]
    [--album PATH] [--stems DIR] [--out PATH] [--host ID] [--fresh]
    [--data-dir DIR] [--no-activate]
```

The folder needs a chart (`notes.chart`, `notes.mid` or `song.mid`) and song
audio. `song.ini` and album art are optional; without album art it makes a
placeholder cover. A `.con` file is prepared by `con_file.py` first, and every
song in the package is imported. `--stems`, `--chart` and `--album` work only
when the `.con` has one song.
The audio rules are the same as above: all found YARG
stems go into the bank, and one audio file becomes the full mix. A missing
`count-in` becomes half a second of silence. `--host` picks a hidden tutorial
row; without it the next free row is used, or the track with the same Name and
Artist is replaced. `--fresh` drops old custom tracks and starts a new package
from `songs.pac`. `--stems` picks another audio folder (for
example the WAV stems in `Mods\dump\stems\nf_thesearch`). `--chart` (or
`--midi`) picks another chart file, for example the source MIDI that also
holds the `[section ...]` EVENTS track. `--work` keeps the generated `.stsg`, `.fsb` and
metadata `.json` in `Mods\dump\import`.

`convert_chart.py` writes the chart's ten tracks in this order:

| Track | Source |
|---|---|
| 0 tempo | MIDI tempo map and time signatures |
| 1 beat map | one entry per beat, measure starts marked 0, others 1; 412 beats for The Search at 120 BPM |
| 2 sections | `[section Name]` text events from any track (empty when the MIDI has none) |
| 3 venue | 32 zero bytes, the empty form the tutorials use |
| 4 guitar | `PART GUITAR` or `T1 GEMS` |
| 5 bass | `PART BASS` or `PART RHYTHM` |
| 6 drums | `PART DRUMS`, Pro Drums mapping with tom markers 110-112 and fills on notes 120-124 |
| 7 vocals | `PART VOCALS` lead part: lyrics, pitch spline, phrases, power phrases, percussion |
| 8 four-lane pad | empty (Clone Hero has no four-lane key track) |
| 9 five-lane pad | `PART KEYS`, prefix `Powers` span list + empty list, lane bits 1-16 |

A missing part becomes an empty track payload, as in the shipped tutorial
charts. The converter reads its own output back with `decode_guitar.py` and the
vocal reader, and checks every note count.

Album art is loaded with Pillow and rotated with `ImageOps.exif_transpose`, so
JPEG EXIF rotation does not turn a cover on its side. It is resized to 512x512
and saved upright as a PNG at byte 56 of the STSG file. The game's own
`SongNode.LoadAlbumArt` reads that PNG. The old hook path decoded PNG rows top
to bottom into Unity's bottom-to-top `SetPixels32` array, which made the cover
upside down; `CustomSongData.StartCover` now reverses the rows.

`import_song.py` builds the manifest entry from `song.ini`: `name`, `artist`,
`album`, `genre`, `year`, `charter` (as `Chart.Author`), `preview_start_time`,
`preview_end_time`, `album_track` and the `diff_*` ratings. Genre tokens are
split on `/`, `,` and `;`, then mapped to tags the game catalog knows (for
example `Hip-Hop` to `Hip Hop`, `Rap` to `Rap Rock`, unknown styles to `Rock`).
An unknown tag keeps the entry out of the library list. `diff_guitar` maps
to `LeadGuitar`, `diff_bass`/`diff_rhythm` to `RhythmGuitar`, `diff_drums` to
`Drums`, `diff_drums_real` to `ProDrums`, `diff_vocals` to `Vocals` and
`diff_keys` to `FiveLanePad`. Only instruments present in the chart get a
rating block. `AudioStart` is the first note time in ms, `SongLength` is the
bank length, and `BPM` is the first tempo. The bank is 44.1 kHz mono PCM16 in
the same `bass, count-in, drums, guitar, song, vocals` stream order as the
shipped banks.

Known limit: `import_song.py` does not apply the Clone Hero `delay` sync tag
(or an older `offset` tag) in `song.ini`. A folder with a non-zero value needs
its chart or audio realigned before import.

## Playback inside STAGE TOUR

The mod plays a full custom package through the game's own loader. The package
is `Mods\songs_custom.pac`; `Mods\native_pac.txt` holds its name. When that
flag file exists, `ModKit\NativePac.cs` patches `SongManager.LoadRoutine.Begin`
to set `_builtInPath` to the package. The old decrypt hooks and node patches
stay off. The vanilla `StageTour_Data\StreamingAssets\songs.pac` is never
changed.

### Package format

```
header (44 bytes)
  0..7    magic / version
  8..23   MD5 of the default package art PNG
  24..39  MD5 of the plain manifest
  40..43  u32 manifest cipher length (663776)
44..      encrypted manifest (663776 bytes)
0xA210C   song table
```

The plain manifest is 663761 bytes, padded with trailing spaces. This keeps the
manifest cipher at 663776 bytes and keeps the table at `0xA210C`.

The manifest and song files use the recovered cipher (`pac_crypto.py`):

- Manifest: `pb_salt = MD5(plain manifest)`, IV =
  `278f196f2c802b8fc1e119965b68fceb`, asset = the 447895-byte default package
  art.
- Song file (chart or audio): `pb_salt = MD5(plain file) XOR id_hash`, IV =
  `id_hash`, asset = the song's album-art PNG.
- Key: `W = nibble_swap(FIXED8) + nibble_swap(SHA256(slice)) + FIXED32 +
  nibble_swap(magic_le || version_le)`, where
  `offset = (sum(pb_salt) * (len(asset) - 1024)) >> 12` and
  `slice = asset[offset:offset+1024]`. The password is uppercase hex. The AES
  key is `PBKDF2-HMAC-SHA256(password, pb_salt, 10000)[:16]`. Encryption is
  AES-128-CBC with PKCS7 padding.

The song table is plaintext: `u32 count` (128), then per row:

```
u8 idLen | id | artMD5 (16) | chartMD5 (16) | chartPos (u64) | chartLen (u32)
| audioMD5 (16) | audioPos (u64) | audioLen (u32)
```

### Builder

`python ModKit/tools/build_custom_pac.py` adds one track to
`Mods\songs_custom.pac` from the vanilla `songs.pac` and these inputs:

- `--chart` - plain STSG chart (default `Mods\dump\search_game.stsg`)
- `--audio` - plain FSB5 bank, up to 6 streams: bass, count-in, drums, guitar,
  song, vocals (default `Mods\dump\nf_bank.fsb`)
- `--manifest` - plain vanilla 663761-byte manifest (default `manifest.json` in
  `--data-dir`)
- `--meta` - optional song metadata JSON from `import_song.py`; without it the
  builder uses The Search values
- `--data-dir` - folder with `manifest.json`, `idhashes.txt`,
  `decrypt\asset_1_447895.png` (default package art) and `assets\<host>.png`
  (host cipher art); default `ModKit\tools\converter_data` when present, else
  `Mods\dump`
- `--host` - hidden tutorial row to use (default: next free row, or the row
  that holds the same Name and Artist)
- `--fresh` - start a new package from the base `songs.pac` (drops old custom
  tracks)

`converter_data` ships the manifest template, `idhashes.txt`, the default
package art and 29 small tutorial host PNGs. The three large tutorial PNGs
(`tut_L_A_2-Anchoring`, `tut_D_B_3-Kicks`, `tut_D_P_2-Accenting`) are left
out, so one package holds up to 29 custom tracks. Slot order starts with
`tut_D_B_1-Single_Pads`, then the other 28 rows in manifest order. The
manifest key `tut_D_A_2-Expert+` is written as `tut_D_A_2-Expert\u002B` in the
template; `pac_crypto.find_block` accepts JSON-escaped keys.

The builder replaces the manifest entry and table row for the chosen hidden
tutorial row. It keeps the host id and table art MD5 so the game still finds
the cipher asset. It writes:

- Song: metadata from `--meta` (default: The Search / NF, album The Search,
  genres Hip Hop and Rap Rock, year 2019, length 205953 ms, BPM 120, visible).
- Chart: hashes = base64 MD5 of the plain chart and bank, FileSize = plain
  chart size + plain bank size, preview and audio start from `--meta`.
- Difficulty: instrument blocks from `--meta` with one rating per instrument
  (default: guitar 3, rhythm 3, drums 5, Pro Drums 5, vocals 8, band 8, keys
  empty). Whole-number ratings are stored as integers.
- Encrypted chart and bank written after the base data at 16-byte aligned
  offsets; the table row gets their MD5s, positions and cipher lengths.
- Re-encrypted manifest and new header manifest MD5.
- Each rebuild copies kept track data lower in the file, appends new tracks,
  truncates at the new end and rewrites the header, manifest and table. Old,
  replaced and removed tracks leave no cipher data behind.

The builder reads the package back and checks the manifest JSON (base rows
except the custom rows), table fields, offsets and decryption of new tracks.
If the package does not exist, the builder copies `songs.pac` first (about
3 GB free space needed). Old one-track packages from version 1.0 have the
same layout and read as custom entries. `--merge` copies a track that keeps
its slot, or decrypts it and re-encrypts it into a free slot with the target
host art; tracks with the same Name and Artist as one already in the package
are skipped. When the last track is removed, the package file is deleted.

### Verified result

- `SongManager.LoadRoutine` finishes with the custom package. All 128 rows
  load. `Mods\songcache.txt` lists `The Search  NF  tut_D_B_1-Single_Pads` at
  87/128, and `Mods\census.txt` shows `inList yes inNodes yes lengthMs 205953`.
- `AUTOCHECK CHART: sections=9 guitar=297 bass=522 drums=354 fourpad=0 fivepad=0
  vocals=True` shows the game's own chart loader accepts the rebuilt chart.
- The library scrolls to the row and shows it. `AUTOCHECK OK: The Search / NF at
  index 93`, `AUTOCHECK VISIBLE: 1 row(s) read The Search / NF`, and the labels
  read The Search / NF. `Mods\shot3.png` shows the library card with The Search
  cover upright, not the old Grace art and not upside down.
- With `Mods\play_test.txt`, gameplay loads the native package:
  `audioflow gameplay watch: started=True ... audio=tut_D_B_1-Single_Pads/205953ms
  ready=True playing=True pos=... handles=6 chart=True`. Song time and audio
  position advance together.
- No decrypt hooks or node patches run in native mode (`hook_calls=0`). The
  auto check report shows `playback=playing`, `playback_handles=6` and
  `playback_chart=True`.
- The chart-only test on the converted keys chart `12stones_goldenchild` logs
  `AUTOCHECK CHART FILE: conv_keys.stsg => sections=0 guitar=799 bass=728
  drums=825 fourpad=0 fivepad=885 vocals=True`. The game's parser accepts every
  track, including the five-lane pad track.
- A manifest `Genre` value the catalog does not know keeps the entry out of the
  visible library list. `import_song.py` maps Clone Hero genres to catalog tags
  (`Hip-Hop/Rap` becomes `Hip Hop` and `Rap Rock`).

To test by hand, write `songs_custom.pac` in `Mods\native_pac.txt`, create
`Mods\autocheck_on.txt`, and create `Mods\play_test.txt` to start The Search
from the library. `bash run_test.sh` builds the plugin, starts the game and
prints the report.

## Ghidra analysis of the audio gate

Ghidra 12.2 is at `C:\ghidra_rea\ghidra_12.2_PUBLIC` and the JDK at
`C:\ghidra_jdk25`. `ghidra_scripts/DecompileAt.java` decompiles functions by
address:

```
mkdir -p Mods/dump/ghidra_game
JAVA_HOME='C:\ghidra_jdk25' C:/ghidra_rea/ghidra_12.2_PUBLIC/support/analyzeHeadless \
    Mods/dump/ghidra_game game -import GameAssembly.dll -noanalysis \
    -scriptPath ModKit/tools/ghidra_scripts \
    -postScript DecompileAt.java 184adcc80 184ab4d70
```

Later runs use `-process GameAssembly.dll` with the same script and addresses.

Findings:

- `GameAssembly.dll` RVA `0x4ADCC80` is `SongNode.LoadAudioFile`. It passes the
  node's audio position and cipher length to the native
  `InitReencryptionStream`, then returns 0 when that call returns 0.
- The thunk at RVA `0x4AB4D70` resolves the native export. At runtime the
  pointer at `GameAssembly+0x7F67020` is `AssetLoading.dll+0x1F40`.
- `AssetLoading.dll` is packed with Themida (there is a `.themida` section and
  the export bytes are not valid code). Ghidra cannot read the pair check from
  the file. `dump_module.py` dumps the loaded module in read-only mode; the
  unpacked bytes at `+0x1F40` are still a Themida VM stub, so the check stays
  hidden.

The visible loader has no other check. The native module rejects another
song's offset and length on this row. It accepts the row's own manifest record
and its own files.

Earlier hook tests put another song's offset and length on the host node and
served a patched bank through `DecryptFresh`. That path hit the pair check and,
on start, crashed in `coreclr.dll` (`0xC0000005`). The native package avoids
both: the row points at its own appended chart and bank, and the manifest
hashes, sizes and metadata match those files. The old hooks stay off when
`Mods\native_pac.txt` exists.

The Themida slots are not stable. The native export stubs in `AssetLoading.dll`
move in different runs, so the pair check cannot be read at rest. This no
longer matters because the package builder keeps every row and manifest record
consistent with the files it appends.

Tools used:

| Script | What it does |
|---|---|
| `ghidra_scripts/DecompileAt.java` | decompiles functions by address, with optional callees |
| `dump_module.py` | read-only dump of a loaded module, for packed code |
| `read_ptr.py` | reads a pointer from a running module |
| `make_bank.py <stems> <out> [rate]` | builds an FSB5 bank; the rate table was checked with vgmstream |
| `pad_bank.py` | pads a bank to a vanilla cipher length and fixes the FSB data size |
| `make_bank_mpeg.py <stems> <out> [len]` | two-stream FSB5 MPEG bank padded to the host pair length |
| `dump_slots.py` | reads the packed module and the Themida slot targets |
