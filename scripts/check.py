#!/usr/bin/env python
"""
Check the page files of this repo (run by CI on every push and pull request):

  python scripts/check.py                       # every codex folder
  python scripts/check.py cod-j88c01            # some
  python scripts/check.py --codices ../scta-codices --xsd pagecontent.xsd

For each <codex>/<page>.xml:
- it parses, and its root is a PAGE <PcGts> (2013-07-15 or 2019-07-15);
- it has no text: no <TextEquiv>, <Unicode>, <Word> or <Glyph>, and no
  <TranskribusMetadata>;
- <Page> gives imageWidth and imageHeight (the size the coordinates are in);
- every TextLine has an id, unique in the file, and Coords;
- with --xsd, it is valid against that PAGE schema;
- a TextLine whose Coords is empty (points="", no outline) is a warning, not a
  problem: it is usually a stray line that the TEI generated from the page file
  also has an <lb> for (marked <!-- line coord error -->), so it has to stay
  until both are fixed together, or every later line of the page would shift.
  The schema wants points, so the file is validated with a placeholder there.
- the page id (the file name) is a surface of the codex's CDF in scta-codices
  (<surfaces>/<surface>/<shortid> = <codex>/<page>): from --codices DIR, else
  from GitHub (scta/scta-codices, master).

Prints every problem and warning, and exits 1 if there is any problem.
"""
import argparse
import copy
import sys
import urllib.error
import urllib.request
from pathlib import Path

from lxml import etree as ET

REPO = Path(__file__).resolve().parent.parent
PAGE_NS = {"http://schema.primaresearch.org/PAGE/gts/pagecontent/2013-07-15",
           "http://schema.primaresearch.org/PAGE/gts/pagecontent/2019-07-15"}
NO_TEXT = {"TextEquiv", "Unicode", "Word", "Glyph", "TranskribusMetadata"}
CDF_URL = "https://raw.githubusercontent.com/scta/scta-codices/master/{}.xml"


def codex_dirs(names):
    if names:
        return [REPO / n for n in names]
    return sorted(d for d in REPO.iterdir()
                  if d.is_dir() and not d.name.startswith(".") and any(d.glob("*.xml")))


def cdf_surfaces(codex, codices_dir):
    """The page ids of the codex's surfaces, or None if its CDF can't be read."""
    try:
        if codices_dir:
            data = (codices_dir / f"{codex}.xml").read_bytes()
        else:
            with urllib.request.urlopen(CDF_URL.format(codex), timeout=60) as r:
                data = r.read()
    except (OSError, urllib.error.URLError):
        return None
    root = ET.fromstring(data)
    prefix = codex + "/"
    return {s.text.strip()[len(prefix):] for s in root.iterfind("surfaces/surface/shortid")
            if s.text and s.text.strip().startswith(prefix)}


def check_file(path, schema):
    """(problems, warnings) of one page file."""
    problems, warnings = [], []
    try:
        tree = ET.parse(str(path))
    except ET.XMLSyntaxError as e:
        return [f"not well-formed: {e}"], warnings
    root = tree.getroot()
    q = ET.QName(root)
    if q.localname != "PcGts" or q.namespace not in PAGE_NS:
        return [f"root is {root.tag}, not a PAGE PcGts"], warnings
    ns = {"p": q.namespace}
    found = sorted({ET.QName(el).localname for el in root.iter()
                    if isinstance(el.tag, str) and ET.QName(el).localname in NO_TEXT})
    if found:
        problems.append("has text or Transkribus metadata: " + ", ".join(found))
    page = root.find("p:Page", ns)
    if page is None:
        problems.append("no <Page>")
    elif not (page.get("imageWidth") and page.get("imageHeight")):
        problems.append("<Page> without imageWidth/imageHeight")
    seen = set()
    for line in root.iterfind(".//p:TextLine", ns):
        lid = line.get("id")
        if not lid:
            problems.append("a TextLine without id")
        elif lid in seen:
            problems.append(f"TextLine id {lid} twice")
        seen.add(lid)
        coords = line.find("p:Coords", ns)
        if coords is None:
            problems.append(f"TextLine {lid} without Coords")
        elif not (coords.get("points") or "").strip():
            warnings.append(f"TextLine {lid} has no outline (empty Coords): a stray line?")
    if schema is not None:
        checked = tree
        if warnings:  # validate with a placeholder outline where a TextLine's is empty
            checked = copy.deepcopy(tree)
            for c in checked.iterfind(".//p:TextLine/p:Coords", ns):
                if not (c.get("points") or "").strip():
                    c.set("points", "0,0 0,0")
        if not schema.validate(checked):
            for err in list(schema.error_log)[:5]:
                problems.append(f"schema: line {err.line}: {err.message}")
    return problems, warnings


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("codex", nargs="*")
    ap.add_argument("--codices", type=Path, help="a local scta-codices folder (default: GitHub)")
    ap.add_argument("--xsd", type=Path, help="the PAGE schema (pagecontent.xsd) to validate against")
    a = ap.parse_args()
    schema = ET.XMLSchema(ET.parse(str(a.xsd))) if a.xsd else None

    errors = pages = warned = 0
    for d in codex_dirs(a.codex):
        if not d.is_dir():
            print(f"{d.name}: no such folder")
            errors += 1
            continue
        surfaces = cdf_surfaces(d.name, a.codices)
        if surfaces is None:
            print(f"{d.name}: no CDF found for this codex in scta-codices")
            errors += 1
        n = 0
        for f in sorted(d.glob("*.xml")):
            n += 1
            problems, warnings = check_file(f, schema)
            if surfaces is not None and f.stem not in surfaces:
                problems.append(f"page id {f.stem} is not a surface of {d.name}'s CDF")
            for p in problems:
                print(f"{d.name}/{f.name}: {p}")
            for w in warnings:
                print(f"{d.name}/{f.name}: warning: {w}")
            errors += len(problems)
            warned += len(warnings)
        pages += n
        print(f"{d.name}: {n} pages checked")
    print(f"{pages} pages, {errors} problem(s), {warned} warning(s)")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
