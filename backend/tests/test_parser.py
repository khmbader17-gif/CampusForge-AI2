"""The server's offline parser must give exactly the web client's result for every text, in both languages."""
import json
from pathlib import Path

import pytest

from app.core import SEED
from app.fgar.engine import parse_project_text, project_from_extraction

FIX = json.loads((Path(__file__).parent / "fixtures" / "js_parse_reference.json").read_text("utf-8"))


def test_fixture_uses_the_seed_lexicon():
    assert FIX["lexicon"] == SEED["LEXICON"]


@pytest.mark.parametrize("case", FIX["cases"], ids=lambda c: (c["text"][:40] or "empty").replace(" ", "_"))
def test_same_extraction_as_web_parser(case):
    assert parse_project_text(case["text"], SEED["LEXICON"]) == case["out"]


def test_every_capability_has_a_catalog_provider():
    caps = {c for case in FIX["cases"] for f in case["out"]["functions"] for c in f["capabilities"]}
    provided = {k for r in SEED["CATALOG"] for k in r["provides"]}
    assert caps and caps <= provided


def test_original_iot_texts_keep_their_functions():
    out = parse_project_text("Smart parking with ultrasonic sensors per bay, camera and machine learning vehicle detection, LED display, alerts, 90 days", SEED["LEXICON"])
    assert [f["capabilities"] for f in out["functions"]] == [["vehicle_presence"], ["image_capture"], ["mcu"], ["wireless_uplink"], ["alert_notifications"], ["local_display"], ["edge_compute", "ml_inference_vehicle"]]
    assert out["constraints"]["deadlineDays"] == 90


def test_software_project_needs_no_microcontroller():
    out = parse_project_text("A study-room booking website with student login and email confirmation.", SEED["LEXICON"])
    caps = [c for f in out["functions"] for c in f["capabilities"]]
    assert "mcu" not in caps and "wireless_uplink" not in caps
    assert {"web_frontend", "user_auth", "records_db", "backend_api"} <= set(caps)
    assert out["domain"] == "software" and "no_sensing" not in out["warnings"]


def test_structure_from_extraction_is_consistent():
    for case in FIX["cases"]:
        if not case["out"]["functions"]:
            continue
        st = project_from_extraction(case["out"])
        ids = {c["id"] for c in st["components"]}
        assert all(set(f["requires"]) <= ids for f in st["functions"])
