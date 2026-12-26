"""The 2025 identity build and the spec-driven ledger increment (synthetic data only)."""

import hashlib
import importlib.util
import io
import json
import os
import sys
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from cks_picks_cfb.season.archive.pg_disposable import (
    PgBinaryNotFoundError,
    find_postgres_binaries,
)
from cks_picks_cfb.season.history import identity
from cks_picks_cfb.season.history import increment as increments
from cks_picks_cfb.season.history.errors import HistoryForbiddenReadError
from cks_picks_cfb.season.history.events import build_schedule_game, sha256_hex
from cks_picks_cfb.season.history.finalize import PROBE_REL_PATH
from cks_picks_cfb.season.history.outcomes import append as ap
from cks_picks_cfb.season.history.outcomes.population import (
    Game,
    Population,
    load_population,
    verify_against_ledger,
)
from cks_picks_cfb.season.history.projection import ordered_hash
from tests.season_history_fixtures import PREFIX, Remote

ROOT = Path(__file__).resolve().parents[1]
OPS = ROOT / "scripts/ops"
NAME = "manifest-0009-schedule-identity"
SHA = "a" * 40
BUCKET = "cks-lake"
TRACK_L = ROOT / "docs/plans/2026-12-23/evidence/track-l-g2"


def _script(name):
    sys.path.append(str(OPS))
    spec = importlib.util.spec_from_file_location(name, OPS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(name, module)
    spec.loader.exec_module(module)
    return sys.modules[name]


def _document(name=NAME):
    return json.loads((increments.INCREMENT_DIR / f"{name}.json").read_bytes())


def _unbuilt(doc):
    """In memory only: the built fields nulled and the review unbuilt, whatever the file holds."""
    return (
        doc
        | {"review": {"status": "unbuilt", "reference": None}}
        | dict.fromkeys(increments.BUILT_FIELDS)
    )


# -- the committed increment --------------------------------------------------


def test_committed_increment_states_the_target():
    spec = increments.load_increment(NAME)
    population = load_population()
    assert (spec.base_seq, spec.base_head) == (
        ap.APPROVED.new_seq,
        ap.APPROVED.new_head,
    )
    assert (spec.base_events, spec.base_hash) == (102_815, ap.APPROVED.content_hash)
    baseline = json.loads((TRACK_L / "objects.json").read_bytes()) | {
        o.key: {"size": o.size, "sha256": o.sha256} for o in ap.APPROVED.objects
    }
    assert spec.base_objects == baseline
    assert spec.base_bytes == ap.APPROVED.total_bytes
    assert (spec.head_seq, spec.events) == (9, 102_955)
    assert spec.events_by_type["schedule_game"] == 1_717
    assert spec.allowed_event_types == ("schedule_game",)
    assert spec.added_by_type == {"schedule_game": 140}
    assert spec.added_schedule_keys == set(identity.missing_games(population))


def test_unbuilt_increment_fails_closed_everywhere():
    spec = increments.parse_increment(_unbuilt(_document()))
    assert not spec.built and spec.review_status == "unbuilt"
    with pytest.raises(increments.IncrementError, match="not built and reviewed"):
        increments.require_ready(spec)
    with pytest.raises(increments.IncrementError, match="not built and reviewed"):
        ap.binding_from_increment(spec)
    loader = _script("history_outcomes_load")
    preview = _script("history_preview_outcomes")
    with pytest.raises(increments.IncrementError, match="not built and reviewed"):
        loader.from_increment(preview.pinned(), spec)


def _filled(doc, status="unbuilt"):
    size = sum(o["size"] for o in doc["base"]["objects"].values())
    return doc | {
        "review": {
            "status": status,
            "reference": "r" if status == "reviewed" else None,
        },
        "head_sha256": "1" * 64,
        "content_hash": "2" * 64,
        "events_sha256": "3" * 64,
        "total_bytes": size + 5,
        "objects": [
            {"key": "ledger/manifests/00000009.json", "size": 5, "sha256": "4" * 64}
        ],
    }


def test_filled_but_unreviewed_increment_is_not_ready():
    spec = increments.parse_increment(_filled(_unbuilt(_document())))
    with pytest.raises(increments.IncrementError, match="not built and reviewed"):
        increments.require_ready(spec)
    reviewed = increments.parse_increment(_filled(_unbuilt(_document()), "reviewed"))
    assert increments.require_ready(reviewed) is reviewed


@pytest.mark.parametrize(
    "change",
    [
        {"events": 1},
        {"head_seq": 10},
        {"allowed_event_types": ["result_recorded"]},
        {"added_by_type": {"schedule_game": 139}},
        {"head_sha256": "1" * 64},
        {"review": {"status": "reviewed", "reference": "r"}},
        {"extra": 1},
        {"base": {}},
    ],
)
def test_inconsistent_increment_is_refused(change):
    with pytest.raises(increments.IncrementError):
        increments.parse_increment(_unbuilt(_document()) | change)


def test_increment_is_loaded_by_name_only():
    with pytest.raises(increments.IncrementError, match="bad name"):
        increments.load_increment("../increments/" + NAME)


# -- the identity build -------------------------------------------------------


def _parquet(games, **override):
    rows = []
    for g in games:
        row = {
            "season": g.season,
            "game_id": g.game_id,
            "week": g.week,
            "kickoff_utc": "2025-09-01T00:00:00+00:00",
            "home_team": f"H{g.game_id}",
            "away_team": f"A{g.game_id}",
            "population": g.population,
            "season_type": g.season_type,
        }
        rows.append(row | override.get(str(g.game_id), {}))
    sink = io.BytesIO()
    pq.write_table(pa.Table.from_pylist(rows), sink)
    return sink.getvalue()


class Lake:
    def __init__(self, data):
        self.data, self.read = data, []

    def read_bytes(self, uri):
        self.read.append(uri)
        return self.data

    def accessed_object_uris(self):
        return sorted(set(self.read))


def _refs(data, monkeypatch):
    sha = hashlib.sha256(data).hexdigest()
    monkeypatch.setattr(
        identity, "PINNED_REF", identity.PINNED_REF | {"content_sha": sha}
    )
    ref = identity.PINNED_REF | {
        "dataset": "fbs_involved_games",
        "state": "validated",
        "as_of": "2026-10-01T00:00:00+00:00",
    }
    other = ref | {"version_id": "f" * 24, "uri": "lake/silver/other/data.parquet"}
    return [other, ref]


def _build(monkeypatch, games, refs_change=None, **override):
    data = _parquet(games, **override)
    refs = _refs(data, monkeypatch)
    if refs_change:
        refs = refs_change(refs)
    lake = Lake(data)
    events, receipts = identity.build_identity_events(
        lake, refs, bucket=BUCKET, population=load_population()
    )
    return events, receipts, lake


def _games_2025():
    return [g for g in load_population().games if g.season == 2025]


def test_builds_exactly_the_140_from_the_one_pinned_object(monkeypatch):
    events, receipts, lake = _build(monkeypatch, _games_2025())
    again, *_ = _build(monkeypatch, list(reversed(_games_2025())))
    assert [e.to_canonical_bytes() for e in events] == [
        e.to_canonical_bytes() for e in again
    ]
    assert len(lake.read) == 1 and lake.read[0].endswith(identity.PINNED_REF["uri"])
    assert (len(events), receipts["games_in_source"]) == (140, 934)
    assert receipts["games_by_season_population_season_type"] == {
        "2025/fbs_fbs/postseason": 46,
        "2025/fbs_fcs/regular": 94,
    }
    assert {e.payload["fields"]["population_status"] for e in events} == {"registered"}


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        ("absent", "1 pinned games are absent"),
        ("untyped", "no season type"),
        ("season_type", "differ in season type or population"),
        ("population", "differ in season type or population"),
        ("foreign", "foreign season"),
    ],
)
def test_build_refuses_a_disagreeing_source(monkeypatch, fault, message):
    games = _games_2025()
    target = next(iter(identity.missing_games(load_population()).values()))
    override = {}
    if fault == "absent":
        games = [g for g in games if g.game_id != target.game_id]
    elif fault == "foreign":
        games = [*games, Game(2026, 1, 1, "regular", "fbs_fbs", True)]
    else:
        change = {
            "untyped": {"season_type": None},
            "season_type": {"season_type": "other"},
            "population": {
                "population": "fbs_fbs" if target.population == "fbs_fcs" else "fbs_fcs"
            },
        }[fault]
        override = {str(target.game_id): change}
    with pytest.raises(identity.IdentityError, match=message):
        _build(monkeypatch, games, **override)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda refs: refs[:1], "0 references"),
        (lambda refs: [*refs, refs[1]], "2 references"),
        (lambda refs: [refs[1] | {"content_sha": "0" * 64}], "contradicts the pin"),
        (lambda refs: [refs[1] | {"state": "staged"}], "contradicts the pin"),
    ],
)
def test_build_refuses_before_any_read(monkeypatch, change, message):
    data = _parquet(_games_2025())
    refs = change(_refs(data, monkeypatch))
    lake = Lake(data)
    with pytest.raises(identity.IdentityError, match=message):
        identity.build_identity_events(
            lake, refs, bucket=BUCKET, population=load_population()
        )
    assert lake.read == []


# -- the whole increment, synthetic ledger and fake R2 -----------------------

FORECAST = [Game(2025, n, 1, "regular", "fbs_fbs", True) for n in (1, 2)]
MISSING = [
    Game(2025, 3, 1, "postseason", "fbs_fbs", False),
    Game(2025, 4, 1, "regular", "fbs_fcs", False),
]
SYNTHETIC = Population(tuple(FORECAST + MISSING), frozenset(), frozenset())


def _objects(remote):
    return {
        k: remote.bucket.objects[PREFIX + k]
        for k in remote.ledger_keys()
        if k != PROBE_REL_PATH
    }


def test_identity_increment_end_to_end(tmp_path, monkeypatch, capsys):
    script = _script("history_identity")
    append_script = _script("history_outcomes_append")
    preview = _script("history_preview_outcomes")

    remote = Remote()
    remote.writer().commit(
        [
            build_schedule_game(
                season="2025",
                game_id=str(g.game_id),
                fields={"population": g.population, "season_type": g.season_type},
            )
            for g in FORECAST
        ]
    )
    original = _objects(remote)
    entries = list(remote.reader().read())
    rows = [(e["event_id"], *e["ledger_position"]) for x in entries for e in x.events]
    name = "test-identity"
    doc = {
        "schema_version": 1,
        "name": name,
        "review": {"status": "unbuilt", "reference": None},
        "base": {
            "seq": 1,
            "head": entries[-1].manifest_sha256,
            "events": 2,
            "content_hash": ordered_hash(rows),
            "objects": {
                k: {"size": len(v), "sha256": sha256_hex(v)}
                for k, v in original.items()
            },
        },
        "allowed_event_types": ["schedule_game"],
        "added_by_type": {"schedule_game": 2},
        "added_schedule_keys": [[2025, 3], [2025, 4]],
        "head_seq": 2,
        "events": 4,
        "events_by_type": {"schedule_game": 4},
        "distinctions": {name: {} for name in increments.DISTINCTIONS},
        "growth_bytes": 1,
        **dict.fromkeys(increments.BUILT_FIELDS),
    }
    specs = tmp_path / "specs"
    specs.mkdir()
    (specs / f"{name}.json").write_text(json.dumps(doc))
    monkeypatch.setattr(increments, "INCREMENT_DIR", specs)

    data = _parquet(FORECAST + MISSING)
    refs = tmp_path / "dataset-refs.json"
    refs.write_text(json.dumps({"refs": _refs(data, monkeypatch)}))
    monkeypatch.setattr(
        identity,
        "MISSING_BY_GROUP",
        Counter({("fbs_fbs", "postseason"): 1, ("fbs_fcs", "regular"): 1}),
    )
    monkeypatch.setattr(script, "load_population", lambda: SYNTHETIC)
    monkeypatch.setattr(script, "require_reviewed_commit", lambda _sha: None)
    monkeypatch.setattr(script, "open_reader", remote.reader_store)
    monkeypatch.setattr(script, "open_lake", lambda: (Lake(data), BUCKET))

    # The stages refuse foreign credentials, whatever the caller's shell holds.
    for variable in list(os.environ):
        if variable in script.DATABASE_URL_VARS or variable.startswith("CFB_R2_"):
            monkeypatch.delenv(variable)

    def run(module, stage, out, *args):
        monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", module.STAGE_SCOPE[stage])
        code = module.main(["--stage", stage, "--out-dir", str(out), *args])
        captured = capsys.readouterr()
        return code, json.loads(captured.out) if code == 0 else captured.err

    reviewed = ("--reviewed-commit", SHA)
    spec_args = ("--increment", name)
    ledger_out = tmp_path / "ledger-out"
    code, got = run(script, "ledger", ledger_out, *spec_args, *reviewed)
    assert code == 0, got
    for out in ("one", "two"):
        code, got = run(
            script, "build", tmp_path / out, *reviewed, "--dataset-refs", str(refs)
        )
        assert code == 0, got
    plan_out = tmp_path / "plan"
    code, planned = run(
        script,
        "plan",
        plan_out,
        *spec_args,
        "--first",
        str(tmp_path / "one"),
        "--second",
        str(tmp_path / "two"),
        "--ledger-dir",
        str(ledger_out / "ledger"),
    )
    assert code == 0, planned
    assert (planned["head_seq"], planned["events"], planned["new_objects"]) == (2, 4, 3)

    # The candidate is filled but not reviewed, so nothing can append it.
    candidate = json.loads((plan_out / "increment-candidate.json").read_bytes())
    (specs / f"{name}.json").write_text(json.dumps(candidate))
    original_dir = str(ledger_out / "ledger")
    check_args = (*spec_args, "--plan-dir", str(plan_out), "--original", original_dir)
    out = tmp_path / "append"
    code, err = run(append_script, "check", out, *check_args)
    assert code == 2 and "not built and reviewed" in err
    candidate["review"] = {"status": "reviewed", "reference": "test review"}
    (specs / f"{name}.json").write_text(json.dumps(candidate))

    puts = []

    def reader():
        store = remote.reader_store()
        store._client.list_multipart_uploads = lambda **_: {"Uploads": []}
        return store

    def writer():
        return remote.writer_store(
            lambda op, kw: puts.append(op) if op == "PutObject" else None
        )

    monkeypatch.setattr(append_script, "require_reviewed_commit", lambda _sha: None)
    monkeypatch.setattr(append_script, "open_reader", reader)
    monkeypatch.setattr(append_script, "open_writer", writer)
    remote.bucket.locked_prefixes = (PREFIX,)

    code, got = run(append_script, "check", out, *check_args)
    assert code == 0, got
    assert run(append_script, "snapshot", out, *reviewed, "--label", "before")[0] == 0
    append = (
        *spec_args,
        *reviewed,
        "--bundle",
        str(out / "bundle"),
        "--original",
        original_dir,
    )
    code, got = run(append_script, "append", out, *append)
    assert (code, got["created"]) == (0, 3), got
    assert run(append_script, "snapshot", out, *reviewed, "--label", "after")[0] == 0
    code, got = run(append_script, "append", out, *append)
    assert (code, got["created"], got["put_requests"]) == (0, 0, 0)
    assert run(append_script, "snapshot", out, *reviewed, "--label", "rerun")[0] == 0
    code, got = run(append_script, "compare-snapshots", out, *spec_args)
    assert code == 0, got
    code, got = run(
        append_script,
        "readback",
        out,
        *spec_args,
        *reviewed,
        "--original",
        original_dir,
    )
    assert (code, got["head_seq"]) == (0, 2), got

    try:
        find_postgres_binaries()
    except PgBinaryNotFoundError:
        pytest.skip("PostgreSQL server binaries not found")
    code, got = run(
        append_script, "rebuild", out, *spec_args, "--ledger-dir", str(out / "ledger")
    )
    assert (code, got["events"]) == (0, 4), got

    # The projection tool takes the same chain from the increment.
    load_out = tmp_path / "load"
    load_out.mkdir(mode=0o700)
    (out / "ledger").rename(load_out / "ledger")
    loader = sys.modules["history_outcomes_load"]
    monkeypatch.setenv("CKS_CREDENTIAL_SCOPE", loader.STAGE_SCOPE["check"])
    assert (
        preview.main(["--stage", "check", "--out-dir", str(load_out), *spec_args]) == 0
    )
    checked = json.loads((load_out / "check.json").read_bytes())
    assert (checked["events"], checked["head"]) == (4, [2, candidate["head_sha256"]])
    assert checked["manifests_added"] == [2]


def test_ledger_population_check_follows_the_increment_head():
    spec = increments.parse_increment(_filled(_document()))
    population = load_population()
    pinned = [g for g in population.games if g.season == 2025]
    base_head, new_head = (spec.base_seq, spec.base_head), (9, "1" * 64)

    def events(games):
        rows = [
            (
                g.season,
                g.game_id,
                {"population": g.population, "season_type": g.season_type},
            )
            for g in games
        ]
        rows += [
            (
                2026,
                g.game_id,
                {
                    "population": "fbs_fbs",
                    "season_type": "regular",
                    "week": str(g.week),
                },
            )
            for g in population.games
            if g.season == 2026
        ]
        rows += [
            (
                s,
                i,
                {
                    "population": "fbs_fbs",
                    "season_type": "regular",
                    "week": str(population.held_weeks[(s, i)]),
                },
            )
            for s, i in population.held
        ]
        rows += [
            (s, i, {"population": "cfp_2026", "season_type": "postseason"})
            for s, i in population.cfp_excluded
        ]
        return [
            {
                "event_type": "schedule_game",
                "payload": {"season": str(s), "game_id": str(i), "fields": f},
            }
            for s, i, f in rows
        ]

    before = events([g for g in pinned if g.inventory_forecast])
    after = events(pinned)
    for ledger, head, games in ((before, base_head, 794), (after, new_head, 934)):
        checks = verify_against_ledger(population, ledger, increment=spec, head=head)
        assert checks["schedule_2025"]["games"] == games
    for ledger, head in (
        (after, base_head),
        (before, new_head),
        (after, (10, "9" * 64)),
    ):
        with pytest.raises(HistoryForbiddenReadError):
            verify_against_ledger(population, ledger, increment=spec, head=head)
    assert (
        verify_against_ledger(population, before)["schedule_2025_forecast"]["games"]
        == 794
    )


def test_outcome_corrections_count_only_when_the_increment_allows_them():
    class Conn:
        def execute(self, _sql):
            return [("correction", {"target_event_type": "result_recorded"})]

        def rollback(self):
            pass

    script = _script("history_outcomes_append")
    with pytest.raises(script.RefusedError, match="unapproved outcome correction"):
        script._distinctions(Conn())
    assert not any(script._distinctions(Conn(), corrections_allowed=True).values())
