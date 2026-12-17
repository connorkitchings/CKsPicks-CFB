import pandas as pd
import pytest

from scripts.research.phase_c_inputs import intervals


def test_calibration_is_earlier_only_and_warms_up_with_r0():
    games = pd.DataFrame(
        dict(
            season=[2018, 2019, 2021, 2022, 2023, 2024, 2025],
            population="fbs_fbs",
            home_points=15,
            away_points=5,
            ridge_margin=7,
            a_home=16,
            a_away=2,
        )
    )
    out = intervals(games, None)
    assert out.margin_halfwidth_a.tolist() == [3, 4, 4, 4]
    assert out.margin_halfwidth_r0.tolist() == [3] * 4
    changed = games.copy()
    changed.loc[changed.season.eq(2025), "away_points"] = 300
    assert intervals(changed, None).margin_halfwidth_a.equals(out.margin_halfwidth_a)
    with pytest.raises(ValueError, match="earlier"):
        intervals(games.loc[games.season.ge(2022)], None)
