"""Export decisions: XMP sidecars, keeper copies, CSV report.

XMP is the interchange format every serious tool reads. Following Aftershoot's
RAW workflow (and photo-pipeline's), originals are never modified: a sidecar is
written next to the file.

* keep  -> ``xmp:Rating="1"`` and ``xmp:Label="Green"``
* reject -> ``xmp:Rating="-1"`` (the XMP "rejected" value) and ``xmp:Label="Red"``
* star overrides the rating when the photographer set one

Those two lines are the *default* scheme. The real star/colour for each
outcome lives in ``CullingSettings.rating_scheme`` (selected, highlights,
blurry, closed eyes, duplicates, everything else), which the dialog's Stars &
Colors panel edits; ``_rating`` reads it and falls back to the default pair, so
an untouched shoot writes exactly what it always did.

The sidecar path for a RAW file is ``<stem>.xmp`` (``IMG_0001.xmp`` beside
``IMG_0001.CR3``), which is the name Lightroom Classic reads. Other formats
keep ``<filename>.xmp``; for JPEG/TIFF an external sidecar is only read when
the application is configured to use one, so ``mode="sidecar_all"`` is
offered explicitly. Two RAW files sharing a stem (``IMG.CR3`` + ``IMG.NEF``)
map to the one Lightroom sidecar: the first decision wins, a differing second
decision is reported as an error instead of silently clobbering it.
"""

from __future__ import annotations

import csv
import os
import shutil
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

from .config import RATING_REASONS, RAW_EXTENSIONS, default_rating_scheme
from .db import Store

XMP_TEMPLATE = """<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="Cullr 0.2">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about=""
    xmlns:xmp="http://ns.adobe.com/xap/1.0/"
    xmp:Rating="{rating}"
    xmp:Label="{label}">
   <xmp:Rating>{rating}</xmp:Rating>
   <xmp:Label>{label}</xmp:Label>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>
"""


@dataclass
class ExportResult:
    written: int = 0
    copied: int = 0
    skipped: int = 0
    dest: str | None = None
    errors: list[str] = None

    def __post_init__(self) -> None:
        if self.errors is None:
            self.errors = []


def _effective(row: dict) -> str:
    """Normalised decision: "pick" is a human keep, everything else is reject."""
    raw = row.get("user_decision") or row.get("verdict") or "keep"
    return "keep" if raw in ("keep", "pick") else "reject"


def rating_category(row: dict) -> str:
    """Which editable scheme row this frame belongs to.

    Rejections map by reason, so a blown highlight can be ★2 Blue while a soft
    frame stays ✗ Red. Anything without its own row -- underexposed, a
    cull-to-target drop, an unreadable file -- lands in ``unrated``.
    """
    if _effective(row) == "keep":
        return "selected"
    return RATING_REASONS.get(row.get("reason") or "", "unrated")


def _rating(row: dict, scheme: dict | None = None) -> tuple[int, str]:
    scheme = scheme or default_rating_scheme()
    entry = scheme.get(rating_category(row)) or scheme["unrated"]
    star = int(row.get("star") or 0)
    if _effective(row) == "keep" and star > 0:
        return star, entry["color"]
    return int(entry["stars"]), entry["color"]


# Namespaces Lightroom writes, registered so a merge re-serialises them with
# their usual prefixes instead of ns0/ns1 (semantically equal, but a sidecar
# a photographer opens should still look like a Lightroom sidecar).
for _prefix, _uri in (
    ("x", "adobe:ns:meta/"),
    ("rdf", "http://www.w3.org/1999/02/22-rdf-syntax-ns#"),
    ("xmp", "http://ns.adobe.com/xap/1.0/"),
    ("xmpMM", "http://ns.adobe.com/xap/1.0/mm/"),
    ("dc", "http://purl.org/dc/elements/1.1/"),
    ("photoshop", "http://ns.adobe.com/photoshop/1.0/"),
    ("crs", "http://ns.adobe.com/camera-raw-settings/1.0/"),
    ("tiff", "http://ns.adobe.com/tiff/1.0/"),
    ("exif", "http://ns.adobe.com/exif/1.0/"),
    ("aux", "http://ns.adobe.com/exif/1.0/aux/"),
    ("lr", "http://ns.adobe.com/lightroom/1.0/"),
    ("Iptc4xmpCore", "http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/"),
):
    ET.register_namespace(_prefix, _uri)

_RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
_XMP = "{http://ns.adobe.com/xap/1.0/}"


def _merged_xmp(existing: str, rating: int, label: str) -> str:
    """Existing XMP with only Rating/Label replaced (brief #3).

    Edits, keywords and everything else Lightroom stored survive. Raises
    ValueError when the document cannot be understood — the caller then
    leaves the file exactly as found rather than destroying it.
    """
    try:
        root = ET.fromstring(existing.encode("utf-8"))
    except ET.ParseError as exc:
        raise ValueError(f"existing sidecar is not parseable XMP ({exc})") from exc
    descriptions = list(root.iter(f"{_RDF}Description"))
    if not descriptions:
        raise ValueError("existing sidecar has no rdf:Description to merge into")
    target = next(
        (d for d in descriptions if d.get(f"{_RDF}about") in ("", None)),
        descriptions[0],
    )
    target.set(f"{_XMP}Rating", str(rating))
    target.set(f"{_XMP}Label", label)
    for tag, value in (("Rating", str(rating)), ("Label", label)):
        element = target.find(f"{_XMP}{tag}")
        if element is not None:
            element.text = value
    body = ET.tostring(root, encoding="unicode")
    return ('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
            f"{body}\n"
            '<?xpacket end="w"?>\n')


def _atomic_write_text(path: Path, text: str) -> None:
    """Write via a same-folder temp file + rename, so an interruption can
    never leave a half-written sidecar in place of the original."""
    handle, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def sidecar_path(path: Path) -> Path:
    """Where a frame's sidecar lives. RAW uses Lightroom's stem convention."""
    if path.suffix.lower() in RAW_EXTENSIONS:
        return path.with_suffix(".xmp")
    return path.with_suffix(path.suffix + ".xmp")


def write_sidecars(store: Store, library_id: int, only_raw: bool = True,
                   include_rejects: bool = True, overwrite: bool = True,
                   scheme: dict | None = None) -> ExportResult:
    """Write one sidecar per frame.

    ``overwrite=False`` leaves an existing sidecar alone: a photographer who has
    already rated frames in Lightroom should not have those ratings replaced by
    the cull's opinion just because they exported twice. With overwrite on
    (the default), only Rating/Label are merged into the existing document —
    edits and keywords survive — and the write is atomic. A sidecar Cullr
    cannot parse is left untouched and reported, never replaced.
    """
    result = ExportResult()
    claimed: dict[Path, tuple[int, str, str]] = {}
    for row in store.photos(library_id, "all", sort="name"):
        path = Path(row["path"])
        if row.get("error") and row.get("quality") is None:
            result.skipped += 1
            continue
        decision = _effective(row)
        if not include_rejects and decision != "keep":
            result.skipped += 1
            continue
        if only_raw and path.suffix.lower() not in RAW_EXTENSIONS:
            result.skipped += 1
            continue
        rating, label = _rating(row, scheme)
        sidecar = sidecar_path(path)
        prior = claimed.get(sidecar)
        if prior is not None:
            # Same-stem RAW pair sharing one Lightroom sidecar (brief #2).
            result.skipped += 1
            if prior[:2] != (rating, label):
                result.errors.append(
                    f"{sidecar.name}: {path.name} and {prior[2]} share this "
                    f"sidecar but have different ratings; kept {prior[2]}'s")
            continue
        claimed[sidecar] = (rating, label, path.name)
        if not overwrite and sidecar.exists():
            result.skipped += 1
            continue
        try:
            if sidecar.exists():
                text = _merged_xmp(
                    sidecar.read_text(encoding="utf-8-sig"), rating, label)
            else:
                text = XMP_TEMPLATE.format(rating=rating, label=escape(label))
            _atomic_write_text(sidecar, text)
            result.written += 1
        except (OSError, ValueError) as exc:
            result.skipped += 1
            result.errors.append(f"{sidecar.name}: {exc}")
    return result


def _copy_exclusive(src: Path, target: Path, photo_id: int) -> Path:
    """Copy to the first free name, reserving it exclusively (brief #5).

    Names tried: ``IMG.jpg``, ``IMG_<id>.jpg``, ``IMG_<id>_2.jpg``, … The
    reservation is the create itself (O_EXCL), so a pre-existing fallback —
    or a file appearing mid-export — is never overwritten. A failed copy
    removes its own partial file and nothing else.
    """
    candidates = [target / src.name,
                  target / f"{src.stem}_{photo_id}{src.suffix}"]
    candidates += [target / f"{src.stem}_{photo_id}_{n}{src.suffix}"
                   for n in range(2, 1000)]
    for out in candidates:
        try:
            handle = os.open(out, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
        except FileExistsError:
            continue
        try:
            with os.fdopen(handle, "wb") as dst, src.open("rb") as source:
                shutil.copyfileobj(source, dst)
            shutil.copystat(src, out)
        except BaseException:
            out.unlink(missing_ok=True)
            raise
        return out
    raise OSError(f"no free destination name for {src.name} in {target}")


def copy_keepers(store: Store, library_id: int, dest: str) -> ExportResult:
    target = Path(dest).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    result = ExportResult(dest=str(target))
    for row in store.photos(library_id, "all", sort="name"):
        if _effective(row) != "keep":
            continue
        src = Path(row["path"])
        if not src.exists():
            result.errors.append(f"missing: {src}")
            continue
        try:
            _copy_exclusive(src, target, int(row["id"]))
            result.copied += 1
        except OSError as exc:
            result.errors.append(f"{src.name}: {exc}")
    return result


def write_csv(store: Store, library_id: int, dest: str) -> ExportResult:
    target = Path(dest).expanduser()
    if target.is_dir() or target.suffix == "":
        target.mkdir(parents=True, exist_ok=True)
        target = target / "culling-report.csv"
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
    rows = store.photos(library_id, "all", sort="name")
    with target.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "filename", "path", "decision", "decided_by", "reason", "quality",
            "sharpness", "mean_luma", "clip_hi", "clip_lo", "noise", "face_count",
            "eyes_open", "group_id", "is_lead", "star",
        ])
        for r in rows:
            writer.writerow([
                r.get("filename"), r.get("path"), _effective(r),
                "you" if r.get("user_decision") else "ai", r.get("reason") or "",
                f"{r.get('quality') or 0:.4f}", f"{r.get('sharpness') or 0:.1f}",
                f"{r.get('mean_luma') or 0:.4f}", f"{r.get('clip_hi') or 0:.4f}",
                f"{r.get('clip_lo') or 0:.4f}", f"{r.get('noise') or 0:.2f}",
                r.get("face_count") or 0,
                "" if r.get("worst_eyes_open") is None else f"{r['worst_eyes_open']:.2f}",
                r.get("group_id") or "", int(bool(r.get("is_lead"))), r.get("star") or 0,
            ])
    return ExportResult(written=len(rows), dest=str(target))
