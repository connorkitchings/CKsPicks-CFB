import json
from pathlib import Path

import numpy as np
import pytest

from cks_picks_cfb.ratings_lab.multiple_comparisons import mcs, spa
from cks_picks_cfb.ratings_lab.scoring import BlockIndex, block_index_matrix

REFERENCE = json.loads(
    (
        Path(__file__).parent / "fixtures" / "multiple_comparisons" / "reference.json"
    ).read_text()
)

BLOCKS = np.repeat(np.arange(20), 5)
INDEX = block_index_matrix(BLOCKS, replicates=500)
BASE = np.random.default_rng(1).uniform(0, 30, BLOCKS.size)
NOISE = np.random.default_rng(2).normal(size=BLOCKS.size)
PVALUES = ("pvalue_consistent", "pvalue_lower", "pvalue_upper")


def _canonical(result):
    return json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False)


# ------------------------------------------------------------ arch reference
def _reference_inputs():
    blocks = np.arange(REFERENCE["observations"])
    settings = REFERENCE["bootstrap"]
    return blocks, block_index_matrix(blocks, settings["reps"], settings["seed"])


@pytest.mark.parametrize("case", sorted(REFERENCE["spa"]))
def test_spa_matches_arch_reference(case):
    blocks, index = _reference_inputs()
    ref = REFERENCE["spa"][case]
    result = spa(ref["benchmark"], ref["candidates"], blocks, index)
    for name, expected in ref["pvalues"].items():
        assert result[f"pvalue_{name}"] == pytest.approx(
            expected, abs=REFERENCE["tolerance"]
        )


def test_mcs_matches_arch_reference():
    blocks, index = _reference_inputs()
    ref = REFERENCE["mcs"]
    result = mcs(ref["losses"], blocks, index, REFERENCE["mcs_settings"]["size"])
    assert result["included"] == ref["included"]
    assert result["pvalues"] == pytest.approx(
        ref["pvalues"], abs=REFERENCE["tolerance"]
    )


# ------------------------------------------------------------ unequal blocks
# Three blocks of 1, 2 and 5 games. Gains over a benchmark loss of 10 per game.
UNEQUAL_BLOCKS = np.array(["w1", "w2", "w2", "w3", "w3", "w3", "w3", "w3"])
GAIN_X = np.array([3, -2, 1, 1, 0, 0, 2, -1], dtype=float)  # block sums 3, -1, 2
GAIN_Y = np.array([-2, 2, -1, -1, 0, -2, 1, -1], dtype=float)  # block sums -2, 1, -3
PICKS = [
    [0, 0, 0],
    [1, 1, 1],
    [2, 2, 2],
    [0, 1, 2],
    [0, 0, 1],
    [0, 0, 2],
    [1, 1, 0],
    [1, 1, 2],
    [2, 2, 0],
    [2, 2, 1],
]
UNEQUAL_INDEX = BlockIndex(blocks=np.array(["w1", "w2", "w3"]), matrix=np.array(PICKS))
COUNTS = [1, 2, 5]


def _hand_replicates(block_sums):
    """Whole-block, game-weighted means: picked sums over picked game counts."""
    return np.array(
        [sum(block_sums[b] for b in row) / sum(COUNTS[b] for b in row) for row in PICKS]
    )


def test_spa_uses_game_weighted_block_means_and_block_count_threshold():
    mean = np.array([4 / 8, -4 / 8])
    reps = np.stack([_hand_replicates([3, -1, 2]), _hand_replicates([-2, 1, -3])])
    se = reps.std(axis=1)
    t = mean / se
    result = spa(
        np.full(8, 10.0),
        {"x": 10 - GAIN_X, "y": 10 - GAIN_Y},
        UNEQUAL_BLOCKS,
        UNEQUAL_INDEX,
    )

    assert result["statistic"] == pytest.approx(t[0])
    assert result["arms"]["x"] == {"mean_gain": 0.5, "t": pytest.approx(t[0])}
    assert result["arms"]["y"] == {"mean_gain": -0.5, "t": pytest.approx(t[1])}
    # y sits between the thresholds for n = 3 blocks and n = 8 games, so only
    # the block count leaves it unrecentred.
    assert -np.sqrt(2 * np.log(np.log(8))) < t[1] < -np.sqrt(2 * np.log(np.log(3)))
    centers = {"consistent": [0.5, 0.0], "lower": [0.5, 0.0], "upper": [0.5, -0.5]}
    for name, center in centers.items():
        maxima = np.maximum(((reps - np.c_[center]) / np.c_[se]).max(axis=0), 0)
        assert result[f"pvalue_{name}"] == np.mean(maxima >= t[0])
    # Literal values: unweighted block means would give 0.5, 0.5 and 0.6.
    assert [result[k] for k in PVALUES] == [0.4, 0.4, 0.6]


def test_mcs_uses_game_weighted_block_means():
    losses = {"a": np.full(8, 10.0), "x": 10 - GAIN_X, "y": 10 - GAIN_Y}
    mean = np.array([10.0, 9.5, 10.5])
    reps = 10 - np.stack(
        [
            _hand_replicates([0, 0, 0]),
            _hand_replicates([3, -1, 2]),
            _hand_replicates([-2, 1, -3]),
        ]
    )

    def step(rows):
        d = mean[rows] - mean[rows].mean()
        d_reps = reps[rows] - reps[rows].mean(axis=0)
        se = d_reps.std(axis=1)
        maxima = ((d_reps - d[:, None]) / se[:, None]).max(axis=0)
        return rows[int(np.argmax(d / se))], float(np.mean(maxima >= (d / se).max()))

    first, p_first = step([0, 1, 2])
    second, p_second = step([i for i in range(3) if i != first])
    names = list(losses)
    expected = {names[first]: p_first, names[second]: max(p_first, p_second)}
    expected[names[3 - first - second]] = 1.0

    result = mcs(losses, UNEQUAL_BLOCKS, UNEQUAL_INDEX, alpha=0.45)

    assert result["pvalues"] == expected
    # Literal values: unweighted block means would give y 0.8 and a 0.8.
    assert expected == {"y": 0.4, "a": 0.5, "x": 1.0}
    assert result["included"] == ["a", "x"]
    assert result["eliminated"] == [{"arm": "y", "pvalue": 0.4}]


# ------------------------------------------------------------ declared behaviour
def test_spa_constant_positive_gain_rejects():
    result = spa(BASE, {"better": BASE - 0.3}, BLOCKS, INDEX)
    assert result["statistic"] == "inf"
    assert result["arms"]["better"]["t"] == "inf"
    assert [result[k] for k in PVALUES] == [0.0, 0.0, 0.0]
    _canonical(result)


def test_spa_constant_negative_gain_cannot_reject():
    result = spa(BASE, {"worse": BASE + 0.3}, BLOCKS, INDEX)
    assert result["statistic"] == 0.0
    assert result["arms"]["worse"]["t"] == "-inf"
    assert [result[k] for k in PVALUES] == [1.0, 1.0, 1.0]
    _canonical(result)


def test_spa_constant_negative_gain_does_not_change_other_arms():
    alone = spa(BASE, {"noisy": BASE + NOISE}, BLOCKS, INDEX)
    joint = spa(BASE, {"noisy": BASE + NOISE, "worse": BASE + 0.3}, BLOCKS, INDEX)
    assert [joint[k] for k in ("statistic", *PVALUES)] == [
        alone[k] for k in ("statistic", *PVALUES)
    ]


def test_spa_identical_losses_give_p_one():
    result = spa(BASE, {"same": BASE.copy()}, BLOCKS, INDEX)
    assert result["statistic"] == 0.0
    assert result["arms"]["same"] == {"mean_gain": 0.0, "t": 0.0}
    assert [result[k] for k in PVALUES] == [1.0, 1.0, 1.0]


def test_mcs_identical_arms_stay_together():
    result = mcs({"a": BASE, "b": BASE.copy()}, BLOCKS, INDEX)
    assert result == {
        "included": ["a", "b"],
        "eliminated": [],
        "pvalues": {"a": 1.0, "b": 1.0},
    }


def test_mcs_dominated_arm_is_eliminated_first():
    losses = {"a": BASE, "bad": BASE + 3 + NOISE, "b": BASE + 0.05 * NOISE[::-1]}
    result = mcs(losses, BLOCKS, INDEX)
    assert result["eliminated"][0] == {"arm": "bad", "pvalue": 0.0}
    assert "bad" not in result["included"]


def test_mcs_constant_difference_eliminates_the_worse_arm():
    result = mcs({"worse": BASE + 0.3, "better": BASE}, BLOCKS, INDEX)
    assert result["included"] == ["better"]
    assert result["eliminated"] == [{"arm": "worse", "pvalue": 0.0}]
    _canonical(result)


# ------------------------------------------------------------ boundary
@pytest.mark.parametrize(
    ("benchmark", "candidates", "blocks"),
    [
        (BASE, {"a": BASE[:-1]}, BLOCKS),
        (BASE[:-1], {"a": BASE}, BLOCKS),
        (BASE, {"a": BASE}, BLOCKS[:-1]),
        (BASE, {"a": np.where(BLOCKS == 0, np.nan, BASE)}, BLOCKS),
        (BASE, {}, BLOCKS),
    ],
)
def test_spa_refuses_bad_input(benchmark, candidates, blocks):
    with pytest.raises(ValueError):
        spa(benchmark, candidates, blocks, INDEX)


@pytest.mark.parametrize(
    "losses",
    [
        {"a": BASE},
        {"a": BASE, "b": BASE[:-1]},
        {"a": BASE, "b": np.where(BLOCKS == 0, np.inf, BASE)},
    ],
)
def test_mcs_refuses_bad_input(losses):
    with pytest.raises(ValueError):
        mcs(losses, BLOCKS, INDEX)
