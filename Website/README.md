# Stage Tour Definitive Edition website

The site is static HTML/CSS/JS in `public/`, served by the Cloudflare Worker in
`worker.js`. The Worker serves the files and handles `GET /download` from the
R2 bucket bound as `FILES` (object key `StageTourDefinitiveEdition-Setup.exe`).
It also supports single-range requests so a download can resume.

- Site ID: saved in `.site-id`.
- Live preview: https://stage-tour-definitive-edition-vsckf2-preview.freebuff.site
- Live production: https://stde.freebuff.site
- The old generated production address
  (https://stage-tour-definitive-edition-vsckf2.freebuff.site) redirects to the
  short address. Preview keeps its own generated address.
- Pages: `/` (`public/index.html`) and `/disclaimer` (`public/disclaimer.html`).
  The home page has an `#updates` release-notes section. Add a new entry at
  the top of `.updates-list` when a new version is released.
  With the default Workers static assets setting, Cloudflare serves `.html` files
  without the extension, so `/disclaimer.html` redirects to `/disclaimer`. If the
  installer payload or converter behavior changes, re-check the wording in
  `public/disclaimer.html` and its "Last updated" date.
- Deploy manifest: `manifest.json` (`entrypoint: worker.js`, assets: `public/`).

## Local preview

```
node Website/dev-server.mjs
```

Open `http://127.0.0.1:8787`. The dev server fakes `/download` from
`Installer/dist/StageTourDefinitiveEdition-Setup.exe`.

## Logo and icons

The supplied logo is in `Installer/logo-source.webp`. Run
`python Installer/make_logo_assets.py` to rebuild the site logo, favicon and the
Windows icon files from it (needs Pillow).

## Rebuild the installer and site metadata

```
python Installer/build.py
```

This builds the plugin, publishes the self-contained Mod Launcher, packs the
payload, builds `Installer/dist/StageTourDefinitiveEdition-Setup.exe`, and writes
`Website/public/version.json` with the version, size and SHA-256 shown on the
download card. After a rebuild, upload the new Setup.exe to the R2 bucket as
`StageTourDefinitiveEdition-Setup.exe` and deploy `manifest.json` again. Preview and
Production each have their own R2 bucket, so upload to both environments. The upload
uses a temporary upload worker that checks a random token in `Website/.upload-token`:
deploy it, upload, deploy `manifest.json` again, then delete the temporary files and
the token.
