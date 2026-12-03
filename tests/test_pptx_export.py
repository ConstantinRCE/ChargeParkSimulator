"""PowerPoint export skeleton (dashboard.export). Skips without the local slide master."""
import re
from pathlib import Path

import pytest

from chargepark import config as C
from chargepark.pptx_export import skeleton

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def cfg():
    return C.load_config(ROOT / "config.yaml")


def test_skeleton_without_template(cfg):
    cfg = {**cfg, "dashboard": {**cfg["dashboard"], "export": {"template": str(ROOT / "missing.pptx")}}}
    assert skeleton(cfg) is None


def test_skeleton_from_template(cfg):
    if not Path(cfg["dashboard"]["export"]["template"]).exists():
        pytest.skip("slide master is local only")
    sk = skeleton(cfg)
    names = {f["n"] for f in sk["files"]}
    assert not any(n.startswith("ppt/slides/") for n in names)                 # template's own slides dropped
    assert "ppt/slideMasters/slideMaster1.xml" in names and "ppt/theme/theme1.xml" in names
    assert "__SLDIDS__" in sk["pres"] and "__SLDRELS__" in sk["rels"] and "__SLDTYPES__" in sk["types"]
    assert not re.search(r"slides/slide\d+\.xml", sk["rels"] + sk["types"])  # no dangling slide parts
    assert 'Extension="png"' in sk["types"] and 'Extension="svg"' in sk["types"]
    assert sk["layout"].startswith("../slideLayouts/slideLayout")
