"""Scan pipeline: ingest -> analyse -> group -> score -> decide.

The expensive per-file work (decode, technical metrics, faces, hashes) runs in a
thread pool because OpenCV/numpy release the GIL for these operations, which is
the same reason photo-pipeline's `technical_screen` uses a ThreadPool. MediaPipe
is stateful, so each worker thread gets its own landmarker (see
`metrics.faces.FaceAnalyzer`).

Everything after analysis is pure: `plan()` takes photo records and settings and
returns groups, verdicts and leads. That makes the culling logic testable
without decoding a single image.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .config import ANALYSIS_LONG_EDGE, ANALYSIS_VERSION, CullingSettings
from .db import Store, utcnow
from .imaging import (
    ImageMeta, content_key, dhash, hashes_to_hex, iter_images, load_image, phash,
)
from .metrics.faces import Face, FaceAnalyzer, FaceMetrics
from .metrics.faceid import embedding_from_bytes
from .metrics.scene import (
    SceneEmbedder, embedding_bytes as scene_bytes,
    embedding_from_bytes as scene_from_bytes,
)
from .metrics.technical import TechnicalMetrics
from .persons import (
    FaceObservation, PersonCluster, apply_merge_groups, cluster_faces,
    coverage_promotions, person_rows as build_person_rows,
)
from .scoring import PhotoScore, group_median_sharpness, score_photo
from .selection import GroupSelection, SelectionSignals, rank, select
from .similarity import (
    Group, SimilarityItem, embedding_candidates, find_groups,
)

ProgressCb = Callable[[str, int, int, str], None]


@dataclass
class AnalysedPhoto:
    photo_id: int
    path: str
    filename: str
    meta: ImageMeta
    tech: TechnicalMetrics | None
    faces: FaceMetrics
    phash: str | None = None
    dhash: str | None = None
    error: str | None = None
    content_key: str = ""
    # Per-photo scene vector for semantic duplicate confirmation. None when the
    # library does not ask for it or the optional model is unavailable.
    scene_embedding: tuple[float, ...] | None = None

    def analysis_payload(self) -> dict:
        tech = self.tech
        faces = self.faces
        return {
            "width": self.meta.width,
            "height": self.meta.height,
            "captured_at": self.meta.captured_at,
            "camera": self.meta.camera,
            "lens": self.meta.lens,
            "iso": self.meta.iso,
            "shutter": self.meta.shutter,
            "aperture": self.meta.aperture,
            "focal_len": self.meta.focal_len,
            "sharpness": tech.sharpness if tech else None,
            "tenengrad": tech.tenengrad if tech else None,
            "clip_hi": tech.clip_hi if tech else None,
            "clip_lo": tech.clip_lo if tech else None,
            "mean_luma": tech.mean_luma if tech else None,
            "noise": tech.noise if tech else None,
            "contrast": tech.contrast if tech else None,
            "subject_sharpness": tech.subject_sharpness if tech else None,
            "bg_separation": tech.bg_separation if tech else None,
            "bimodality": tech.bimodality if tech else None,
            "shadow_clipped": int(tech.shadow_clipped) if tech else None,
            "highlight_clipped": int(tech.highlight_clipped) if tech else None,
            "color_harmony": tech.color_harmony if tech else None,
            "face_count": faces.count,
            "eyes_open": faces.eyes_open,
            "worst_eyes_open": faces.worst_eyes_open,
            "blink": int(bool(faces.usable) and (faces.worst_eyes_open or 10) <= 4.0),
            "smile": faces.smile,
            "face_sharpness": faces.face_sharpness,
            "frontal": faces.frontal,
            "face_ratio": faces.area_ratio,
            "phash": self.phash,
            "dhash": self.dhash,
            # Stored as a fp16 BLOB (768 bytes), never sent to the API.
            "scene_embedding": scene_bytes(self.scene_embedding),
            "error": self.error,
            # Descriptors travel as arrays into the catalog, never to the API.
            "faces": [
                {**face.to_dict(), "embedding": face.embedding}
                for face in faces.faces
            ],
        }


def analyse_file(path: Path, analyzer: FaceAnalyzer,
                 long_edge: int = ANALYSIS_LONG_EDGE,
                 embedder: SceneEmbedder | None = None) -> tuple[
                     ImageMeta, TechnicalMetrics | None, FaceMetrics, str | None,
                     str | None, str | None, tuple[float, ...] | None]:
    """Decode and measure one file. Never raises."""
    from .metrics.technical import analyse as analyse_technical

    bgr, meta, error = load_image(path, long_edge)
    if bgr is None:
        return (meta, None, FaceMetrics(faces=[], available=analyzer.available),
                error, None, None, None)

    tech = analyse_technical(bgr)
    faces = analyzer.analyze(bgr)
    # Only computed when the caller opted in: the embedder is None unless the
    # library's settings enabled semantic duplicate confirmation.
    scene = embedder.embed(bgr) if embedder is not None else None
    from .imaging import gray_of

    gray = gray_of(bgr)
    p_hash = hashes_to_hex(phash(gray))
    d_hash = hashes_to_hex(dhash(gray))
    return meta, tech, faces, None, p_hash, d_hash, scene


def _scene_vectors(photos: list[AnalysedPhoto],
                   settings: CullingSettings) -> dict[int, tuple[float, ...]] | None:
    """Scene vectors for the duplicate gate, or None when the library opted out.

    This is the only place stored embeddings reach grouping, so with
    ``semantic_dedup`` off the vectors in the catalog are ignored entirely and
    `find_groups` behaves exactly as it did before they existed.
    """
    if not settings.semantic_dedup:
        return None
    vectors = {p.photo_id: p.scene_embedding for p in photos if p.scene_embedding}
    return vectors or None


# The embedding model sees a 224 px centre crop, so a candidate is re-decoded to
# a 512 px edge rather than the analysis edge: enough pixels for the crop, a
# fraction of the decode.
_EMBED_DECODE_EDGE = 512


def _attach_scene_vectors(
    photos: list[AnalysedPhoto],
    settings: CullingSettings,
    embedder: SceneEmbedder | None,
    store: Store,
    progress: ProgressCb,
    cancel_event: threading.Event,
    pause_event: threading.Event,
) -> int:
    """Embed only the frames the duplicate gate can consult.

    The gate lives on the hashes: a cosine can admit a loose hash pair or veto a
    hash match, but it cannot conjure a pair out of nothing. So a frame whose
    neighbours all sit far away in hash space needs no vector, and on a wedding
    shoot the frames that do are the bursts -- the ones a photographer culls.

    This runs after analysis because the decision needs every neighbour's hash,
    and only this second pass knows which frames became candidates. Returns the
    number of vectors stored.
    """
    if embedder is None or not photos:
        return 0
    items = [
        SimilarityItem(photo_id=p.photo_id, captured_at=p.meta.captured_at,
                       phash=p.phash, dhash=p.dhash, order=p.photo_id)
        for p in photos
    ]
    wanted = embedding_candidates(items, settings)
    todo = [p for p in photos
            if p.photo_id in wanted and p.scene_embedding is None and not p.error]
    if not todo:
        return 0

    progress("embedding", 0, len(todo),
             f"Confirming {len(todo)} duplicate candidates")
    done = 0
    lock = threading.Lock()

    def embed_one(photo: AnalysedPhoto) -> tuple[AnalysedPhoto, tuple[float, ...] | None]:
        bgr, _meta, error = load_image(Path(photo.path), _EMBED_DECODE_EDGE)
        if bgr is None or error:
            return photo, None
        return photo, embedder.embed(bgr)

    def store_vector(future) -> None:
        nonlocal done
        try:
            photo, vector = future.result()
        except Exception:  # noqa: BLE001 - one frame must not abort the scan
            return
        if vector is not None:
            photo.scene_embedding = vector
            store.update_scene_embedding(photo.photo_id, scene_bytes(vector))
        with lock:
            done += 1
            if done % 20 == 0 or done == len(todo):
                progress("embedding", done, len(todo),
                         f"Confirmed {done}/{len(todo)} duplicate candidates")

    handled: set = set()
    with ThreadPoolExecutor(max_workers=_worker_count()) as pool:
        futures = {pool.submit(embed_one, photo): photo for photo in todo}
        for future in as_completed(futures):
            if cancel_event.is_set() or pause_event.is_set():
                for pending in futures:
                    pending.cancel()
                break
            store_vector(future)
            handled.add(future)
        # Same bargain as analysis: a pause keeps what the pool had already
        # finished, so Resume does not pay for those frames a second time.
        for future in futures:
            if future not in handled and future.done() and not future.cancelled():
                store_vector(future)
    return done



@dataclass
class PlanResult:
    """Everything the culling pass decided, before person coverage runs."""

    groups: list[dict]
    scores: dict[int, PhotoScore]
    signals: dict[int, SelectionSignals]      # every photo, for coverage ranking
    selections: dict[int, GroupSelection]
    membership: dict[int, list[int]]

    def keeper_ids(self) -> set[int]:
        keepers: set[int] = set()
        for selection in self.selections.values():
            keepers.update(selection.keeper_ids)
        return keepers


def _selection_signals(photo: AnalysedPhoto, score: PhotoScore) -> SelectionSignals:
    face_sharp = score.axes.get("face_sharpness")
    return SelectionSignals(
        photo_id=photo.photo_id,
        quality=score.quality,
        eyes_open=photo.faces.worst_eyes_open,
        face_sharpness=None if face_sharp is None else face_sharp * 10.0,
        smile=photo.faces.smile,
        reason=score.reason,
        captured_at=photo.meta.captured_at,
        order=photo.photo_id,
    )


def plan(photos: list[AnalysedPhoto], settings: CullingSettings) -> PlanResult:
    """Group, score and select in one pure pass.

    ``PlanResult.groups`` are the DB-ready group records with stable 1-based
    ids; ``signals`` covers every photo so person coverage can rank frames that
    are not group leads.

    Scoring and selection are separate passes so the Auto Target stop's
    keep fraction can be applied between them: the floor needs the whole
    shoot's composite distribution, and a frame below it must not be
    selectable as a group lead (`select` only considers frames with no
    reason).
    """
    items = [
        SimilarityItem(
            photo_id=p.photo_id,
            captured_at=p.meta.captured_at,
            phash=p.phash,
            dhash=p.dhash,
            order=p.photo_id,
        )
        for p in photos
    ]
    groups: list[Group] = find_groups(items, settings, _scene_vectors(photos, settings))
    by_id = {p.photo_id: p for p in photos}

    scores: dict[int, PhotoScore] = {}
    signals_all: dict[int, SelectionSignals] = {}
    selections: dict[int, GroupSelection] = {}
    group_rows: list[dict] = []
    membership: dict[int, list[int]] = {}
    group_members: dict[int, tuple[list[AnalysedPhoto], str]] = {}

    # ---- 1. score every frame -------------------------------------------- #
    for idx, group in enumerate(groups, start=1):
        members = [by_id[pid] for pid in group.member_ids if pid in by_id]
        if len(members) < 2:
            continue
        group_members[idx] = (members, group.kind)
        median = group_median_sharpness([m.tech.sharpness for m in members if m.tech])
        for member in members:
            scores[member.photo_id] = score_photo(
                member.tech, member.faces, settings, median,
                relative_to_group=True,
            ) if member.tech else PhotoScore(
                verdict="reject", reason="unreadable")

    # Ungrouped photos are scored on their own (no relative blur gate).
    for photo in photos:
        if photo.photo_id in scores:
            continue
        scores[photo.photo_id] = score_photo(
            photo.tech, photo.faces, settings) if photo.tech else PhotoScore(
                verdict="reject", reason="unreadable")

    # ---- 2. the Auto Target floor ---------------------------------------- #
    apply_selection_floor(scores, settings)

    # ---- 3. signals and best-of-group selection -------------------------- #
    for idx, (members, kind) in group_members.items():
        signals: list[SelectionSignals] = []
        for member in members:
            signalled = _selection_signals(member, scores[member.photo_id])
            signals.append(signalled)
            signals_all[member.photo_id] = signalled
        gates = settings.gates()
        selection = select([s.photo_id for s in signals], signals,
                           gates.keep_min_per_group)
        selections[idx] = selection
        membership[idx] = [m.photo_id for m in members]
        lead_score = max((s.quality for s in signals
                          if s.photo_id == selection.lead_id), default=0.0)
        group_rows.append({
            "id": idx,
            "kind": kind,
            "size": len(members),
            "lead_id": selection.lead_id,
            "lead_score": round(lead_score, 4),
        })

    for photo in photos:
        if photo.photo_id in signals_all:
            continue
        signals_all[photo.photo_id] = _selection_signals(photo,
                                                         scores[photo.photo_id])

    return PlanResult(groups=group_rows, scores=scores, signals=signals_all,
                      selections=selections, membership=membership)


def apply_selection_floor(scores: dict[int, PhotoScore],
                          settings: CullingSettings) -> float | None:
    """Reject the frames below the Auto Target stop's keep fraction.

    The floor is a percentile of the frames that passed the gates, not a fixed
    composite: the composite is a weighted mean of 0..1 axes and its spread
    depends on the shoot (this wedding sits between 0.33 and 0.79), so an
    absolute cut-off would keep everything on one library and nothing on the
    next. Ranking against the shoot's own distribution is also what makes the
    stops behave like Aftershoot's keeper-count control.

    Rejections carry the existing ``target`` reason -- the same "trimmed to the
    selection you asked for" explanation the cull-to-target cap uses -- so no
    new rejection reason enters the data model.

    Returns the threshold it used, or None when no floor applies.
    """
    fraction = settings.selection_keep_fraction()
    if fraction is None:
        return None
    passing = sorted(s.quality for s in scores.values() if s.reason is None)
    if len(passing) < 2:
        return None
    keep_count = max(1, int(round(fraction * len(passing))))
    threshold = passing[len(passing) - keep_count]
    for score in scores.values():
        if score.reason is None and score.quality < threshold:
            score.verdict, score.reason = "reject", "target"
    return threshold


# --------------------------------------------------------------------------- #
# People across the shoot
# --------------------------------------------------------------------------- #

def cluster_people(store: Store, library_id: int,
                   settings: CullingSettings) -> list[PersonCluster]:
    """Cluster every describable face in the library into people.

    Reads the catalog rather than the in-memory photos so reused analysis (files
    that did not change since the last scan) contributes identities too.
    """
    if not settings.person_coverage:
        return []
    observations: list[FaceObservation] = []
    for row in store.faces_with_embeddings(library_id):
        vector = embedding_from_bytes(row.get("embedding"))
        if vector is None:
            continue
        observations.append(FaceObservation(
            face_id=int(row["face_id"]),
            photo_id=int(row["photo_id"]),
            captured_at=row.get("captured_at"),
            vector=vector,
            area_ratio=float(row.get("area_ratio") or 0.0),
            sharpness=float(row.get("sharpness") or 0.0),
            eyes_open=row.get("eyes_open"),
        ))
    clusters = cluster_faces(observations, match=settings.person_match,
                             merge=settings.person_merge)
    # User-confirmed merges are hard constraints, not suggestions: re-apply them
    # so a rescan never splits a person the photographer has curated.
    return apply_merge_groups(clusters, store.person_links(library_id, "merge"))


# --------------------------------------------------------------------------- #
# Scan orchestration
# --------------------------------------------------------------------------- #

@dataclass
class ScanResult:
    library_id: int
    total: int = 0
    analysed: int = 0
    reused: int = 0
    failed: int = 0
    groups: int = 0
    keepers: int = 0
    persons: int = 0
    uncovered: int = 0
    ingested: int = 0       # files copied into the working copy / backup
    ingest_reused: int = 0  # files already there, left alone
    cancelled: bool = False
    # Stopped on request but resumable: everything analysed so far is stored, so
    # continuing is the same scan again with the pause cleared.
    paused: bool = False
    elapsed: float = 0.0
    # One line per file the scan could not read ("<filename>: <Type>: <msg>"),
    # capped at 25: the count is ``failed``, this is the evidence.
    errors: list[str] = field(default_factory=list)


def read_failure_sample(errors: list[str]) -> str | None:
    """The cause behind a read failure, from the scan's sampled error lines.

    ``ScanResult.errors`` holds up to 25 ``"<filename>: <Type>: <message>"``
    lines, so this keeps the exception and its message and drops the filename:
    the grid already names the files, and what the user needs to see is the
    reason. Files usually fail the same way, so the first one is representative.
    """
    for line in errors:
        _filename, separator, reason = line.partition(": ")
        if separator and reason:
            return reason
    return None


def _copy_verified_atomic(source: Path, target: Path,
                          cancel_event: threading.Event,
                          pause_event: threading.Event) -> bool:
    """Copy one file via a same-folder temp, verified, then renamed.

    The destination is only ever replaced by a complete, hash-verified copy:
    an interruption (or cancel/pause mid-file) removes the temp and leaves
    whatever was there before untouched. Returns False when cancelled or
    paused before the rename. Metadata (mtime) is preserved on the temp
    before renaming, so the content key still recognises the copy.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, tmp_name = tempfile.mkstemp(
        dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        digest = hashlib.sha256()
        with os.fdopen(handle, "wb") as dst, source.open("rb") as src:
            while chunk := src.read(1024 * 1024):
                if cancel_event.is_set() or pause_event.is_set():
                    return False
                digest.update(chunk)
                dst.write(chunk)
            dst.flush()
            os.fsync(dst.fileno())
        # Verify what actually landed, not what we meant to write.
        check = hashlib.sha256()
        with tmp.open("rb") as fh:
            while chunk := fh.read(1024 * 1024):
                check.update(chunk)
        if check.digest() != digest.digest():
            raise OSError("verification failed: copied bytes differ from source")
        shutil.copystat(source, tmp)
        os.replace(tmp, target)
        return True
    finally:
        tmp.unlink(missing_ok=True)


def ingest_copy(source: Path, dest: Path, *, recursive: bool, extensions: set[str],
                progress: ProgressCb | None = None,
                cancel_event: threading.Event | None = None,
                pause_event: threading.Event | None = None) -> tuple[int, int]:
    """Copy the import set from ``source`` into ``dest``, preserving layout.

    Only files the import admits (the extension filter, the recursive flag)
    are copied, and only when the destination is missing one or the source
    changed — a rescan reuses the working copy instead of copying it again.
    Reuse requires the same size and the same nanosecond mtime (brief #8:
    whole-second mtime missed same-size edits inside one second). Copies are
    written to a temp file, SHA-256-verified against the source bytes, and
    atomically renamed over the destination, so an interruption never leaves
    a partial target. The source is only ever read: originals are never
    modified. Note the reuse check trusts size + ns-mtime, as the content
    key does; it does not re-hash the whole shoot on every rescan.
    """
    from .imaging import iter_images

    progress = progress or (lambda *_: None)
    cancel_event = cancel_event or threading.Event()
    pause_event = pause_event or threading.Event()
    files = iter_images(source, recursive=recursive, extensions=extensions)
    copied = reused = 0
    for index, path in enumerate(files, start=1):
        if cancel_event.is_set() or pause_event.is_set():
            break
        target = dest / path.relative_to(source)
        try:
            stat = path.stat()
            if (target.exists() and target.is_file()
                    and target.stat().st_size == stat.st_size
                    and target.stat().st_mtime_ns == stat.st_mtime_ns):
                reused += 1
            elif _copy_verified_atomic(path, target, cancel_event, pause_event):
                copied += 1
            else:
                break  # cancelled/paused mid-file; old copy (if any) intact
        except OSError as exc:
            raise ValueError(f"cannot copy {path.name}: {exc}") from exc
        if index % 100 == 0 or index == len(files):
            progress("ingesting", index, len(files),
                     f"Ingested {index}/{len(files)} photos")
    return copied, reused


def _worker_count() -> int:
    return max(1, min(8, (os.cpu_count() or 4)))


def cull_to_target(updates: list[tuple], ratio: float,
                   protected: set[int],
                   signals: dict[int, SelectionSignals]) -> list[tuple]:
    """Keep roughly ``ratio`` of the shoot, ranked by the shared score.

    "Cull to target" asks a different question from the gates: not "is this
    frame acceptable" but "how many frames do I want". Keepers are ranked by
    ``selection.ranking_key`` -- the same ordering that picks a group lead -- and
    everything past the target is rejected with reason ``target``, so the sheet
    can still say why a frame went.

    Coverage beats the target: a frame that is someone's only keeper is never
    dropped, which is why the achieved count can sit slightly above it.
    """
    if not updates:
        return updates
    limit = max(1, round(max(0.0, min(1.0, float(ratio))) * len(updates)))
    keeper_ids = {row[6] for row in updates if row[1] == "keep"}
    if len(keeper_ids) <= limit:
        return updates
    rankable = [signals[pid] for pid in keeper_ids if pid in signals]
    winners = {sig.photo_id for sig in rank(rankable)[:limit]}
    # Never drop a keeper just because no signal was recorded for it.
    winners |= {pid for pid in keeper_ids if pid not in signals}
    winners |= protected & keeper_ids
    capped: list[tuple] = []
    for quality, verdict, reason, gid, is_lead, covered_for, photo_id in updates:
        if verdict == "keep" and photo_id not in winners:
            verdict, reason = "reject", "target"
        capped.append((quality, verdict, reason, gid, is_lead, covered_for, photo_id))
    return capped


def run_scan(
    store: Store,
    library_id: int,
    settings: CullingSettings,
    progress: ProgressCb | None = None,
    cancel_event: threading.Event | None = None,
    force: bool = False,
    pause_event: threading.Event | None = None,
) -> ScanResult:
    started = time.monotonic()
    progress = progress or (lambda *_: None)
    cancel_event = cancel_event or threading.Event()
    pause_event = pause_event or threading.Event()
    library = store.get_library(library_id)
    if not library:
        raise ValueError(f"library {library_id} not found")

    root = Path(library["root_path"])
    result = ScanResult(library_id=library_id)

    # ---- 0. ingest: work on a copy, never on the originals --------------- #
    # Import options are sticky per library (they live in settings_json), so
    # changing ingest mode on an existing library is not a supported flow —
    # the working copy is the library once ingest is on.
    effective_root = root
    if settings.ingest:
        working = store.ingest_root(library_id)
        extensions = settings.import_extensions()
        if root.is_dir():
            copied, reused = ingest_copy(root, working, recursive=settings.recursive,
                                         extensions=extensions, progress=progress,
                                         cancel_event=cancel_event,
                                         pause_event=pause_event)
            result.ingested += copied
            result.ingest_reused += reused
            if settings.backup_dir:
                backup = Path(settings.backup_dir).expanduser()
                if not backup.is_dir():
                    raise ValueError(f"backup folder is not available: {backup}")
                if backup.resolve() == root.resolve() or root.resolve() in backup.resolve().parents:
                    raise ValueError("backup folder must not be inside the source folder")
                copied, reused = ingest_copy(root, backup, recursive=settings.recursive,
                                             extensions=extensions, progress=progress,
                                             cancel_event=cancel_event,
                                             pause_event=pause_event)
                result.ingested += copied
                result.ingest_reused += reused
            effective_root = working
        elif working.is_dir() and any(working.iterdir()):
            # The source is gone (a reformatted card) but the working copy is
            # still here: scan that. A rescan reuses the same working copy.
            progress("ingesting", 0, 0, "Source folder is gone — using the working copy")
            effective_root = working
        if pause_event.is_set():
            result.paused = True
            result.elapsed = time.monotonic() - started
            return result
        if cancel_event.is_set():
            result.cancelled = True
            result.elapsed = time.monotonic() - started
            return result

    progress("discovering", 0, 0, "Finding images")

    files = iter_images(effective_root, recursive=settings.recursive,
                        extensions=settings.import_extensions())
    result.total = len(files)
    # Reconcile before anything else reads the catalog: rows for deleted,
    # moved or newly excluded files are marked missing (decisions preserved)
    # so review, stats and export stop showing them (brief #6).
    store.reconcile_photos(library_id, [str(path) for path in files])
    if not files:
        store.replace_groups(library_id, [])
        store.replace_persons(library_id, [])
        store.update_library_settings(library_id, settings.to_dict())
        progress("done", 0, 0, "No images found")
        return result

    # ---- 1. register files, decide what needs analysis -------------------- #
    pending: list[tuple[Path, int, str]] = []
    photos: list[AnalysedPhoto] = []
    stored_by_path = {row["path"]: row for row in store.stored_analysis(library_id)}
    faces_by_photo = store.faces_for([r["id"] for r in stored_by_path.values()])

    for index, path in enumerate(files, start=1):
        try:
            st = path.stat()
            key = content_key(path)
        except OSError:
            continue
        # The previous key must be read before upsert_photo overwrites it:
        # comparing against the row afterwards always matches, so a replaced
        # frame would keep the old scores, faces and verdict (brief #1).
        previous = stored_by_path.get(str(path))
        photo_id = store.upsert_photo(library_id, path, key, st.st_size, st.st_mtime)
        row = store.stored_analysis_for(photo_id)
        reuse = (not force and previous is not None
                 and previous["content_key"] == key
                 and row is not None
                 and row["analysis_version"] == ANALYSIS_VERSION
                 and row["error"] is None and row["sharpness"] is not None)
        if reuse:
            photos.append(_from_row(row, faces_by_photo.get(photo_id, [])))
            result.reused += 1
        else:
            pending.append((path, photo_id, key))
        if pause_event.is_set():
            # Pausing here is safe: every row registered so far is real, and a
            # resume picks up the rest without re-reading what is already known.
            result.paused = True
            result.elapsed = time.monotonic() - started
            return result
        if index % 200 == 0:
            progress("discovering", index, len(files), "Registering files")

    # ---- 2. analyse pending files ----------------------------------------- #
    analyzer = FaceAnalyzer()
    # Semantic confirmation is opt-in per library. Loading the session here (on
    # the main thread, before the pool) means the workers share one already-built
    # session; a missing runtime or model just leaves the gate hash-only.
    # Built even when nothing is pending: a library that switched the model on
    # after its first scan has rows with no vector, and the second pass below is
    # where those get filled.
    embedder: SceneEmbedder | None = None
    if settings.semantic_dedup:
        candidate = SceneEmbedder()
        embedder = candidate if candidate.available else None
    total_pending = len(pending)
    note = "" if analyzer.available else " (faces unavailable)"
    if settings.semantic_dedup and pending and embedder is None:
        note += " (scene model missing: hash-only grouping)"
    progress("analyzing", 0, total_pending,
             f"Analysing {total_pending} photos{note}")
    done = 0
    lock = threading.Lock()

    def analyse_one(item: tuple[Path, int, str]) -> AnalysedPhoto:
        path, photo_id, key = item
        # No inline embedding: the vector is only worth computing for frames a
        # hash candidate pair touches, and that is not known until every file is
        # decoded (`_attach_scene_vectors`).
        meta, tech, faces, error, p_hash, d_hash, _inline_scene = analyse_file(
            path, analyzer)
        return AnalysedPhoto(
            photo_id=photo_id, path=str(path), filename=path.name, meta=meta,
            tech=tech, faces=faces, phash=p_hash, dhash=d_hash, error=error,
            content_key=key, scene_embedding=None,
        )

    def handle(future, item) -> None:
        nonlocal done
        path, photo_id, key = item
        try:
            photo = future.result()
        except Exception as exc:  # noqa: BLE001 - a single bad file must not abort
            photo = AnalysedPhoto(
                photo_id=photo_id, path=str(path), filename=path.name,
                meta=ImageMeta(width=0, height=0), tech=None,
                faces=FaceMetrics(faces=[], available=False),
                error=f"{type(exc).__name__}: {exc}", content_key=key,
            )
        store.update_analysis(photo_id, photo.analysis_payload(), ANALYSIS_VERSION)
        if photo.error:
            result.failed += 1
            if len(result.errors) < 25:
                result.errors.append(f"{photo.filename}: {photo.error}")
        with lock:
            done += 1
            result.analysed += 1
            if done % 10 == 0 or done == total_pending:
                progress("analyzing", done, total_pending,
                         f"Analysed {done}/{total_pending}")
        photos.append(photo)

    if pending:
        handled: set = set()
        stopped = False
        with ThreadPoolExecutor(max_workers=_worker_count()) as pool:
            futures = {pool.submit(analyse_one, item): item for item in pending}
            for future in as_completed(futures):
                if cancel_event.is_set() or pause_event.is_set():
                    for f in futures:
                        f.cancel()
                    stopped = True
                    break
                handle(future, futures[future])
                handled.add(future)
        if stopped and pause_event.is_set() and not cancel_event.is_set():
            # The pool has shut down by now, so every frame the workers had
            # already finished is waiting here. Storing them is the difference
            # between "paused" and "paused and threw away the last batch": a
            # resume only has to look at what was never analysed. Futures that
            # were cancelled raise if asked, so only completed ones are kept.
            for future, item in futures.items():
                if future not in handled and future.done() and not future.cancelled():
                    handle(future, item)
        if pause_event.is_set():
            # Grouping and selection have not run, so the sheet keeps whatever
            # verdicts it had; the analyses that did finish are stored and a
            # resume reuses them instead of looking at those frames again.
            result.paused = True
            result.elapsed = time.monotonic() - started
            return result
        if cancel_event.is_set():
            result.cancelled = True
            result.elapsed = time.monotonic() - started
            return result

    # ---- 2b. scene vectors, only where the gate can use them -------------- #
    if settings.semantic_dedup:
        _attach_scene_vectors(photos, settings, embedder, store, progress,
                              cancel_event, pause_event)
        if pause_event.is_set():
            result.paused = True
            result.elapsed = time.monotonic() - started
            return result
        if cancel_event.is_set():
            result.cancelled = True
            result.elapsed = time.monotonic() - started
            return result

    # ---- 3. group, score, select ------------------------------------------ #
    progress("grouping", 0, len(photos), "Grouping similar shots")
    planned = plan(photos, settings)
    group_rows, scores = planned.groups, planned.scores
    selections, membership = planned.selections, planned.membership

    # ---- 4. people: cluster identities, then guarantee coverage ----------- #
    progress("persons", 0, len(photos), "Clustering people")
    clusters = cluster_people(store, library_id, settings)
    group_keepers = planned.keeper_ids()
    promotions = coverage_promotions(
        clusters, planned.signals, group_keepers,
        min_photos=settings.person_min_photos,
        min_face_ratio=settings.person_min_face_ratio,
    ) if clusters else []
    # Person ids are namespaced per library, exactly like group ids, so the
    # photo-level pointer must use the same global id the persons rows get.
    person_offset = library_id * Store.PERSON_ID_STRIDE
    covered = {p.photo_id: person_offset + p.person for p in promotions}

    # Group ids live in a per-library namespace: `groups.id` is a global primary
    # key, so library 2 must not reuse library 1's group 1.
    offset = library_id * Store.GROUP_ID_STRIDE
    updates: list[tuple] = []
    group_of: dict[int, int] = {}
    lead_of: dict[int, int] = {}
    for row in group_rows:
        local_id = row["id"]
        row["id"] = local_id + offset
        for member_id in membership[local_id]:
            group_of[member_id] = row["id"]
        lead_of[row["id"]] = selections[local_id].lead_id

    keepers = 0
    final_keepers: set[int] = set()
    for photo in photos:
        score = scores.get(photo.photo_id)
        if score is None:
            continue
        reason = score.reason
        verdict = score.verdict
        gid = group_of.get(photo.photo_id)
        is_lead = 0
        if gid is not None:
            is_lead = 1 if lead_of.get(gid) == photo.photo_id else 0
            if photo.photo_id in group_keepers:
                verdict, reason = "keep", None
            elif reason is None:
                verdict, reason = "reject", "duplicate"
        covered_for = covered.get(photo.photo_id)
        if covered_for is not None:
            # Coverage only ever adds a keeper. A technical reason is preserved
            # so the UI can explain the compromise; "duplicate" is not, because
            # this frame is now the keeper for that person.
            verdict = "keep"
            if reason == "duplicate":
                reason = None
        if verdict == "keep":
            keepers += 1
            final_keepers.add(photo.photo_id)
        updates.append((score.quality, verdict, reason, gid, is_lead,
                        covered_for, photo.photo_id))

    # ---- 5. optional target cap ------------------------------------------ #
    if settings.target_ratio:
        updates = cull_to_target(updates, settings.target_ratio, set(covered),
                                 planned.signals)
        keepers = sum(1 for row in updates if row[1] == "keep")
        final_keepers = {row[6] for row in updates if row[1] == "keep"}

    store.replace_groups(library_id, group_rows)
    store.update_decisions(updates)
    store.update_library_settings(library_id, settings.to_dict())

    if clusters:
        rows = build_person_rows(
            clusters, final_keepers, offset=person_offset,
            min_photos=settings.person_min_photos,
            min_face_ratio=settings.person_min_face_ratio,
        )
        store.replace_persons(
            library_id, rows,
            [(row["id"], face_id) for row in rows for face_id in row["face_ids"]],
        )
        result.persons = len(rows)
        result.uncovered = sum(1 for row in rows
                                if row["required"] and not row["covered"])
    else:
        store.replace_persons(library_id, [])

    result.groups = len(group_rows)
    result.keepers = keepers
    result.elapsed = time.monotonic() - started
    people = f" · {result.persons} people" if result.persons else ""
    ingested = ""
    if result.ingested or result.ingest_reused:
        ingested = (f" · ingested {result.ingested} photos "
                    f"({result.ingest_reused} already in the working copy)")
    progress("done", len(photos), len(photos),
             f"{keepers} keepers · {len(group_rows)} groups{people} · "
             f"{result.elapsed:.1f}s{ingested}")
    return result


def _from_row(row: dict, faces: list[dict]) -> AnalysedPhoto:
    tech = TechnicalMetrics(
        sharpness=row.get("sharpness") or 0.0,
        tenengrad=row.get("tenengrad") or 0.0,
        clip_hi=row.get("clip_hi") or 0.0,
        clip_lo=row.get("clip_lo") or 0.0,
        mean_luma=row.get("mean_luma") or 0.0,
        p95_luma=0.0,
        noise=row.get("noise") or 0.0,
        contrast=row.get("contrast") or 0.0,
        # None means "no subject region measured" (old row, or a tiny frame),
        # which drops the axis instead of scoring it as 0.
        subject_sharpness=row.get("subject_sharpness"),
        bg_separation=row.get("bg_separation"),
        bimodality=row.get("bimodality") or 0.0,
        shadow_clipped=bool(row.get("shadow_clipped")),
        highlight_clipped=bool(row.get("highlight_clipped")),
        color_harmony=row.get("color_harmony") or 0.0,
    )
    face_objs = [
        Face(
            x=f.get("x") or 0, y=f.get("y") or 0, w=f.get("w") or 0, h=f.get("h") or 0,
            eyes_open=f.get("eyes_open"), smile=f.get("smile"),
            yaw=f.get("yaw"), pitch=f.get("pitch"),
            sharpness=f.get("sharpness") or 0.0,
            area_ratio=f.get("area_ratio") or 0.0,
            clip_hi=f.get("clip_hi"),
            clip_lo=f.get("clip_lo"),
            mean_luma=f.get("mean_luma"),
        )
        for f in faces
    ]
    meta = ImageMeta(
        width=row.get("width") or 0, height=row.get("height") or 0,
        captured_at=row.get("captured_at"), camera=row.get("camera"),
        lens=row.get("lens"), iso=row.get("iso"), shutter=row.get("shutter"),
        aperture=row.get("aperture"), focal_len=row.get("focal_len"),
    )
    return AnalysedPhoto(
        photo_id=row["id"], path=row["path"], filename=row["filename"],
        meta=meta, tech=tech, faces=FaceMetrics(faces=face_objs, available=True),
        phash=row.get("phash"), dhash=row.get("dhash"), error=row.get("error"),
        content_key=row.get("content_key") or "",
        scene_embedding=scene_from_bytes(row.get("scene_embedding")),
    )
