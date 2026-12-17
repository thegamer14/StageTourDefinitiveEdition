#!/usr/bin/env python3
"""Rebuild Mods/dump/song_table.json from the plaintext table in songs.pac."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from decrypt_pac import DUMP, read_song_table  # noqa: E402

rows = read_song_table()
path = os.path.join(DUMP, 'song_table.json')
with open(path, 'w') as f:
    json.dump(rows, f, indent=1)
print('wrote %d songs to %s' % (len(rows), path))
