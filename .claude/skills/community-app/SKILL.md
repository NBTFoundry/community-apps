---
name: community-app
description: Maintain community application submissions and their build/release pipeline, including app-owned icons. Use for apps JSON entries, contributor packaging guidance, review checks or community releases.
---
<!-- SPDX-License-Identifier: MPL-2.0 -->
# Community applications

Read `README.md` for the submission schema and `docs/app-icons.md` for artwork
requirements, local packaging checks and the website entry. Those documents
are the author-facing contract; update them with changes to the pipeline.

- `apps/<id>.json` pins the author's repository, full source commit, version
  and SDK commit. `tools/check_entries.py` validates fields and reserved app
  ids; its matrix supplies the shared Manager workflow. Keep builds bound to
  the reviewed commit and signing in its separate release environment.
- `"x86": true` adds the NBT's (x86) package by one rule for every entry
  (`X86_BUILD` in `tools/check_entries.py`): the tree cleaned after the NBT EVO
  build, `build` again with `QNX_CPU=x86`, the same payload path, against
  `"sdk-x86"` (an SDK commit on main from v0.22.0 on) when `sdk` is older. Only
  for apps that draw on the CPU there (UI kit, `present_pixels`); own shaders
  stay NBT EVO only. Before enabling: build with the rule, the app's tests,
  `check_qnx_imports.py` on the x86 sysroot and the simulator's
  `tools/app_sweep.py --target nbt`; then a patch version for the same commit,
  and the catalog's `platforms["qnx6.5-x86"]` in apps.json.
- `"assets": "<folder>"` installs a folder of the author's repository (or of the
  build) next to the executable; `app-release.yml` takes it after each unit's
  build. The archive comes from untrusted code: the Manager's
  `tools/check_assets.py` (at the pinned commit) checks it before anything is
  unpacked, in the `assets` job (the check too, with a trial package under a
  throwaway key; its summary has the file count and size) and again in the
  signing job. Limits: `manager/PROTOCOL.md`, "Assets". Review the files'
  licences; needs NBT Manager 0.20.1.
- The author repository owns its icon, editable source and licence under
  `release/`. Its package arguments declare `--icon` and `--name`; paths are
  relative to that repository root. Packaging takes these files from source,
  not build output. Generated package arguments need changes in their generator
  input as well. Keep the documented manifest size limit and artwork checks.
- An artwork update needs a new source commit and application version in the
  submission. Preserve published release tags; community tags are
  `<id>-vX.Y.Z`. Review the icon's attribution and distribution terms for both
  the package and the catalog.
- The website allowlist uses `repo: "NBTFoundry/community-apps"` and
  `iconSource`; submission JSON retains its existing schema. The catalog reads
  `apps/<id>.json` at the community release tag, verifies the version, and copies
  the author's PNG at that pinned commit. App-catalog covers the reader side;
  preserve missing-artwork fallback and direct repository lookup.
- Both `.github/workflows/check.yml` and `release.yml` pin the Manager's shared
  `app-release.yml`. When changing a pin, follow manager-release's signing
  preflight and dependency checks. The pull request check builds without
  signing; a release also validates the packaged artwork. Use existing explicit
  session authorization for a signing gate, otherwise the user approves it.
- The check's `scan` job (`tools/scan_sources.py`, before the build, no
  secret) reads each changed entry's pinned commit from git, without a
  checkout or a build. Fail: the app's own access to the car (gateway ports,
  in-car addresses, `gateway-ip.txt`/`diag.lock`/`dwc0`, raw sockets) or an
  `sdk` commit off NBTFoundry/sdk's main; in a comment, a data table (fonts)
  or documentation it is a Warn. Warn: sockets, other addresses, programs, `dlopen`, system
  paths, downloads, binaries, submodules of the author's own account (not
  scanned; others are listed). Apps reach the car only through the bridges
  (README "Talking to the car"). To lift a Fail after reading the code, commit
  `"<owner>/<name>@<commit>": "<why>"` to `review/scan-overrides.json` on
  main and re-run the failed jobs: the check reads that file from main only.
  After a rule change, also run the opt-in online test:
  `NBT_SCAN_ONLINE=1 python3 -B -I -m unittest discover -s tests -k Online`
  (every current entry passes; pull request #19's direct-HSFZ commit fails).

Run `python3 -B -I -m unittest discover -s tests` and
`python3 -B -I tools/check_entries.py --reserved ../NBTFoundry.github.io/apps.json`
for entry or pipeline changes; use `--only <id>` for the affected build matrix.
For artwork changes, also package the real app payload before tagging as
described in the icon guide. Report source checks, unsigned builds and signed
publication separately.
