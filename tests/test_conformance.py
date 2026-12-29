"""The conformance gate: every rule in the shared suite, against this engine."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine_conformance import NotApplicable, RULE_IDS, check  # noqa: E402

from tests.conformance_connector import PoyoConnector  # noqa: E402


@pytest.mark.parametrize("rule_id", RULE_IDS)
def test_conformance(rule_id, tmp_path, monkeypatch):
    if rule_id == "E08":
        pytest.skip("PoYo says never resend a submit by itself: a temporary failure on it ends the take")
    if rule_id == "C01":
        pytest.skip("PoYo's image_urls is a list; the rule expects the primary URL as one string")
    try:
        check(rule_id, PoyoConnector(), tmp_path, monkeypatch)
    except NotApplicable as exc:
        pytest.skip(str(exc))
