"""Slide master for the dashboard's PowerPoint export.

The dashboard writes a .pptx in the browser (no server, works offline). This module
turns the slide master named in dashboard.export.template into a skeleton the
template script can complete: every part of the template except its slides, each
already deflate-compressed with its CRC, so the browser only has to add the new
slides and write the zip directory.

Dropped from the template: its example slides, the thumbnail and the edit history
(changesInfos, revisionInfo). presentation.xml, its rels and [Content_Types].xml are
passed as text with markers (__SLDIDS__, __SLDRELS__, __SLDTYPES__) for the slide list.

The template is a local file (data/templates/ is not in git): without it the
dashboard has no PowerPoint button and the SVG and CSV export stay as they are.
"""

from __future__ import annotations

import base64
import re
import zipfile
import zlib
from pathlib import Path

TEXT = ("ppt/presentation.xml", "ppt/_rels/presentation.xml.rels", "[Content_Types].xml")
DROP = re.compile(r"^(ppt/slides/|ppt/changesInfos/|ppt/revisionInfo\.xml$|docProps/thumbnail\.jpeg$)")


def _drop_rels(xml: str) -> str:
    return re.sub(r'<Relationship [^>]*Type="[^"]*?(?:/(?:slide|changesInfo|revisionInfo)|/metadata/thumbnail)"[^>]*/>',
                  "", xml)


def skeleton(cfg: dict) -> dict | None:
    ex = (cfg.get("dashboard") or {}).get("export") or {}
    path = ex.get("template")
    if not path or not Path(path).exists():
        return None
    z = zipfile.ZipFile(path)
    names = z.namelist()
    want = ex.get("layout", "P3_header_full")
    layout = next((n for n in names if re.fullmatch(r"ppt/slideLayouts/slideLayout\d+\.xml", n)
                   and f'<p:cSld name="{want}"' in z.read(n).decode("utf-8")), None)
    if layout is None:
        raise ValueError(f"dashboard.export.layout: no layout named {want!r} in {path}")
    files, text = [], {}
    for n in names:
        if DROP.match(n) or n.endswith("/"):
            continue
        data = z.read(n)
        if n in TEXT:
            text[n] = data.decode("utf-8")
            continue
        if n == "_rels/.rels":
            data = _drop_rels(data.decode("utf-8")).encode("utf-8")
        c = zlib.compressobj(9, zlib.DEFLATED, -15)
        raw = c.compress(data) + c.flush()
        files.append({"n": n, "crc": zlib.crc32(data) & 0xFFFFFFFF, "size": len(data),
                      "b64": base64.b64encode(raw).decode("ascii")})
    pres = re.sub(r"<p:sldIdLst>.*?</p:sldIdLst>", "<p:sldIdLst>__SLDIDS__</p:sldIdLst>",
                  text["ppt/presentation.xml"], flags=re.S)
    if "__SLDIDS__" not in pres:      # template without slides: list goes after the master list
        pres = pres.replace("</p:notesMasterIdLst>", "</p:notesMasterIdLst><p:sldIdLst>__SLDIDS__</p:sldIdLst>", 1)
    rels = _drop_rels(text["ppt/_rels/presentation.xml.rels"]).replace("</Relationships>", "__SLDRELS__</Relationships>")
    ct = re.sub(r'<Override PartName="/ppt/(?:slides/slide\d+|changesInfos/[^"]+|revisionInfo)\.xml"[^>]*/>', "",
                text["[Content_Types].xml"])
    ct = re.sub(r'<Override PartName="/docProps/thumbnail\.jpeg"[^>]*/>', "", ct)
    for ext, mime in (("png", "image/png"), ("svg", "image/svg+xml")):
        if f'Extension="{ext}"' not in ct:
            ct = ct.replace("<Default ", f'<Default Extension="{ext}" ContentType="{mime}"/><Default ', 1)
    ct = ct.replace("</Types>", "__SLDTYPES__</Types>")
    return {"files": files, "pres": pres, "rels": rels, "types": ct,
            "layout": "../slideLayouts/" + layout.rsplit("/", 1)[1],
            "source": ex.get("source", "")}
