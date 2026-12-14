"""cfbfastR EPA observations and the adjusted-EPA chart code cannot move the V5 rating."""

from __future__ import annotations

import pandas as pd
import pytest

from tests.test_served_ppp_isolation import ROOT, _hashes, _imports, _observations

CFBFASTR = ("cfbfastr_epa_per_play", "cfbfastr_epa_per_possession")
FORBIDDEN = ("charts.adjusted_epa", "cfbfastr_epa_adjusted")
RATING_PATH = (
    "src/cks_picks_cfb/ratings/possession_intended_update.py",
    "src/cks_picks_cfb/season/prepare.py",
    "src/cks_picks_cfb/season/inputs.py",
    "scripts/pipeline/publish_v5_intended_update_ratings.py",
)


def _with_cfbfastr(base: pd.DataFrame, numerator: float) -> pd.DataFrame:
    extra = base[base.measurement_id == "ppp"].copy()
    frames = [base]
    for metric in CFBFASTR:
        frame = extra.copy()
        frame["measurement_id"] = metric
        frame["numerator"] = numerator
        frame["raw_value"] = numerator / frame["denominator"]
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def test_adding_and_perturbing_cfbfastr_observations_changes_nothing():
    base = _observations()
    ppp_only = base[base.measurement_id == "ppp"]
    expected = _hashes(ppp_only)
    assert _hashes(_with_cfbfastr(base, 3.0)) == expected
    assert _hashes(_with_cfbfastr(base, -500.0)) == expected


def test_the_test_has_power_a_ppp_change_does_move_the_state():
    base = _observations()
    changed = base.copy()
    ppp = changed.measurement_id == "ppp"
    changed.loc[ppp, "numerator"] += 15.0
    changed.loc[ppp, "raw_value"] = (
        changed.loc[ppp, "numerator"] / changed.loc[ppp, "denominator"]
    )
    assert _hashes(_with_cfbfastr(base, 3.0)) != _hashes(_with_cfbfastr(changed, 3.0))


@pytest.mark.parametrize("relative", RATING_PATH)
def test_the_rating_path_never_imports_the_adjusted_epa_code(relative):
    path = ROOT / relative
    assert path.exists(), relative
    imports = _imports(path)
    assert not any(token in name for name in imports for token in FORBIDDEN)
