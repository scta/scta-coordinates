# scta-coordinates

The line coordinates of the codices and printed editions in the
[Scholastic Commentaries and Texts Archive](https://scta.info): where each text region and text line
sits on each page image. This repo is the **source of truth for the coordinates**. The text of those
lines is not here: it lives in the TEI transcriptions in [scta-texts](https://github.com/scta-texts),
which are the source of truth for the text.

## What is here

One folder per codex, one [PAGE XML](https://github.com/PRImA-Research-Lab/PAGE-XML) file per page:

```
cod-j88c01/
  10.xml          page 10: text regions, text lines (with ids), their outlines (Coords) and baselines
  …
  export.json     what scripts/export.py last wrote (see below)
```

- **No text.** The files are PAGE XML with the OCR text (`<TextEquiv>`), word boxes (`<Word>`) and
  Transkribus metadata removed. Everything else is as segmented: regions, lines, ids, outlines,
  baselines, reading order, the image's file name and size (`<Page imageWidth imageHeight>`, the size the
  coordinates are measured in), and who made the segmentation (`<Metadata>`). A few fixes make every file
  valid PAGE without changing any geometry: an id that is not a valid XML id (kraken and Transkribus write
  UUIDs, which may start with a digit) gets the prefix `id-` (its `regionRef`s too), a negative coordinate
  becomes 0, a one-point outline or baseline (`x,y`) gets its point twice, an empty baseline or a
  reading-order entry that points at no region is removed, a file in the PAGE 2019-07-15 namespace (kraken)
  is written in the 2013-07-15 one, and a Transkribus `<TableCell>` with no lines in it is removed (its
  `<TableRegion>` stays). Ids are not part of the join, so nothing
  depends on their form.
- **Page ids** are the file names, exactly the surface ids of the codex's description file (CDF) in
  [scta-codices](https://github.com/scta/scta-codices) and the TEI's `<pb n>` (a folio is `6r` here,
  `6-r` in the TEI). A page with no file has no coordinates yet (e.g. a blank page), or was segmented but
  is not (yet) a surface of the CDF: mostly front matter and paratext (flyleaves `f0`…, trailing pages),
  left out at export and listed in the codex's `export.json` under `skipped`.
- **Page order, canvases and image URLs** are not here: the CDF is their one source.

## How the coordinates join the text

A line is identified by (surface, line number): the TEI's `<pb n>` gives the surface, its `<lb n>` the
line number on that page, counted through all its columns. Line *n* is the *n*-th `TextLine` of the page
in region order, image regions (`custom` containing `image`) left out. There are no explicit links between the
two (no `@facs`). The SCTA API joins them every night and reports every page where the line counts
disagree, which means a data error to fix, in the TEI or here.

A `TextLine` with an empty outline (`<Coords points=""/>`) is a stray line from segmentation. The TEI
generated from the page file has an `<lb>` for it too (often marked `<!-- line coord error -->`), so it
stays, and counts, until it is removed in both places at the same time; removing it from one alone would
shift every later line of the page. It has no box in the API, and `scripts/check.py` reports it as a
warning, not a problem (the PAGE schema wants an outline, so the file is validated with a placeholder).

## Fixing a coordinate

Open a pull request that changes the page file. CI (`scripts/check.py`) checks every file: well-formed
PAGE, valid against the PAGE 2013-07-15 schema, no text, image size given, unique line ids, and a page
id that is a surface of the codex's CDF.

## Where the files come from

Codices are segmented and transcribed in the SCTA's text-extraction workflow (kraken, Transkribus). When a
codex's text goes into scta-texts, `scripts/export.py` writes its cleaned pages here from the raw working
folder (which keeps the OCR text and is not published). A later correction made in the raw folder is
brought here by exporting again, which shows as a diff to commit or propose by PR. The export refuses to
replace a file that was changed here since its last export (a fix made by PR), unless `--force`.

```bash
python scripts/export.py cod-j88c01 --raw ../scta-coordinates-raw   # export or refresh a codex
python scripts/check.py                                             # what CI runs
```

Both need Python 3.9+ and `lxml`.

## Using the coordinates

The SCTA API serves them joined with the text, line by line and as IIIF annotation lists (planned:
`/api/lines/v1`; design in scta-api's `docs/lines-redesign.md`).
