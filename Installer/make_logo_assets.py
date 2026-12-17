#!/usr/bin/env python3
"""Make the Stage Tour Definitive Edition logo assets from the source image.

Source: Installer/logo-source.webp (1254x1254, transparent background).
Outputs:
  Website/public/assets/icon.png       square emblem for the site header and footer
  Website/public/assets/favicon.png    64x64 browser icon
  Website/public/assets/logo.webp      full logo (emblem + DEFINITIVE EDITION)
  Installer/logo-mark.png              emblem for the launcher and Setup windows
  Installer/icon.ico                   multi-size Windows icon
"""
import os

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..'))
SOURCE = os.path.join(HERE, 'logo-source.webp')
ASSETS = os.path.join(ROOT, 'Website', 'public', 'assets')

# The subtitle bar ("DEFINITIVE EDITION") starts below the main emblem.
EMBLEM_BOTTOM = 1086
ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def crop_alpha(image):
    box = image.getchannel('A').getbbox()
    if not box:
        raise SystemExit('logo image is empty')
    return image.crop(box)


def add_padding(image, pad):
    out = Image.new('RGBA', (image.width + pad * 2, image.height + pad * 2), (0, 0, 0, 0))
    out.alpha_composite(image, (pad, pad))
    return out


def main():
    source = Image.open(SOURCE).convert('RGBA')
    width, height = source.size
    if height <= EMBLEM_BOTTOM:
        raise SystemExit('unexpected logo source size')

    # Full logo with a small transparent margin.
    full = crop_alpha(source)
    full = add_padding(full, round(max(full.size) * 0.025))
    full.thumbnail((720, 720), Image.LANCZOS)
    os.makedirs(ASSETS, exist_ok=True)
    full.save(os.path.join(ASSETS, 'logo.webp'), 'WEBP', quality=92, method=6)

    # Emblem only, centred on a square canvas for icons.
    emblem = crop_alpha(source.crop((0, 0, width, EMBLEM_BOTTOM)))
    pad = round(max(emblem.size) * 0.03)
    emblem = add_padding(emblem, pad)
    side = max(emblem.size)
    square = Image.new('RGBA', (side, side), (0, 0, 0, 0))
    square.alpha_composite(emblem, ((side - emblem.width) // 2, (side - emblem.height) // 2))

    icon = square.resize((256, 256), Image.LANCZOS)
    icon.save(os.path.join(ASSETS, 'icon.png'), 'PNG', optimize=True)
    favicon = square.resize((64, 64), Image.LANCZOS)
    favicon.save(os.path.join(ASSETS, 'favicon.png'), 'PNG', optimize=True)

    mark = square.resize((128, 128), Image.LANCZOS)
    mark.save(os.path.join(HERE, 'logo-mark.png'), 'PNG', optimize=True)

    ico_path = os.path.join(HERE, 'icon.ico')
    icon.save(ico_path, format='ICO', sizes=ICO_SIZES)

    for path in [
        os.path.join(ASSETS, 'logo.webp'),
        os.path.join(ASSETS, 'icon.png'),
        os.path.join(ASSETS, 'favicon.png'),
        os.path.join(HERE, 'logo-mark.png'),
        ico_path,
    ]:
        print('%s: %d bytes' % (os.path.relpath(path, ROOT), os.path.getsize(path)))
    print('logo.webp size:', full.size)
    print('icon.ico sizes:', sorted(Image.open(ico_path).info.get('sizes', [])))


if __name__ == '__main__':
    main()
