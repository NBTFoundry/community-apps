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

Run `python3 -B -I -m unittest discover -s tests` and
`python3 -B -I tools/check_entries.py --reserved ../NBTFoundry.github.io/apps.json`
for entry or pipeline changes; use `--only <id>` for the affected build matrix.
For artwork changes, also package the real app payload before tagging as
described in the icon guide. Report source checks, unsigned builds and signed
publication separately.
