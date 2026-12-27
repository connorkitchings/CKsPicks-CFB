import ast
import hashlib
import inspect
import io
import json
import re
import runpy
from pathlib import Path

import pandas as pd
import pytest

from cks_picks_cfb.preseason_features import canonical_team
from scripts.research import phase_f_teams_frame as tf

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "scripts/research/phase_f_teams_frame.py"
THIS = Path(__file__)
REAL_ALIASES = dict(tf.ALIASES)

# per week: (game_id, home_id, away_id, pin home, pin away)
GAMES = {
    w: [
        (w * 100 + 1, w * 10 + 1, w * 10 + 2, f"H{w}", f"A{w}"),
        (w * 100 + 2, 3, w * 10 + 4, "UTSA", f"B{w}"),
    ]
    for w in tf.WEEKS
}


def _parquet(frame: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    frame.to_parquet(buf, index=False)
    return buf.getvalue()


class FakeReader:
    def __init__(self, blobs: dict[str, bytes]):
        self.blobs = blobs

    def read_bytes(self, uri: str) -> bytes:
        return self.blobs[uri]


def _inputs(week, games, alias_inputs=True):
    rows = []
    for gid, _h, _a, home, away in games:
        home = REAL_ALIASES.get(home, home) if alias_inputs else home
        away = REAL_ALIASES.get(away, away) if alias_inputs else away
        rows.append(
            dict(game_id=gid, week=week, is_home=True, team=home, opponent=away)
        )
        rows.append(
            dict(game_id=gid, week=week, is_home=False, team=away, opponent=home)
        )
    return pd.DataFrame(rows)


def make(tmp_path, *, mutate_pin=None, mutate_inputs=None, bad_hash_week=None):
    inputs_dir = tmp_path / "inputs"
    rev_dir = tmp_path / "rev"
    inputs_dir.mkdir()
    rev_dir.mkdir()
    blobs, files, pins, total = {}, {}, {}, 0
    for w in tf.WEEKS:
        games = GAMES[w]
        pin = pd.DataFrame(
            [
                dict(
                    game_id=g,
                    week=w,
                    home_id=h,
                    away_id=a,
                    home_team=ht,
                    away_team=at,
                    neutral_site=False,
                    extra_col=1,
                )
                for g, h, a, ht, at in games
            ]
            + [  # a game outside the population, present in the pin only
                dict(
                    game_id=w * 100 + 99,
                    week=w,
                    home_id=1,
                    away_id=2,
                    home_team="X",
                    away_team="Y",
                    neutral_site=True,
                    extra_col=1,
                )
            ]
        )
        inputs = _inputs(w, games)
        if mutate_pin:
            pin = mutate_pin(w, pin)
        if mutate_inputs:
            inputs = mutate_inputs(w, inputs)
        uri = f"lake/silver/dataset=games/version=v{w}/data.parquet"
        raw = _parquet(pin)
        blobs[uri] = raw
        digest = hashlib.sha256(raw).hexdigest()
        if bad_hash_week == w:
            digest = "0" * 64
        (rev_dir / f"revision_manifest_w{w}.json").write_text(
            json.dumps({"inputs": {"schedule": {"uri": uri, "sha256": digest}}})
        )
        inraw = _parquet(inputs)
        (inputs_dir / f"inputs_week{w:02d}.parquet").write_bytes(inraw)
        files[f"inputs_week{w:02d}.parquet"] = hashlib.sha256(inraw).hexdigest()
        pins[str(w)] = {"manifest": f"w{w}", "pins_read": [uri]}
        total += len(games)
    (inputs_dir / "manifest.json").write_text(
        json.dumps({"files": files, "pins": pins, "total_games": total})
    )
    return inputs_dir, rev_dir, FakeReader(blobs)


def build(tmp_path, **kw):
    inputs_dir, rev_dir, reader = make(tmp_path, **kw)
    return tf.build_teams_frame(inputs_dir, reader=reader, revision_dir=rev_dir)


def test_teams_frame_happy_path_projects_identity_only(tmp_path):
    frame = build(tmp_path)
    assert list(frame.columns) == list(tf.TEAM_FRAME_COLUMNS)
    assert len(frame) == 18
    assert frame.game_id.is_monotonic_increasing
    assert frame.home_id.dtype.kind == "i"
    row = frame[frame.game_id == 702].iloc[0]
    assert row.home_team == "UT San Antonio"  # canonical name


def test_teams_frame_unknown_alias_refuses(tmp_path):
    def mutate(w, inputs):
        return inputs.replace("B8", "Bee Eight")

    with pytest.raises(tf.TeamsFrameError, match="alias table"):
        build(tmp_path, mutate_inputs=mutate)


def test_teams_frame_alias_only_through_table(tmp_path, monkeypatch):
    monkeypatch.setattr(tf, "ALIASES", {})
    with pytest.raises(tf.TeamsFrameError, match="alias table"):
        build(tmp_path)


def test_the_alias_table_is_the_map_the_frozen_inputs_used():
    teams = runpy.run_path(str(REPO / "contracts/teams.py"))["TEAM_LOGO_MAP"]
    assert tf.ALIASES == teams
    assert all(tf.ALIASES.get(k, k) == canonical_team(k) for k in teams)


@pytest.mark.parametrize(
    "pin_name, inputs_name",
    [
        ("FIU", "Florida International"),
        ("Hawaii", "Hawai_i"),
        ("Hawai i", "Hawai_i"),
    ],
)
def test_provider_spellings_resolve(pin_name, inputs_name):
    assert tf._resolves(pin_name, inputs_name)


def test_teams_frame_duplicate_game_refuses(tmp_path):
    def mutate(w, pin):
        return pd.concat([pin, pin.iloc[:1]]) if w == 9 else pin

    with pytest.raises(tf.TeamsFrameError, match="repeats a game id"):
        build(tmp_path, mutate_pin=mutate)


def test_teams_frame_game_missing_from_pin_refuses(tmp_path):
    def mutate(w, pin):
        return pin[pin.game_id != 1001] if w == 10 else pin

    with pytest.raises(tf.TeamsFrameError, match="missing from the pin"):
        build(tmp_path, mutate_pin=mutate)


def test_teams_frame_extra_game_in_inputs_refuses(tmp_path):
    def mutate(w, inputs):
        if w != 11:
            return inputs
        extra = _inputs(11, [(1199, 1, 2, "H", "A")])
        return pd.concat([inputs, extra])

    with pytest.raises(tf.TeamsFrameError):
        build(tmp_path, mutate_inputs=mutate)


def test_teams_frame_is_home_disagreement_refuses(tmp_path):
    def mutate(w, inputs):
        if w != 12:
            return inputs
        inputs = inputs.copy()
        inputs["is_home"] = ~inputs.is_home
        return inputs

    with pytest.raises(tf.TeamsFrameError, match="alias table"):
        build(tmp_path, mutate_inputs=mutate)


def test_teams_frame_pin_hash_mismatch_refuses(tmp_path):
    with pytest.raises(tf.TeamsFrameError, match="manifest hash"):
        build(tmp_path, bad_hash_week=13)


def test_teams_frame_sha256_is_deterministic_and_order_free(tmp_path):
    frame = build(tmp_path)
    again = build(tmp_path / "again") if (tmp_path / "again").mkdir() is None else None
    assert tf.frame_sha256(frame) == tf.frame_sha256(again)
    assert tf.frame_sha256(frame) == tf.frame_sha256(
        frame.sample(frac=1, random_state=1)
    )
    changed = frame.copy()
    changed.loc[0, "home_id"] += 1
    assert tf.frame_sha256(changed) != tf.frame_sha256(frame)


def test_teams_frame_has_no_default_reader(tmp_path):
    reader = inspect.signature(tf.build_teams_frame).parameters["reader"]
    assert reader.default is inspect.Parameter.empty
    inputs_dir, rev_dir, _ = make(tmp_path)
    with pytest.raises(TypeError, match="reader"):
        tf.build_teams_frame(inputs_dir, revision_dir=rev_dir)
    text = SOURCE.read_text()
    for token in ("dotenv", "get_storage", "os.environ"):
        assert token not in text


def test_a_name_with_two_ids_refuses(tmp_path):
    def mutate(w, pin):
        return pin.assign(home_id=pin.home_id.replace(3, 4)) if w == 9 else pin

    with pytest.raises(tf.TeamsFrameError, match="one-to-one"):
        build(tmp_path, mutate_pin=mutate)


def test_check_frame_accepts_the_built_frame_and_refuses_a_dropped_game(tmp_path):
    inputs_dir, rev_dir, reader = make(tmp_path)
    frame = tf.build_teams_frame(inputs_dir, reader=reader, revision_dir=rev_dir)
    tf.check_frame(frame, tf.frame_sha256(frame), inputs_dir)
    short = frame.iloc[1:]
    with pytest.raises(tf.TeamsFrameError):
        tf.check_frame(short, tf.frame_sha256(short), inputs_dir)
    with pytest.raises(tf.TeamsFrameError, match="hash"):
        tf.check_frame(short, tf.frame_sha256(frame), inputs_dir)


def test_teams_frame_reads_no_outcome_column():
    assert not set(tf.PIN_COLUMNS + tf.INPUT_COLUMNS) & {
        "home_points",
        "away_points",
        "score",
        "result",
        "final",
        "winner",
    }
    tree = ast.parse(SOURCE.read_text())
    tree.body[0].value.value = ""  # the module docstring names what is not read
    code = ast.unparse(tree)
    assert "read_table(" in code
    assert not re.search(r"points|score|result|final|winner|game_outcomes", code)


def test_teams_frame_files_have_no_machine_paths():
    for path in (SOURCE, THIS):
        assert "/" + "Users/" not in path.read_text()


class Recording(FakeReader):
    def __init__(self, blobs):
        super().__init__(blobs)
        self.calls = []

    def read_bytes(self, uri):
        self.calls.append(uri)
        return super().read_bytes(uri)


def test_two_spellings_across_weeks_are_one_team(tmp_path):
    def mutate(w, pin):
        return pin.replace("UTSA", "UT San Antonio") if w == 8 else pin

    for name in ("one", "two"):
        (tmp_path / name).mkdir()
    one, two = build(tmp_path / "one"), build(tmp_path / "two", mutate_pin=mutate)
    pd.testing.assert_frame_equal(one, two)  # same clusters, same hash
    assert set(two.loc[two.home_id == 3, "home_team"]) == {"UT San Antonio"}
    tf.check_frame(two, tf.frame_sha256(two), tmp_path / "two" / "inputs")


def _one_side(w, inputs):
    return inputs.iloc[1:] if w == 15 else inputs


def _duplicate_side(w, inputs):
    return pd.concat([inputs, inputs.iloc[:1]]) if w == 15 else inputs


def _other_week(w, inputs):
    return inputs.assign(week=14) if w == 15 else inputs


def _repeated_game(w, inputs):
    return _inputs(15, GAMES[7]) if w == 15 else inputs


@pytest.mark.parametrize(
    "mutate, message",
    [
        (_one_side, "one home and one away"),
        (_duplicate_side, "repeat a game side"),
        (_other_week, "carry another week"),
        (_repeated_game, "more than one week"),
    ],
)
def test_an_inputs_structure_refusal_reads_no_pin(tmp_path, mutate, message):
    inputs_dir, rev_dir, reader = make(tmp_path, mutate_inputs=mutate)
    reader = Recording(reader.blobs)
    with pytest.raises(tf.TeamsFrameError, match=message):
        tf.build_teams_frame(inputs_dir, reader=reader, revision_dir=rev_dir)
    assert reader.calls == []


def test_a_wrong_total_or_game_set_reads_no_pin(tmp_path):
    inputs_dir, rev_dir, reader = make(tmp_path)
    reader = Recording(reader.blobs)
    ids = [g[0] for games in GAMES.values() for g in games]
    for wrong in (ids[1:], [*ids, 1], [*ids, ids[0]]):
        with pytest.raises(tf.TeamsFrameError, match="differ from the forecast games"):
            tf.build_teams_frame(
                inputs_dir, reader=reader, revision_dir=rev_dir, game_ids=wrong
            )
    manifest = json.loads((inputs_dir / "manifest.json").read_text())
    manifest["total_games"] += 1
    (inputs_dir / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(tf.TeamsFrameError, match="inputs manifest declares"):
        tf.build_teams_frame(inputs_dir, reader=reader, revision_dir=rev_dir)
    assert reader.calls == []


def test_a_rewritten_inputs_file_is_refused_by_its_hash(tmp_path):
    inputs_dir, rev_dir, reader = make(tmp_path)
    path = inputs_dir / "inputs_week09.parquet"
    path.write_bytes(_parquet(pd.read_parquet(path).assign(extra=1)))  # still valid
    with pytest.raises(tf.TeamsFrameError, match="differs from its manifest hash"):
        tf.build_teams_frame(inputs_dir, reader=reader, revision_dir=rev_dir)


def test_check_frame_refuses_a_game_the_inputs_do_not_hold(tmp_path):
    inputs_dir, rev_dir, reader = make(tmp_path)
    frame = tf.build_teams_frame(inputs_dir, reader=reader, revision_dir=rev_dir)
    extra = frame.iloc[[0]].assign(game_id=1)
    longer = pd.concat([frame, extra], ignore_index=True)
    with pytest.raises(tf.TeamsFrameError, match="games the inputs do not"):
        tf.check_frame(longer, tf.frame_sha256(longer), inputs_dir)


@pytest.mark.parametrize("problem", ["not_read_by_inputs", "wrong_prefix"])
def test_a_schedule_pin_reference_the_inputs_did_not_read_refuses(tmp_path, problem):
    inputs_dir, rev_dir, _ = make(tmp_path)
    manifest = json.loads((inputs_dir / "manifest.json").read_text())
    if problem == "not_read_by_inputs":
        manifest["pins"]["7"]["pins_read"] = []
    else:
        path = rev_dir / "revision_manifest_w7.json"
        other = "lake/silver/dataset=finals/data.parquet"
        path.write_text(
            json.dumps({"inputs": {"schedule": {"uri": other, "sha256": "0"}}})
        )
        manifest["pins"]["7"]["pins_read"] = [other]
    with pytest.raises(tf.TeamsFrameError, match="not a pin the inputs read"):
        tf.schedule_pin_refs(manifest, rev_dir)
