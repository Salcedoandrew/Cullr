from __future__ import annotations

from pathlib import Path

import pytest

from culler.config import RATING_CATEGORIES, CullingSettings, default_rating_scheme
from culler.db import Store
from culler.export import copy_keepers, write_csv, write_sidecars
from culler.pipeline import run_scan


@pytest.fixture
def library(store_and_folder):
    store, folder = store_and_folder
    library = store.create_or_get_library(str(folder))
    run_scan(store, library["id"], CullingSettings(), force=True)
    return store, library["id"], folder


@pytest.fixture
def store_and_folder(tmp_path: Path, photo_dir):
    return Store(tmp_path / "catalog.db"), photo_dir


def test_sidecars_carry_rating_and_label(library):
    store, library_id, folder = library
    result = write_sidecars(store, library_id, only_raw=False)
    assert result.written == 6
    assert result.errors == []

    sidecars = sorted(folder.glob("*.xmp"))
    assert len(sidecars) == 6

    keepers = [r for r in store.photos(library_id) if r["verdict"] == "keep"]
    rejects = [r for r in store.photos(library_id) if r["verdict"] == "reject"]
    assert keepers and rejects

    keep_text = (folder / f"{keepers[0]['filename']}.xmp").read_text()
    assert 'xmp:Rating="1"' in keep_text
    assert 'xmp:Label="Green"' in keep_text

    reject_text = (folder / f"{rejects[0]['filename']}.xmp").read_text()
    assert 'xmp:Rating="-1"' in reject_text
    assert 'xmp:Label="Red"' in reject_text


def test_sidecar_only_raw_by_default(library):
    store, library_id, _folder = library
    result = write_sidecars(store, library_id, only_raw=True)
    assert result.written == 0
    assert result.skipped == 6


def test_sidecars_can_leave_existing_files_alone(library):
    store, library_id, folder = library
    keeper = next(r for r in store.photos(library_id) if r["verdict"] == "keep")
    sidecar = folder / f"{keeper['filename']}.xmp"
    sidecar.write_text("hand-rated in Lightroom", encoding="utf-8")

    result = write_sidecars(store, library_id, only_raw=False, overwrite=False)
    assert result.skipped >= 1
    assert sidecar.read_text(encoding="utf-8") == "hand-rated in Lightroom"

    # Even overwriting must not destroy a sidecar Cullr cannot parse: it is
    # left exactly as found and the failure is reported (brief #3).
    result = write_sidecars(store, library_id, only_raw=False)
    assert sidecar.read_text(encoding="utf-8") == "hand-rated in Lightroom"
    assert any(sidecar.name in error for error in result.errors)


def test_star_overrides_rating(library):
    store, library_id, folder = library
    keeper = next(r for r in store.photos(library_id) if r["verdict"] == "keep")
    store.set_user_decision(keeper["id"], "pick", star=5)
    write_sidecars(store, library_id, only_raw=False)
    text = (folder / f"{keeper['filename']}.xmp").read_text()
    assert 'xmp:Rating="5"' in text


def test_copy_keepers_creates_one_file_per_keeper(library, tmp_path):
    store, library_id, _folder = library
    dest = tmp_path / "delivery"
    result = copy_keepers(store, library_id, str(dest))
    keepers = [r for r in store.photos(library_id) if r["verdict"] == "keep"]
    assert result.copied == len(keepers)
    assert len(list(dest.iterdir())) == len(keepers)


def test_copy_keepers_never_overwrites_an_existing_file(library, tmp_path):
    """Brief #5: the <stem>_<id> fallback was chosen without checking it too
    was free, so a repeat export could overwrite an earlier delivery."""
    store, library_id, _folder = library
    dest = tmp_path / "delivery"
    dest.mkdir()
    keeper = next(r for r in store.photos(library_id) if r["verdict"] == "keep")
    name = Path(keeper["path"]).name
    stem, suffix = Path(name).stem, Path(name).suffix
    (dest / name).write_bytes(b"earlier delivery")
    (dest / f"{stem}_{keeper['id']}{suffix}").write_bytes(b"fallback taken too")

    result = copy_keepers(store, library_id, str(dest))
    assert result.errors == []
    assert (dest / name).read_bytes() == b"earlier delivery"
    assert (dest / f"{stem}_{keeper['id']}{suffix}").read_bytes() == b"fallback taken too"
    delivered = [p for p in dest.iterdir()
                 if p.read_bytes() not in (b"earlier delivery", b"fallback taken too")]
    assert len(delivered) == result.copied

    # And again: a second export adds new files, overwriting none of the first.
    before = {p.name: p.read_bytes() for p in dest.iterdir()}
    again = copy_keepers(store, library_id, str(dest))
    assert again.copied == result.copied
    for filename, data in before.items():
        assert (dest / filename).read_bytes() == data


def test_csv_report_matches_photo_count(library, tmp_path):
    store, library_id, _folder = library
    target = tmp_path / "report.csv"
    result = write_csv(store, library_id, str(target))
    lines = target.read_text().strip().splitlines()
    assert result.written == 6
    assert len(lines) == 7  # header + 6 photos
    assert lines[0].startswith("filename,path,decision,decided_by,reason")


def test_a_custom_scheme_is_written_to_the_sidecar(library):
    store, library_id, folder = library
    keeper = next(r for r in store.photos(library_id) if r["verdict"] == "keep")
    scheme = default_rating_scheme()
    scheme["selected"] = {"stars": 2, "color": "Blue"}

    write_sidecars(store, library_id, only_raw=False, scheme=scheme)

    text = (folder / f"{keeper['filename']}.xmp").read_text()
    assert 'xmp:Rating="2"' in text
    assert 'xmp:Label="Blue"' in text


def test_each_reject_reason_reads_its_own_row(library):
    store, library_id, folder = library
    scheme = default_rating_scheme()
    scheme["duplicate"] = {"stars": 0, "color": "Yellow"}
    scheme["blurry"] = {"stars": 3, "color": "Purple"}

    write_sidecars(store, library_id, only_raw=False, scheme=scheme)

    rows = {r["filename"]: r for r in store.photos(library_id)}
    duplicate = next(r for r in rows.values() if r["reason"] == "duplicate")
    assert 'xmp:Label="Yellow"' in (folder / f"{duplicate['filename']}.xmp").read_text()

    blurred = rows["IMG_0102.jpg"]       # the deliberately soft burst frame
    assert blurred["reason"] == "blurry"
    blurred_text = (folder / "IMG_0102.jpg.xmp").read_text()
    assert 'xmp:Rating="3"' in blurred_text
    assert 'xmp:Label="Purple"' in blurred_text


def test_a_chosen_star_still_wins_over_the_scheme(library):
    store, library_id, folder = library
    keeper = next(r for r in store.photos(library_id) if r["verdict"] == "keep")
    store.set_user_decision(keeper["id"], "pick", star=5)
    scheme = default_rating_scheme()
    scheme["selected"] = {"stars": 2, "color": "Blue"}

    write_sidecars(store, library_id, only_raw=False, scheme=scheme)

    text = (folder / f"{keeper['filename']}.xmp").read_text()
    assert 'xmp:Rating="5"' in text
    assert 'xmp:Label="Blue"' in text


def _raw_library(tmp_path: Path, names: list[str]):
    """Catalog rows for RAW files without decoding them (export never does)."""
    folder = tmp_path / "raws"
    folder.mkdir()
    store = Store(tmp_path / "catalog.db")
    library_id = store.create_or_get_library(str(folder))["id"]
    ids = {}
    for name in names:
        path = folder / name
        path.write_bytes(b"raw-bytes")
        ids[name] = store.upsert_photo(library_id, path, name, 9, 1.0)
    return store, library_id, folder, ids


def test_raw_sidecar_uses_the_lightroom_stem_name(tmp_path):
    """Brief #2: Lightroom reads IMG.xmp beside IMG.CR3, not IMG.CR3.xmp."""
    store, library_id, folder, _ids = _raw_library(tmp_path, ["IMG_0001.CR3"])
    result = write_sidecars(store, library_id, only_raw=True)
    assert result.written == 1
    assert (folder / "IMG_0001.xmp").exists()
    assert not (folder / "IMG_0001.CR3.xmp").exists()
    assert 'xmp:Rating="1"' in (folder / "IMG_0001.xmp").read_text()


def test_same_stem_raw_files_do_not_clobber_one_sidecar(tmp_path):
    """IMG.CR3 + IMG.NEF share IMG.xmp in Lightroom's convention. Differing
    decisions must be reported, not silently overwritten by the second."""
    store, library_id, folder, ids = _raw_library(
        tmp_path, ["IMG_0001.CR3", "IMG_0001.NEF"])
    store.update_decisions([
        (0.9, "keep", None, None, 0, None, ids["IMG_0001.CR3"]),
        (0.1, "reject", "blurry", None, 0, None, ids["IMG_0001.NEF"]),
    ])
    result = write_sidecars(store, library_id, only_raw=True)
    assert result.written == 1
    assert result.skipped == 1
    assert result.errors and "IMG_0001.xmp" in result.errors[0]
    assert 'xmp:Rating="1"' in (folder / "IMG_0001.xmp").read_text()


LIGHTROOM_XMP = """<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="Adobe XMP Core 7.0">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about=""
    xmlns:xmp="http://ns.adobe.com/xap/1.0/"
    xmlns:dc="http://purl.org/dc/elements/1.1/"
    xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"
    xmp:Rating="5" xmp:Label="Blue" crs:Exposure2012="+0.75">
   <dc:subject><rdf:Bag><rdf:li>ceremony</rdf:li><rdf:li>family</rdf:li></rdf:Bag></dc:subject>
   <xmp:Rating>5</xmp:Rating>
   <xmp:Label>Blue</xmp:Label>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>
"""


def test_overwrite_merges_rating_and_preserves_other_metadata(library):
    """Brief #3: only rating/label change; edits and keywords survive."""
    store, library_id, folder = library
    keeper = next(r for r in store.photos(library_id) if r["verdict"] == "keep")
    sidecar = folder / f"{keeper['filename']}.xmp"
    sidecar.write_text(LIGHTROOM_XMP, encoding="utf-8")

    result = write_sidecars(store, library_id, only_raw=False)
    assert result.errors == []
    text = sidecar.read_text(encoding="utf-8")
    assert 'xmp:Rating="1"' in text and "<xmp:Rating>1</xmp:Rating>" in text
    assert 'xmp:Label="Green"' in text
    assert "ceremony" in text and "family" in text
    assert 'Exposure2012="+0.75"' in text


def test_interrupted_sidecar_write_leaves_the_original_intact(library, monkeypatch):
    """Brief #3: the write is atomic — a failure at replace time cannot leave
    a half-written sidecar where Lightroom's metadata used to be."""
    import culler.export as export_mod

    store, library_id, folder = library
    keeper = next(r for r in store.photos(library_id) if r["verdict"] == "keep")
    sidecar = folder / f"{keeper['filename']}.xmp"
    sidecar.write_text(LIGHTROOM_XMP, encoding="utf-8")

    def boom(*_args, **_kwargs):
        raise OSError("simulated interruption")

    monkeypatch.setattr(export_mod.os, "replace", boom)
    result = write_sidecars(store, library_id, only_raw=False)
    assert sidecar.read_text(encoding="utf-8") == LIGHTROOM_XMP
    assert any(sidecar.name in error for error in result.errors)
    assert not list(folder.glob("*.tmp*")), "temp file must be cleaned up"


def test_the_untouched_scheme_is_the_old_hardcoded_pair():
    """The default is not a new default: it is exactly what shipped before."""
    scheme = CullingSettings().rating_scheme
    assert scheme["selected"] == {"stars": 1, "color": "Green"}
    for key in ("highlights", "blurry", "closed_eyes", "duplicate", "unrated"):
        assert scheme[key] == {"stars": -1, "color": "Red"}
