<!-- SPDX-License-Identifier: MPL-2.0 -->
# App icons and display names

Your application owns its artwork. Keep it in your app repository and include
it in the signed `.nbt` package. NBT Manager 0.27.2 and phone app 0.8.0 display
packaged artwork in their app and installation screens.

## Prepare the artwork

A suggested layout in your repository:

```text
release/
  package.args
  icon.svg
  icon.png
  ICON-LICENSE.md
```

`icon.svg` is an optional editable source. The package uses `icon.png`:

- Exactly **256 × 256 pixels**, non-interlaced, **8-bit RGBA** (PNG color type 6).
- At most **128 KiB** (131,072 bytes).
- A plain PNG export: omit embedded ICC profiles, text metadata and animation.
  Palette, grayscale and RGB-only exports must be converted to RGBA.
- Transparency is supported. Make the artwork readable on the Manager's app
  tile background.

Keep the PNG under `release/`: the signing job checks out that directory from
your pinned source commit. Commit the source artwork and its licence too;
`ICON-LICENSE.md` should identify the author, licence and any attribution needed
when distributing the icon with the application and on the website.

## Include it in the package

Add to the existing `release/package.args`, one argument per line:

```text
--icon
release/icon.png
--name
Clock
```

Paths are relative to the **app repository root**, even when `package.args`
is in a subdirectory. `--name` is 1–64 printable ASCII characters without
leading or trailing spaces. Use the same display name as your community entry
(`apps/<id>.json` limits that name to 40 characters). The package's `--app`
remains its existing id.

The community workflow already uses an icon-capable packager. It adds
`nbt/icon.png` and `nbt/name.txt` to the signed asset archive automatically;
leave these reserved paths out of any asset directory you supply yourself.
Artwork and name follow the app's normal update, rollback and removal lifecycle.
Packages without an icon still install and use a letter fallback.

## Check before submitting

The [Manager packager](https://github.com/NBTFoundry/manager/blob/v0.27.2/tools/package.py)
validates the PNG's format, checksums and pixel data, the display name, and the
complete package. With a checkout of Manager 0.27.2 or later beside your app,
run it from your app repository with your own test key and built payload:

```sh
python3 ../manager/tools/package.py @release/package.args \
  --version 1.0.0 --sequence 1000000 \
  --key /path/to/your-test-private.pem \
  --output /tmp/clock-1.0.0.nbt build/nbt-clock.so
```

Use your application's version, sequence and payload path. For a test key and
installation instructions, see the template's
[Your own key](https://github.com/NBTFoundry/template#your-own-key).
The packager rejects unsupported PNG exports and manifests larger than 2 KiB;
when adding artwork to a nearly full manifest, shorten descriptive text while
preserving required attribution and capability declarations.

Commit the PNG, licence and package arguments, then update the submitted
`commit` and `version` in `apps/<id>.json`. A changed icon needs a new application
release so the package and catalog keep matching artwork. The pull request
check builds the app without signing; the release signing step packages and
validates the icon again.

## Website and phone catalog

A maintainer lists the application in
[the website's apps.json](https://github.com/NBTFoundry/NBTFoundry.github.io/blob/main/apps.json).
Keep `repo` pointing to the community releases and add `iconSource`:

```json
{
  "id": "clock",
  "repo": "NBTFoundry/community-apps",
  "name": "Clock",
  "summary": "A clock on the iDrive screen.",
  "license": "MPL-2.0",
  "category": "tool",
  "iconSource": "release/icon.png"
}
```

`iconSource` belongs to the website entry; the community submission JSON keeps
its existing fields. The catalog reads `apps/clock.json` at the community
release tag (`clock-v1.0.0`), then copies `release/icon.png` directly from that
entry's author repository and exact source commit. It publishes the copied PNG
and its SHA-256 in `catalog.json` for the website and phone app. It does not
extract artwork from `.nbt` files or follow the author's current branch.

Older releases without the PNG retain the fallback. Updating an icon in your
app repository and submitting a new pinned commit/version is enough for the
next catalog rebuild to pick it up after publication.
