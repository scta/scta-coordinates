#!/usr/bin/env python
"""
Export a codex's page files from the raw working folder into this repo, without
their text:

  python scripts/export.py cod-j88c01 cod-j88c02        # from ../scta-coordinates-raw
  python scripts/export.py cod-j88c01 --raw ../scta-coordinates
  python scripts/export.py cod-j88c01 --dry-run         # report only

Reads <raw>/<codex>/page/<page>.xml (PAGE XML from kraken or Transkribus, with
OCR text) and writes <codex>/<page>.xml here: the same file with every
<TextEquiv> and <Word> (and what is inside them) and <TranskribusMetadata>
removed. Everything else stays: text regions, text lines and their ids,
Coords, Baseline, reading order, the image's file name and size on <Page>, and
<Metadata> (Creator, Created, LastChange, Comments). The output is
pretty-printed, so the same input always gives the same bytes.

These fixes make every file valid against the PAGE schema (checked in CI),
without changing any geometry:
- an id that is not a valid XML id (kraken and Transkribus write UUIDs, which
  may start with a digit) gets the prefix "id-", and so does every reference
  to it (regionRef in the reading order), e.g. 5de464a3-... -> id-5de464a3-...;
  ids are not part of the join (lines are matched by page and number), so
  nothing depends on their form;
- a negative coordinate in Coords or Baseline (a point just outside the image)
  becomes 0;
- a Coords or Baseline of one point ("x,y", the schema wants two or more)
  gets that point twice ("x,y x,y");
- an empty Baseline (points="") is removed (Baseline is optional);
- a reading-order entry without regionRef (Transkribus leaves one on a page
  with no regions) is removed, and so is a group or <ReadingOrder> left empty;
- a region with an empty Coords and no TextLine (nothing to number, nothing to
  draw) is removed, with any reading-order entry pointing at it;
- a file in the PAGE 2019-07-15 namespace (kraken's own output) is written in
  the 2013-07-15 one, like every other file here: only the namespace and
  schemaLocation change, since what is left after the cleaning has the same
  form in both;
- a <TableCell> (a Transkribus extension, in no PAGE schema) without any
  TextLine is removed; its <TableRegion> and that region's outline stay. A
  cell with lines is left, for check.py to report: removing it would lose them.

A TextLine with an empty Coords (points="", no outline) is kept as it is: it
is usually a stray line that the TEI generated from the page also has an <lb>
for (marked <!-- line coord error -->), and both are fixed together later, so
it still counts in the line numbering. check.py reports it as a warning.

The page id (the file name) is kept exactly: it is the surface id in the
codex's CDF (scta-codices) and the TEI's <pb n> (folio 6r here, 6-r in the TEI).

Run at the handoff, when the codex's text goes into scta-texts; from then on
this repo, not the raw folder, is the source of truth for the coordinates. A
correction made later in the raw folder (Transkribus, or by hand) reaches this
repo by exporting again, which shows as a diff to commit or open a PR with.

<codex>/export.json records what was last exported (the sha256 of each file
written, the date, and the raw folder's export.yaml if it has one). A file here
that differs from what was last exported was changed in this repo (a fix made
by PR): the export then writes nothing for that codex and lists the files,
unless --force. Pages here but no longer in the raw folder are reported, not
deleted. export.json is rewritten only when a file changes.

--only-surfaces DIR exports only the pages that are surfaces of the codex's CDF
in DIR (a local scta-codices) and lists the others in export.json ("skipped").
The pages a CDF leaves out are mostly front matter and paratext (flyleaves
f0..., trailing pages) that nothing links to yet; a page added to the CDF later
is exported by running the export again.
"""
import argparse
import datetime
import hashlib
import json
import re
import sys
from pathlib import Path

from lxml import etree as ET

REPO = Path(__file__).resolve().parent.parent
DEFAULT_RAW = REPO.parent / "scta-coordinates-raw"
DROP = {"TextEquiv", "Word", "TranskribusMetadata"}
ID_PREFIX = "id-"
NCNAME_START = re.compile(r"[A-Za-z_\u00C0-\uFFFF]")
NEGATIVE = re.compile(r"(?<![0-9])-[0-9]+")
ONE_POINT = re.compile(r"[0-9]+,[0-9]+")
REFS = ("RegionRef", "RegionRefIndexed")
PAGE_2013 = "http://schema.primaresearch.org/PAGE/gts/pagecontent/2013-07-15"
PAGE_2019 = "http://schema.primaresearch.org/PAGE/gts/pagecontent/2019-07-15"
GROUPS = ("OrderedGroup", "UnorderedGroup", "OrderedGroupIndexed", "UnorderedGroupIndexed", "ReadingOrder")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def clean(path):
    """The cleaned bytes of one raw page file."""
    parser = ET.XMLParser(remove_blank_text=True)
    tree = ET.parse(str(path), parser)
    for el in list(tree.iter()):
        if isinstance(el.tag, str) and ET.QName(el).localname in DROP:
            el.getparent().remove(el)
    normalize(tree)
    data = ET.tostring(tree, encoding="UTF-8", pretty_print=True)
    if ET.QName(tree.getroot()).namespace == PAGE_2019:
        data = data.replace(PAGE_2019.encode(), PAGE_2013.encode())
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + data


def _empty_region(el):
    """A region with an empty outline and no TextLine (and no nested region)."""
    kids = [ET.QName(c).localname for c in el if isinstance(c.tag, str)]
    coords = next((c for c in el if isinstance(c.tag, str) and ET.QName(c).localname == "Coords"), None)
    return (coords is not None and not (coords.get("points") or "").strip()
            and "TextLine" not in kids and not any(k.endswith("Region") for k in kids))


def normalize(tree):
    """Make the file valid PAGE without changing geometry: ids valid XML ids (prefix ID_PREFIX,
    references too), negative coordinates 0, one-point lists doubled, empty Baselines, dangling
    reading-order entries (and groups left empty) and TableCells without lines removed."""
    ids = {el.get("id") for el in tree.iter() if isinstance(el.tag, str) and el.get("id")}
    renamed = {i: ID_PREFIX + i for i in ids if not NCNAME_START.match(i)}
    clash = set(renamed.values()) & ids
    if clash:
        raise ValueError(f"{tree.docinfo.URL}: prefixed id already exists: {sorted(clash)[:3]}")
    for el in tree.iter():
        if not isinstance(el.tag, str):
            continue
        for attr in ("id", "regionRef"):
            v = el.get(attr)
            if v in renamed:
                el.set(attr, renamed[v])
        if ET.QName(el).localname in ("Coords", "Baseline") and "-" in (el.get("points") or ""):
            el.set("points", NEGATIVE.sub("0", el.get("points")))
    empty_regions = {el.get("id") for el in list(tree.iter())
                     if isinstance(el.tag, str) and ET.QName(el).localname.endswith("Region")
                     and _empty_region(el) and el.getparent().remove(el) is None}
    for el in list(tree.iter()):
        if not isinstance(el.tag, str):
            continue
        name = ET.QName(el).localname
        if name in REFS and el.get("regionRef") in empty_regions:
            el.getparent().remove(el)                    # pointing at a removed empty region
            continue
        if name == "TableCell" and not any(isinstance(d.tag, str) and ET.QName(d).localname == "TextLine"
                                           for d in el.iter()):
            el.getparent().remove(el)                    # a Transkribus table cell, with no lines in it
            continue
        points = (el.get("points") or "").strip()
        if name in ("Coords", "Baseline") and ONE_POINT.fullmatch(points):
            el.set("points", f"{points} {points}")      # one point: the same point twice
        elif name == "Baseline" and not points:
            el.getparent().remove(el)                    # an empty Baseline (it is optional)
        elif name in REFS and not el.get("regionRef"):
            el.getparent().remove(el)                    # a reading-order entry pointing at nothing
    for group in reversed([el for el in tree.iter() if isinstance(el.tag, str)
                           and ET.QName(el).localname in GROUPS]):
        if not any(isinstance(c.tag, str) and ET.QName(c).localname in GROUPS + REFS for c in group):
            group.getparent().remove(group)              # a group (or reading order) left empty


def raw_export_info(raw_codex):
    """The raw folder's export.yaml (kraken provenance), as plain key: value pairs."""
    f = raw_codex / "export.yaml"
    if not f.exists():
        return None
    info = {}
    for line in f.read_text().splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            if k.strip() != "note":
                info[k.strip()] = v.strip().strip("'\"")
    return info


def cdf_surfaces(codex, codices_dir):
    """The page ids of the codex's surfaces in its CDF (as check.py reads them), or None if there is no CDF."""
    path = codices_dir / f"{codex}.xml"
    if not path.is_file():
        return None
    prefix = codex + "/"
    return {el.text.strip()[len(prefix):] for el in ET.parse(str(path)).iterfind("surfaces/surface/shortid")
            if el.text and el.text.strip().startswith(prefix)}


def export(codex, raw, force=False, dry_run=False, only_surfaces=None):
    """Export one codex. Returns True if it was exported (or would be), False if refused.
    only_surfaces: a scta-codices folder; export only the pages that are surfaces of the codex's CDF."""
    src = raw / codex / "page"
    if not src.is_dir():
        print(f"{codex}: no page folder at {src}", file=sys.stderr)
        return False
    out = REPO / codex
    manifest_path = out / "export.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    recorded = manifest.get("files", {})

    pages = sorted(src.glob("*.xml"))
    skipped = []
    if only_surfaces is not None:
        surfaces = cdf_surfaces(codex, only_surfaces)
        if surfaces is None:
            print(f"{codex}: no CDF in {only_surfaces}", file=sys.stderr)
            return False
        skipped = [f.stem for f in pages if f.stem not in surfaces]
        pages = [f for f in pages if f.stem in surfaces]
        if skipped:
            print(f"{codex}: {len(skipped)} pages not surfaces of the CDF, skipped: {', '.join(skipped[:8])}"
                  + (" ..." if len(skipped) > 8 else ""))
    new = {f.name: clean(f) for f in pages}
    changed_here, to_write = [], []
    for name, data in new.items():
        target = out / name
        if target.exists():
            current = sha(target.read_bytes())
            if current == sha(data):
                continue
            if recorded.get(name) != current:
                changed_here.append(name)
        to_write.append(name)
    only_here = sorted(f.name for f in out.glob("*.xml") if f.name not in new) if out.is_dir() else []

    for name in only_here:
        print(f"{codex}: {name} is here but not in {src} (left as it is)")
    if changed_here and not force:
        print(f"{codex}: REFUSED, changed in this repo since the last export (use --force to replace):")
        for name in changed_here:
            print(f"  {codex}/{name}")
        return False

    lines = sum(d.count(b"<TextLine ") for d in new.values())
    print(f"{codex}: {len(new)} pages, {lines} lines; {len(to_write)} to write"
          + (f" ({len(changed_here)} replacing changes made here)" if changed_here else ""))
    if dry_run or not to_write:
        return True

    out.mkdir(exist_ok=True)
    for name in to_write:
        (out / name).write_bytes(new[name])
    manifest = {
        "codex": codex,
        "exported": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": f"{codex}/page in the raw coordinates folder",
        "raw_export": raw_export_info(raw / codex),
        **({"skipped": {"reason": "not surfaces of the CDF", "pages": skipped}} if skipped else {}),
        "files": {name: sha(data) for name, data in new.items()}
        | {name: recorded[name] for name in only_here if name in recorded},
    }
    manifest_path.write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n")
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("codex", nargs="+")
    ap.add_argument("--raw", type=Path, default=DEFAULT_RAW,
                    help=f"the raw coordinates folder (default {DEFAULT_RAW})")
    ap.add_argument("--force", action="store_true", help="replace files changed in this repo")
    ap.add_argument("--dry-run", action="store_true", help="report, write nothing")
    ap.add_argument("--only-surfaces", type=Path, metavar="CODICES_DIR",
                    help="export only the pages that are surfaces of the codex's CDF in this scta-codices folder")
    a = ap.parse_args()
    ok = [export(c, a.raw.resolve(), a.force, a.dry_run, a.only_surfaces) for c in a.codex]
    sys.exit(0 if all(ok) else 1)


if __name__ == "__main__":
    main()
