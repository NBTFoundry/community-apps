<!-- SPDX-License-Identifier: MPL-2.0 -->
# NBTFoundry community apps

> **Warning: installing or modifying this software can brick your head unit. Recovery may require professional service or replacement, at your expense. Provided AS IS; use at your own risk, subject to applicable law.**

Applications by other developers, built here from their own repositories and
signed with NBTFoundry's apps key. They install like NBTFoundry's own on any
car with NBT Manager, with no key to add, and the phone app lists them in
its Apps tab.

## Submit an application

1. **Your repository:** public, built on the [NBT App SDK](https://github.com/NBTFoundry/sdk)
   (start from the [template](https://github.com/NBTFoundry/template)), with
   its `release/package.args`. Its licence must let us publish the built package.
   A `release/notes/X.Y.Z.md` beside it (what the version changes, for a car
   owner) tops the release's page.
   Include [your app's icon and display name](docs/app-icons.md) in the
   package description to show them on the car and phone.
2. **A pull request** adding `apps/<id>.json`, where `<id>` is the package's
   `--app`:
   ```json
   {
     "repository": "you/nf-clock",
     "commit": "<the 40-digit commit to build>",
     "version": "1.0.0",
     "sdk": "<the NBTFoundry/sdk commit it builds against, on its main>",
     "build": "make -j\"$(nproc)\" module",
     "payload": "build/nbt-clock.so",
     "name": "Clock",
     "summary": "A clock on the iDrive screen.",
     "license": "MPL-2.0",
     "category": "tool"
   }
   ```
   Optional: `"package-args"` (default `release/package.args`), `"lfs": true`
   when the build needs Git LFS files, `"assets"` for a folder of files to
   install with the app ([below](#files-beside-the-app)), `"x86": true` for a
   package for the NBT (x86) too ([below](#the-nbt-x86)). `category`: `game`,
   `emulator`, `tool` or `system`.
3. **The check** validates the entry, scans the source at that commit for
   direct access to the car ([below](#talking-to-the-car)) and builds your
   application, without signing it. Its summary shows your package
   description and the scan's findings.
4. **Review and release:** a maintainer reads the source at that commit and
   merges. The release workflow builds it again; once a maintainer approves the
   signing, `<id>-vX.Y.Z` is published here and the phone app lists it.

A new version is a pull request that changes `commit` and raises `version`.

## What the review looks at

- The source at the pinned commit is public and builds the package.
- The id is new: an id NBTFoundry already ships is refused by the check.
- Every capability in `package.args` has a reason, above all MOST messages,
  network ports and car data.
- The application does what its summary says, and nothing else, and talks
  to the car only through the manager ([below](#talking-to-the-car)).
- The icon belongs to the submitted source commit and its licence permits
  distribution with the app and catalog.

To try an application on your own car first, sign it with your own key: the
template's [Your own key](https://github.com/NBTFoundry/template#your-own-key).

## Talking to the car

An application reaches the car only through NBT Manager's bridges, the
sockets the manager hands it, within the permissions the owner approves. Its
own connection to the car is refused, as those permissions would not cover it:

- the diagnostic gateway (HSFZ ports 6801 and 6811, DoIP 13400), its address
  file (`gateway-ip.txt`), lease or link (`dwc0`);
- in-car addresses (`169.254.x.x`, `160.48.x.x`, ENET `192.168.16.x`), SOME/IP;
- raw or CAN sockets.

The check's source scan fails on these and lists sockets, other addresses,
started programs, loaded libraries and system paths for the review. Only a
maintainer can lift a failure, for one source commit, after reading it. For
UDS requests use the diag bridge (`--bridge-diag` in `package.args`): the
manager shares the gateway with other testers and refuses clears while the
car moves.

## Files beside the app

`"assets": "assets"` names a folder of your repository, or one your build
fills, whose files (fonts, sounds, levels) install next to the executable. The
app reads them in `NBT_ASSETS_DIR` (`lifecycle.assets_dir()`), read only.

- Regular files only, no links: up to 4,096, 256 MiB in all, 64 MiB once
  compressed with the executable.
- Paths: up to 8 names of `A-Z a-z 0-9 . _ + -` (1 to 64 characters, none
  starting with a dot), 160 characters in all.
- `"x86": true`: the folder is taken again after the NBT build, for that
  package.
- Not in `package.args`: `--assets` there is refused.

The check tries the package and its summary gives the file count and size.
Include the files' licences.

## The NBT (x86)

With `"x86": true` the release carries `<id>-X.Y.Z-x86.nbt` for the NBT as
well as the NBT EVO package. The same rule builds it for every application:
after the NBT EVO build, the tree is cleaned (`git clean`, submodules too)
and `build` runs again with `QNX_CPU=x86`; the payload and the assets folder
are taken from the same paths. `"sdk-x86"` (optional) is the NBTFoundry/sdk
commit for that build, on its main, when `sdk` is older than the SDK's x86
support (v0.22.0); the NBT EVO package keeps `sdk`.

The NBT's GPU has no GLSL compiler: the SDK draws on the CPU there
(`VideoEgl::cpu_only()`, `present_pixels()`, the UI kit). An application that
draws with its own shaders shows nothing on the NBT: leave `x86` out until it
has a CPU path ([SDK docs](https://github.com/NBTFoundry/sdk/blob/main/docs/native-apps.md#the-nbt-x86)).

## Application icons

Keep the app's artwork and its license in its own repository, for example
`release/icon.svg`, `release/icon.png`, and `release/ICON-LICENSE.md`. Export a
non-interlaced 256 x 256, 8-bit RGBA PNG, at most 128 KiB. Add these arguments to
`release/package.args`:

```text
--icon
release/icon.png
--name
My app
```

The community release workflow supports these arguments. The signed `.nbt`
carries the icon and name through installation, updates and rollback. Commit
the artwork in **your app repository**, then pin that commit in `apps/<id>.json`.

See [App icons and display names](docs/app-icons.md) for export requirements,
local checks, and catalog setup. The website copies community artwork directly
from the author's pinned source commit.

## Licence

This repository: [MPL-2.0](LICENSE). Each application keeps its own licence.

Not affiliated with or endorsed by BMW AG. BMW, iDrive and NBT are trademarks
of BMW AG.
