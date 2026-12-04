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
"""
import argparse
import datetime
import hashlib
import json
import sys
from pathlib import Path

from lxml import etree as ET

REPO = Path(__file__).resolve().parent.parent
DEFAULT_RAW = REPO.parent / "scta-coordinates-raw"
DROP = {"TextEquiv", "Word", "TranskribusMetadata"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def clean(path):
    """The cleaned bytes of one raw page file."""
    parser = ET.XMLParser(remove_blank_text=True)
    tree = ET.parse(str(path), parser)
    for el in list(tree.iter()):
        if isinstance(el.tag, str) and ET.QName(el).localname in DROP:
            el.getparent().remove(el)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(tree, encoding="UTF-8", pretty_print=True)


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


def export(codex, raw, force=False, dry_run=False):
    """Export one codex. Returns True if it was exported (or would be), False if refused."""
    src = raw / codex / "page"
    if not src.is_dir():
        print(f"{codex}: no page folder at {src}", file=sys.stderr)
        return False
    out = REPO / codex
    manifest_path = out / "export.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    recorded = manifest.get("files", {})

    new = {f.name: clean(f) for f in sorted(src.glob("*.xml"))}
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
    a = ap.parse_args()
    ok = [export(c, a.raw.resolve(), a.force, a.dry_run) for c in a.codex]
    sys.exit(0 if all(ok) else 1)


if __name__ == "__main__":
    main()
