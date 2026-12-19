<div align="center">
  <img src="assets/banner.svg" width="100%" alt="">
</div>

<h1 align="center">Cullr</h1>

<p align="center">Local-first AI photo culling for macOS: sharpness, eyes-closed, burst de-duplication and a guaranteed keeper of everyone in the shoot.</p>

<p align="center">
  <a href="https://github.com/Salcedoandrew/cullr/releases/latest"><img alt="GitHub release" src="https://img.shields.io/github/v/release/Salcedoandrew/cullr?style=flat-square&labelColor=0B0C0E&color=D8A24A"></a>
  <a href="https://github.com/Salcedoandrew/cullr"><img alt="Top language" src="https://img.shields.io/github/languages/top/Salcedoandrew/cullr?style=flat-square&labelColor=0B0C0E&color=D8A24A"></a>
  <a href="https://github.com/Salcedoandrew/cullr/commits/main"><img alt="Last commit" src="https://img.shields.io/github/last-commit/Salcedoandrew/cullr/main?style=flat-square&labelColor=0B0C0E&color=D8A24A"></a>
  <a href="https://github.com/Salcedoandrew/cullr/actions/workflows/release.yml"><img alt="Release" src="https://img.shields.io/github/actions/workflow/status/Salcedoandrew/cullr/release.yml?label=Release&style=flat-square&labelColor=0B0C0E&color=D8A24A"></a>
  <a href="https://www.python.org/"><img alt="Python 3.10–3.12" src="https://img.shields.io/badge/python-3.10%E2%80%933.12-0B0C0E?style=flat-square"></a>
  <a href="https://github.com/Salcedoandrew/cullr/releases/latest"><img alt="macOS arm64" src="https://img.shields.io/badge/macOS-arm64-0B0C0E?style=flat-square&logo=apple&logoColor=C8C4B8"></a>
</p>

[About](#-about) | [Technologies](#-technologies) | [Get the app](#-get-the-app) | [What it does](#-what-it-does) | [Quick start](#-quick-start) | [How a decision is made](#-how-a-decision-is-made) | [Verified behaviour](#-verified-behaviour) | [Repository layout](#-repository-layout) | [Not in this version](#-not-in-this-version) | [Licence notes](#-licence-notes)

## 🎯 About

Local-first AI photo culling. Point it at a folder, get back the keepers: sharp
frames, open eyes, and one best shot from every burst.

This is a working MVP modelled on [Aftershoot Select](https://aftershoot.com/selects/):
the same shape (ingest → analyse → group → auto-select → review → export), built
from scratch on permissively licensed components. The full research that informs
it — how Aftershoot works, a file-level analysis of four reference repositories,
the licensing map, the architecture and the stack rationale — is in
[`docs/RESEARCH.md`](docs/RESEARCH.md).

```
 ingest ──► technical + face metrics ──► hashes + EXIF burst windows ──► groups
                    │                                                      │
                    └──► face descriptors ──► people ──► coverage ─────────┤
                                                                           │
              review UI ◄── verdicts & reasons ◄── scoring ◄── best-of-group
                  │
                  └──► XMP sidecars · keeper copies · CSV
```

## 🛠️ Technologies

<img src="https://cdn.jsdelivr.net/gh/devicons/devicon@latest/icons/python/python-original.svg" alt="Python logo" width="48" height="48"> <img src="https://cdn.jsdelivr.net/gh/devicons/devicon@latest/icons/fastapi/fastapi-original.svg" alt="FastAPI logo" width="48" height="48"> <img src="https://cdn.jsdelivr.net/gh/devicons/devicon@latest/icons/react/react-original.svg" alt="React logo" width="48" height="48"> <img src="https://cdn.jsdelivr.net/gh/devicons/devicon@latest/icons/typescript/typescript-original.svg" alt="TypeScript logo" width="48" height="48"> <img src="https://cdn.jsdelivr.net/gh/devicons/devicon@latest/icons/vite/vite-original.svg" alt="Vite logo" width="48" height="48"> <img src="https://cdn.jsdelivr.net/gh/devicons/devicon@latest/icons/sqlite/sqlite-original.svg" alt="SQLite logo" width="48" height="48"> <img src="https://cdn.jsdelivr.net/gh/devicons/devicon@latest/icons/opencv/opencv-original.svg" alt="OpenCV logo" width="48" height="48"> <img src="https://cdn.jsdelivr.net/gh/devicons/devicon@latest/icons/numpy/numpy-original.svg" alt="NumPy logo" width="48" height="48"> <img src="https://cdn.jsdelivr.net/gh/devicons/devicon@latest/icons/pytest/pytest-original.svg" alt="pytest logo" width="48" height="48"> <img src="https://cdn.jsdelivr.net/gh/devicons/devicon@latest/icons/apple/apple-original.svg" alt="Apple logo" width="48" height="48">

## 📥 Get the app

The Mac build is a single `.app` in a drag-to-Applications `.dmg`, published on
the [releases page](../../releases). Download
`Cullr-<version>-arm64.dmg`, open it, and drag **Cullr** into Applications.

It is Apple-silicon only and signed ad-hoc, not notarised: the first launch needs
right-click → **Open** instead of a double-click. Everything — the UI, the face
model, the Python runtime — is inside the bundle, so there is nothing else to
install. Catalog, preview cache and logs live in
`~/Library/Application Support/Cullr`, and the app serves itself on a loopback
port that closes with the window.

## ✨ What it does

<!-- features:start -->
### Import

* **Drop zone** — click to choose a folder or drag one in from Finder, a card,
  or an external drive. In the Mac app the drop resolves to the real folder
  path; anywhere else it opens the same Finder-style picker, pre-navigated to
  the last folder you used, with the dropped folder's name shown and selected.
* **Import settings** — which photo types to bring in (RAW, JPEG, TIFF, HEIC),
  whether to include sub-folders, and whether to ingest and back up first.
* **Ingest and backup** — photos are copied into the app's working folder
  before culling, with an optional second copy to a backup folder you choose,
  so the card can be reformatted while you review. Originals are never
  modified, and a rescan reuses the same working copy — even if the source
  folder is gone. Each copy is written to a temporary file, SHA-256-verified
  against the source, then atomically renamed into place, so an interruption
  never leaves a partial photo where a good copy was; a rescan reuses a copy
  only when size and nanosecond modification time both match.
* **Finder-style folder picker** — places sidebar (recents, favourites, network
  shares, volumes), an icon or list browser with real thumbnails, item counts
  and image dimensions, a breadcrumb menu, search, and **New Folder** — a name
  prompt, like Finder's, naming the folder it will live in; styled
  with the system's materials rather than the app's palette. The browser sends a
  screenful at a time, but **search covers the whole folder**, so a destination
  is findable in a shoot of thousands of files.
* **Recent folders** — the shoots you have opened before, one click to reopen;
  an unscanned shoot reopened this way still shows its photo count in the cull
  options, so the target can be set before the first cull.

### The culling engine

* **Sharpness / blur** — Laplacian variance on a normalised 1600 px frame,
  judged three ways: a frame-wide floor, an absolute *face-crop* gate (the eyes
  must be sharp), and a relative gate inside each burst. Frame-wide Laplacian
  alone is not enough: it swings about 6× between a clean portrait and a detailed
  landscape, and drops sharply when the background is intentionally out of focus.
* **Exposure** — clipping and mean luminance, measured on the subject's face
  when one is present. A bright studio backdrop or blown sky no longer rejects a
  well-exposed portrait.
* **Closed eyes / blinks** — MediaPipe Face Landmarker blendshapes, mapped to a
  0–10 eyes-open score (`(1 − max(eyeBlinkL, eyeBlinkR)) × 10`); the 4.0 cutoff is
  the same one facet measured on real catalogues. Head pose gates the decision so
  a profile shot is never judged on unreliable eye geometry, and a closed-eye
  frame gets a red face box in the loupe.
* **Duplicates and bursts** — pHash + dHash with Hamming gates, plus EXIF
  capture-time windows, merged with union-find. Near-duplicates are also found
  across the whole shoot (a re-import with a different timestamp), and groups are
  chunked at 24 frames or a bounded time span so single-linkage cannot chain a
  whole ceremony into one group.
* **Optional scene model** — a DINOv2-small scene vector can confirm loose hash
  matches, so a shot where a hand or expression moved still groups. Only the
  frames the hash rules make duplicate candidates are embedded (the bursts, in
  practice) rather than every photo, and each vector is cached with its frame.
  Switch on *Detect Duplicates (AI)* in the cull options: the first use downloads
  the checksum-pinned ~42 MB weights, and the scan then costs about 40 ms more
  on each candidate frame. The runtime ships in the Mac app; from source it needs
  the `semantic` extra. Off by default, and with it off grouping is exactly the
  hash-only behaviour above.
* **Best of group** — quality with *bounded* tie-breaks for open eyes, face
  sharpness and expression, so a blink fixes a near-tie but never rescues a bad
  frame. Every group keeps at least one frame.
* **Sharper ranking inside a group** — subject-region sharpness measured on the
  centre of the frame when no face can carry it (rings, the dress, the venue), a
  penalty for a two-peak blown-sky / crushed-shadow histogram, and colour
  variety as a near-tie tie-break. All three are rankers: none of them adds a
  rejection reason.
* **Every rejection is explained** — `blurry`, `overexposed`, `underexposed`,
  `closed_eyes`, `duplicate`, `target` or `unreadable`, stored with the frame and
  shown in the UI. The point of auto-culling is that you can audit it.
* **Presets** — Portrait, Wedding / event, Event / documentary, Sports / action
  and Landscape / travel, each setting the axis weights, gates and eyes-open
  cutoff; a 0–100 strictness rescales them for the shoot at hand.
* **Resumable, idempotent scans** — unchanged files are reused, human decisions
  survive a rescan, re-analysis is opt-in, and a running scan can be cancelled.
  A photo whose contents changed is re-analysed rather than keeping its old
  scores, and files deleted, moved or newly excluded since the last scan are
  marked missing and drop out of review, statistics and exports, with their
  human decisions kept in case the file comes back.
* **Pause, cancel, resume** — *Pause* stops a running cull at the next frame
  boundary and keeps every frame it had already analysed; *Resume* starts it
  again and only looks at what was left. *Cancel* ends the scan outright behind a
  confirming second tap, says so instead of going quiet, and keeps the analysed
  frames too — starting the
  cull again picks up from there. Nothing is decided off a half-read shoot, so a
  paused cull never shows a keeper count it has not earned.

### Culling

* **Cull to Target** — the dialog asks one thing: "how many frames do I want?"
  Name a percentage with the 10–60 % slider (live `≈14 % of 5,745 photos`
  readout) or type the exact count (804); keepers are ranked by composite
  quality and cut at the target, and the frames that lose are rejected as
  `Over target` rather than silently dropped. The gates still decide what is
  acceptable; this decides how many of the acceptable frames survive, which is
  the count control that was tuned against a real shoot. The gates-only *Auto
  Target* mode and its EXTREME / FEW / STANDARD / MORE stops were removed in
  0.11.0 — one mode, one count.
* **Coverage beats the number** — a frame that is someone's only keeper is never
  cut to reach a target, so 14 % of 5,745 can land slightly above 804.
* **Customize** — detect duplicates (with the optional AI scene model),
  detect highlights, detect blurry photos with its own blur-only slider, detect
  closed eyes, then minimum keepers per group, keep a frame of everyone, and
  *re-analyse every frame* (in the footer, behind a confirming tap).
* **Stars & Colors rating scheme** — keepers get ★1 · Green and rejects ✗ · Red
  by default; *Update* drills into a panel that gives Selected, Highlights,
  Blurred, Closed Eyes, Duplicates and Unrated their own star and colour, each
  row previewing the colour and star its sidecar will carry, with *Restore
  defaults*. A star picked by hand still wins. *Overwrite ratings in XMP
  files* decides whether the rating/label in an existing sidecar is updated
  (edits and keywords in it are preserved either way) or left exactly as the
  photographer rated it.

### People and the coverage guarantee

* **Faces are clustered across the shoot** — every face above 40 px becomes a
  117-float descriptor (a five-point ArcFace alignment, then an 8×8 DCT block for
  structure plus a 3×3 grid of gradient-orientation histograms for texture, L2
  normalised) and joins a person at cosine ≥ 0.90.
* **Nobody is missed** — anyone photographed twice with a face covering ≥ 1.5 %
  of the frame is *required*: if no keeper contains them, the best frame that does
  is promoted and the sheet says who it was kept for ("Kept for Person 2 · soft
  focus"). Promotion never demotes a better frame, and a forced keeper is flagged
  so the reason stays visible.
* **Two faces in one frame are never one person** — a hard constraint, so a single
  photograph can never contain the same person twice.
* **Merges are proposed, not guessed** — two people at cosine ≥ 0.84 whose frames
  never overlap are offered as *same person* or *two people*; both answers are
  stored as face ids and re-applied on every later scan, so a rescan never undoes
  a curated decision.
* **Switchable** — turn the guarantee off with *Keep a frame of everyone*.

### Review

* **Contact sheet grouped by burst**, with verdict, reason, stars and the person a
  frame was kept for on every tile.
* **Filters with live counts** — All frames, Keepers, Rejected, Duplicates, Soft
  focus, Eyes closed, Exposure, My picks, and **Unreadable** when frames could
  not be read, so a broken file is never just an unexplained rejection.
* **Read failures are stated, not implied** — a scan that cannot read files says
  so in a banner above the grid, with the count, the real error, and a button
  into the Unreadable filter; it survives a refresh. A cull that read nothing
  reports an error rather than "0 keepers", and a broken tile carries its error
  in the tooltip instead of only in the loupe.
* **Frames appear as they are analysed** — the grid fills in during a scan and
  shows the scan's own progress line, instead of claiming no frames match.
* **Loupe** — face boxes, every measured value per axis, and per-frame overrides.
* **Keyboard-first** — `J`/`K` or arrows to move, `Space` to loupe, `G` to the next
  group, `X` to reject, `P` or `Enter` to pick, `U` to clear, `1`–`5` to star,
  `Esc` to back out.

### Export

* **Export to a folder** — keeper copies into a delivery folder (originals
  untouched), chosen in a **Finder-style destination panel** — places sidebar
  (recents, favourites, network shares, volumes), an icon or list browser with
  real thumbnails, item counts and image dimensions, a breadcrumb menu, search,
  and **New Folder** — a name prompt, like Finder's, naming the folder it will
  live in; styled with the system's materials rather than the app's palette.
* **Lightroom Classic** — writes XMP sidecars with `xmp:Rating`/`xmp:Label` next
  to every frame (`IMG_0001.xmp` beside `IMG_0001.CR3`, Lightroom's naming), so
  Lightroom Classic picks the ratings and labels up on import,
  or on Metadata → Read Metadata from Files for photos already imported. It
  does not write Lightroom's catalog file itself. XMP sidecars and a CSV report
  remain available from the headless CLI.
* **Remembered per shoot** — each shoot's last export folder is stored in
  the catalog, so the choice follows the shoot rather than one browser.
* **Says no when there is nothing to say yes to** — "Export to a folder" is
  disabled, with the reason, on a shoot that kept nothing, and the destination
  picker opens at this shoot's remembered folder, the last delivery folder used
  anywhere, or Home — never inside the shoot you are delivering from.

### Formats, speed, privacy

* **Formats** — JPEG, PNG, TIFF, WebP and HEIC/HEIF, plus RAW (CR3, CR2, NEF,
  ARW, RAF, RW2, ORF, PEF, SRW, DNG) through `rawpy`, which every build bundles.
  A RAW frame is analysed from the camera's embedded JPEG preview, so a shoot of
  RAW files scans at the same speed as JPEG. EXIF capture time, camera, lens,
  focal length and orientation are read, and rotation is applied before scoring.
* **Speed** — roughly 4–8 photos/second on an M-series laptop, CPU only (8
  threads), so a 1,000-frame shoot analyses in a few minutes.
* **Privacy** — no uploads, no account and no telemetry. The local service
  only answers this launch of the app: every request needs a per-launch token
  (held by the UI only as an HttpOnly cookie — never in page storage or in
  image URLs), and foreign hosts and origins are refused. Model weights are
  downloaded only when you run `fetch-model` / `fetch-scene-model` or switch on
  the scene-model toggle yourself, and after that the app makes no network calls.
* **Headless** — the same engine from a terminal: `culler scan
  ~/Pictures/shoot --preset wedding --strictness 40`, `culler export
  ~/Pictures/shoot --mode sidecar|copy|csv`, `culler serve`, `culler fetch-model`,
  `culler fetch-scene-model`.

### Updates

* **Check for updates, when you ask** — one item in the app menu (Cullr ▸ Check
  for Updates…) and one button on each screen (import, and the review footer),
  both opening the same panel. It reads a small manifest published with the latest release,
  compares versions, and shows the new version, its size and a link to the
  release notes *before* anything is downloaded. Nothing is checked on launch,
  nothing is downloaded in the background, and the only host the app will talk
  to is GitHub's release storage, over HTTPS.
* **Verified before it replaces anything** — the console shows live progress in
  percent and megabytes, and a download can be cancelled while it runs. The
  `.dmg` is hashed against the release's `SHA256SUMS` and rejected if it does not
  match. Only then does Cullr quit, replace the installed app in place (the new
  `.app` is copied and checked first) and reopen itself on the new version,
  leaving the catalog, settings and photos untouched.
* **What that check does and does not prove** — the SHA-256 proves the download
  is the file the release published. It is not a signature: it cannot prove the
  release itself was not tampered with. Builds are ad-hoc signed, so an update
  still lands in the same Gatekeeper path as a manual download.
<!-- features:end -->

## 🚀 Quick start

Requires Python 3.10–3.12 and Node 18+.

```bash
# 1. Python environment — the same extras the released app bundles: faces for
#    blink detection, raw for RAW decoding. Install both, or a local cull can
#    differ from the shipped one in ways only a real shoot reveals.
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -e "backend[dev,faces,raw]"

# 2. Face model (Apache-2.0, ~3.7 MB, checksum-pinned)
.venv/bin/python -m culler.cli fetch-model

# Optional: semantic duplicate confirmation (DINOv2-small, Apache-2.0, ~42 MB).
# Off by default; enable it in the cull options (Detect Duplicates (AI), which
# downloads the weights on first use) or headlessly with `culler scan --semantic`.
# This extra is only for running from source; the Mac app bundles the runtime.
uv pip install --python .venv/bin/python -e "backend[semantic]"
.venv/bin/python -m culler.cli fetch-scene-model

# 3. Interface
cd frontend && npm install && npm run build && cd ..

# 4. Run
.venv/bin/python -m culler.cli serve --port 8000
```

Open the URL `serve` prints (it carries a per-launch token — the local API
requires it, so other processes and websites cannot drive it; the page
exchanges it for an HttpOnly cookie and strips it from the address bar, so
treat the printed URL itself like a password and don't paste it into logs or
issues) and drop a shoot folder onto the import screen — or paste a path and
press **Import**.

Without the `[faces]` extra everything still works except closed-eye detection:
the UI says so and the rest of the pipeline (blur, exposure, duplicates, groups)
is unchanged.

### Front-end development

```bash
.venv/bin/python -m culler.cli serve --port 8000     # terminal 1 (prints a token URL)
cd frontend && npm run dev                           # terminal 2 → :5173 (proxied)
# open http://127.0.0.1:5173/?token=<token from terminal 1> once — the page
# exchanges it for an HttpOnly cookie (cookies ignore ports, and Vite proxies
# /api same-origin), so reloads work for the browser session; after a browser
# restart, open the token URL once again. The token is never kept in
# sessionStorage or put in image URLs.
```

### The Mac app from source

```bash
uv pip install --python .venv/bin/python -e "backend[desktop]"
.venv/bin/python desktop/cullr_desktop.py          # native window over the local server
```

`desktop/build_macos.sh` does the whole package: builds the UI, draws the icon
(`desktop/make_icon.py`), freezes `Cullr.app` with PyInstaller, smoke-tests the
frozen service (it must answer `/api/capabilities` with faces and the scene
runtime enabled), signs it ad-hoc and writes `dist/Cullr-<version>-arm64.dmg`. A `v*` tag runs the same
script on a macOS runner (see [`.github/workflows/release.yml`](.github/workflows/release.yml))
and attaches the `.dmg` plus `SHA256SUMS` to the release.

### Checking a build without installing it

`scripts/check_build.py` boots a built app — or a downloaded `.dmg` — headlessly
and checks the count the cull options show before a scan: it imports the folder,
compares the app's count with a walk of that folder, and checks the pre-scan
state the dialog falls back on. Your own library and `/Applications` are never
touched.

```bash
python3 scripts/check_build.py --folder ~/Pictures/shoot --expect 72
python3 scripts/check_build.py --dmg dist/Cullr-0.3.0-arm64.dmg --folder ~/Pictures/shoot
```

Add `--ui-from frontend/dist` to also confirm the app embedded the UI you built.

### Headless

```bash
.venv/bin/python -m culler.cli scan ~/Pictures/shoot --preset wedding --strictness 40
.venv/bin/python -m culler.cli export ~/Pictures/shoot --mode sidecar
.venv/bin/python -m culler.cli export ~/Pictures/shoot --mode csv --dest ~/Desktop/cull.csv
```

`scan` prints the counts per rejection reason and is idempotent: unchanged files
are reused, and human decisions survive a rescan. `--force` re-analyses.

## 🧠 How a decision is made

**Composite score** — a weighted mean over the axes that actually apply
(`sharpness`, `exposure`, `noise`, `contrast`, `eyes_open`, `face_sharpness`,
`subject`). Missing axes are dropped from numerator *and* denominator, so a
landscape is not punished for having no eyes. Presets reweight the axes and set
the gates:

| Preset | Strictness | Face-blur gate | Closed eyes at | Keeps per group |
| --- | --- | --- | --- | --- |
| Portrait | 50 | 55 | 4.0 / 10 | 1 |
| Wedding / event | 35 | 45 | 5.0 / 10 | 1 |
| Event / documentary | 50 | 55 | 4.0 / 10 | 1 |
| Sports / action | 85 | 85 | 2.0 / 10 | 1 |
| Landscape / travel | 60 | — | — | 1 |

Raising strictness raises the face-blur gate, tightens the relative-blur ratio and
lowers the eyes-open cutoff. Every rejection stores a reason (`blurry`,
`overexposed`, `underexposed`, `closed_eyes`, `duplicate`, `target`,
`unreadable`) that the UI shows — the point of auto-culling is that you can audit
it.

**Cull to target** — the pre-cull window asks one of two questions. *Auto
Target* asks "is this frame acceptable", and the gates above answer it. *Cull to
Target* asks "how many frames do I want": keepers are ranked by composite
quality and cut at the target percentage, and the frames that lose are rejected
as `Over target` rather than silently dropped. Coverage still wins — a frame that
is someone's only keeper is never cut to hit a number — so a 14 % target on 5,745
frames can land slightly above 804. The tradeoff is stated in the window: below
the target count a group may keep nothing, which is exactly what a tighter edit
means.

**Groups** — a pair is a candidate when either (a) pHash is within 6 bits (≈90 %
similar, facet's default), or (b) the capture times are within 2 s and hashes are
loosely similar, or (c) they are within 8 s and hashes agree. Candidates are
merged with union-find, then chunked at 24 frames or a bounded time span. An
optional embedding cosine gate (≥ 0.90) confirms candidates when an embedder is
installed; without one the hash gate stands alone.

**People** — every detected face above 40 px becomes a 117-float descriptor: a
similarity transform onto the five-point ArcFace template, then an 8×8 DCT block
(structure) plus a 3×3 grid of gradient-orientation histograms (texture), L2
normalised. Descriptors are clustered greedily at cosine ≥ 0.90 with a merge pass
at ≥ 0.92. Two faces in the *same* frame can never be the same person, so that
is a hard constraint: no frame-mate ever shares a person. A person is *required*
when they appear in two or more photos with a face covering ≥ 1.5 % of the frame;
if no keeper contains them, the best frame that does is promoted. Promotion never
demotes anything, and a person whose only frames are flawed still gets one,
flagged `forced` so the reason stays visible.

Measured on real portraits: same person 0.94–1.00 (1.5 stops underexposed: 0.94),
different people 0.65–0.88. The gate is above the overlap on purpose — a false
merge can hide someone from the guarantee, while a false split only costs one
extra keeper. Turn it off with **Keep a frame of everyone** in Culling settings.

The split therefore happens on purpose instead of being hidden by a looser
gate, and the People strip turns it into a decision: any two people at cosine
≥ 0.84 whose frames never overlap are offered as *same person* (fold them
together) or *two people* (stop suggesting it). Both answers are stored as face
ids and re-applied on every later scan, so a rescan never splits a person you
have already curated.

## ✅ Verified behaviour

`cd backend && ../.venv/bin/python -m pytest` — **275 tests**, covering the
metrics, gates, grouping, selection, identity clustering, coverage and the
confirmable-merge rules, export formats, the HTTP API, full
scan-then-review-then-export runs on generated shoots, and the update flow —
including a real one, which packs a throwaway `.dmg` and checks that the
installer replaces the installed bundle and relaunches it.

Beyond the unit tests, the pipeline was exercised on real photographs:

| Check | Result |
| --- | --- |
| Open-eye studio portrait | eyes-open 9.6 / 10, kept |
| Sleeping newborn | eyes-open 2.2 / 10 → rejected as *eyes closed* (UI shows a red face box) |
| 4-frame burst (soft, sharp, shifted, dark) | 1 group; sharp frame is the lead, shifted frame is a *duplicate*, soft and dark frames are *blurry* |
| Same photo imported twice, one hour apart | grouped and deduplicated (global hash pass, not just the time window) |
| White studio backdrop, 38 % of frame clipped | not flagged as overexposed; the subject's face decides |
| 48-frame burst | split into 2 groups of 24 instead of one chain |
| Same face across 5 frames (one 1.5 stops dark) | one person at similarity 0.94–0.99 |
| Two different men, studio portraits | separated: 0.65–0.81 apart |
| 4-frame burst, one guest only in the soft frames | 2 people clustered; the soft frame promoted → *Kept for Person 2 · soft focus*, 0 people uncovered |
| 9-frame real shoot (three people) | 3 people, 0 uncovered, no false merge suggested (closest different-people pair 0.80, below the 0.84 proposal floor) |
| Same shoot with the auto-join gate raised to 0.97 | the subject splits into two people (0.952) and the strip offers the merge; confirming it in the UI folds them back to 4 frames, and a rescan at the same gate keeps them together |
| "Two people" on the split | suggestion dismissed, still absent after a rescan at the same gate |

Throughput on an M-series laptop, CPU only: **~4–8 photos/second** with face
analysis (8 threads), so a 1,000-frame shoot analyses in a few minutes.

## 🗂️ Repository layout

```
backend/culler/
  config.py        presets, weights, gates, analysis sizes
  imaging.py       decode (RAW/HEIC optional), EXIF, previews, pHash/dHash
  metrics/         technical.py (sharpness, exposure, noise), faces.py (MediaPipe),
                   faceid.py (alignment + identity descriptor)
  similarity.py    hash + capture-time candidates, union-find, chunking
  persons.py       identity clustering + keeper-coverage guarantee
  scoring.py       axis composite, subject exposure, rejection reasons
  selection.py     bounded best-of-group tie-breaks
  pipeline.py      scan orchestration (thread pool, resumable, cancellable)
  db.py            SQLite catalog
  api.py           FastAPI service
  update.py        manual update: manifest check, verified download, installer
  export.py        XMP sidecars, copies, CSV
  cli.py           scan / serve / export / fetch-model
frontend/src/      React review UI (contact sheet, loupe, filters, export)
desktop/           native entry point (WKWebView window), PyInstaller spec,
                   icon generator, .app + .dmg build script
scripts/           release notes (rendered from this README's feature section)
                   and the update manifest published with each release
.github/           tag-driven macOS release workflow
docs/RESEARCH.md   Aftershoot analysis, repo analysis, licensing, architecture
NOTICE.md          attribution and model licences
```

## 🚫 Not in this version

<!-- limits:start -->
Semantic embeddings
(DINOv2/CLIP), a *learned* face embedder (the permissive options were measured
and deferred — see [`docs/RESEARCH.md`](https://github.com/Salcedoandrew/cullr/blob/main/docs/RESEARCH.md)
§4.6), naming people, per-person albums, learned per-photographer ranking, and
Lightroom catalogue round-trip are deliberately out of scope for the MVP. The
desktop bundle is Apple silicon only (MediaPipe ships no universal2 wheel) and
unsigned, so there is no notarised download. Updates are manual — *Check for
updates* downloads and verifies a whole new `.dmg`; there is no automatic or
background check, and no delta updates.
<!-- limits:end -->

## 📄 Licence notes

The reference repositories are MIT except `AI-POWERED-PHOTO-CULLING`, which has
**no licence** and was therefore not reused. The face model is Apache-2.0
(MediaPipe); InsightFace's `buffalo_l` and PyIQA are non-commercial and are
deliberately absent. Details and the full model table are in
[`NOTICE.md`](NOTICE.md).

Made with ❤️ by [Andrew Salcedo](https://github.com/Salcedoandrew)

[Back to top](#cullr)
