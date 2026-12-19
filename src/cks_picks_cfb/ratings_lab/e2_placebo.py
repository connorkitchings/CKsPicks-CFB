"""E2 placebo derangements (contract section 8): pure, deterministic, outcome-free.

Reading of the spec used here (documented because section 8 leaves it implicit):

* A *recipient* is a structure row (team, opponent, kickoff).  The pool of a
  stratum is its own rows' donor *observations*: for the defense role the
  observation of row j is (team ``opponent_j``, source week of row j); for the
  offense role it is (team ``team_j``, source week of row j).
* A derangement is a permutation ``p`` of the stratum's rows: recipient i
  receives the observation of row ``p(i)``.  Every observation is used exactly
  once (no reuse, bijection inside the stratum).  The constraint is by team
  identity: the donor team must differ from the recipient's own team and from
  its true opponent (defense role), or from its own team (offense role, as in
  the ``add_plc`` clause "offense profiles ... never self").
* The assigned value is the donor team's profile looked up at the RECIPIENT's
  cutoff key (season, week, kickoff), so the donor team need not play that week.
* Seeds: SHA-256 of (20260928, m, season, week, band) with the first 8 digest
  bytes as the Generator seed.  A merged stratum uses its first week and its
  lowest band.  The offense role of ``side="both"`` appends the tag "offense"
  to the hashed tuple (separate, independent machinery); the defense role is
  the literal spec tuple, so ``int_plc`` and the defense half of ``add_plc``
  share their defense derangement for equal m.
* Merge algorithm: per week, band groups merge (invalid or < 4 rows into the
  next higher band group, the top group into the next lower) until all valid
  or one group remains.  A still-invalid week becomes ONE stratum with week
  w+1 (w-1 if none), extended once more from the span edge (above first,
  else below); never across seasons, span <= 3 weeks.  Merged weeks are pulled
  whole (all bands).  Rows of strata still invalid get no donor.
* ``week_merged`` is true for every row whose final stratum spans > 1 week.

Nothing here reads an outcome; extra structure columns are ignored.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.stats import ks_2samp

SEED_BASE = 20260928
RETRY_CAP = 100
MIN_STRATUM_ROWS = 4
MAX_WEEK_SPAN = 3
MAX_WEEK_EXTENSIONS = MAX_WEEK_SPAN - 1
WEEK_MERGED_ROW_CAP = 0.05
N_VARIANTS = 20
BANDS = ("0-1", "2-3", "4-5", "6-7", "8+")
SEASONS_TRAIN = (2018, 2019, 2021)
SEASONS_HEADLINE = (2022, 2023, 2024, 2025)
SIDES = ("defense", "both")
STATE_ORDER = ("data_informed", "thin", "prior_only", "unavailable")
COMPONENTS = (
    "pass_sr_off",
    "rush_sr_off",
    "x20_off",
    "proe_off",
    "pass_sr_def",
    "rush_sr_def",
    "x20_def",
)
OFFENSE_INPUTS = ("PROE_O", "C_O", "X20_O")
DEFENSE_INPUTS = ("V_D", "X20_D")
INPUTS = ("PROE_O", "C_O", "X20_O", "V_D", "X20_D")
STRUCTURE_COLUMNS = (
    "season",
    "week",
    "game_id",
    "team",
    "opponent",
    "kickoff_utc",
    "band_opp",
)
_KEY = ["season", "week", "cutoff_utc", "team"]


class DerangementInvalidError(RuntimeError):
    """A derangement failed the section 8 failure rule."""


@dataclass(frozen=True)
class DonorMap:
    """Donor assignment for one derangement variant (rows in structure order)."""

    m: int
    side: str
    table: pd.DataFrame
    valid: bool
    week_merged_share: Mapping[str, float]
    failures: tuple[str, ...] = field(default_factory=tuple)

    @property
    def roles(self) -> tuple[str, ...]:
        return ("defense",) if self.side == "defense" else ("offense", "defense")


# ---------------------------------------------------------------- seeds / core
def stratum_seed(
    m: int, season: int, week: int, band: str, role: str = "defense"
) -> int:
    parts = [SEED_BASE, m, season, week, band] + ([] if role == "defense" else [role])
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(digest[:8], "big")


def _repair(perm: np.ndarray, ok: np.ndarray) -> np.ndarray | None:
    """Deterministic pairwise swaps of violating recipients; None if stuck."""
    perm = perm.copy()
    n = len(perm)
    while True:
        bad = [i for i in range(n) if not ok[i, perm[i]]]
        if not bad:
            return perm
        progressed = False
        for i in bad:
            if ok[i, perm[i]]:
                continue
            for j in range(n):
                if j != i and ok[i, perm[j]] and ok[j, perm[i]]:
                    perm[i], perm[j] = perm[j], perm[i]
                    progressed = True
                    break
        if not progressed:
            return None


def _derange_stratum(
    pool: np.ndarray, forbidden: list[np.ndarray], seed: int, retry_cap: int
) -> np.ndarray | None:
    """Permutation p (recipient i gets pool[p[i]]) avoiding forbidden teams."""
    n = len(pool)
    if n < MIN_STRATUM_ROWS:
        return None
    ok = np.ones((n, n), dtype=bool)
    for banned in forbidden:
        ok &= pool[None, :] != banned[:, None]
    if not ok.any(axis=1).all() or not ok.any(axis=0).all():
        return None
    rng = np.random.default_rng(seed)
    rows = np.arange(n)
    perm = rng.permutation(n)
    for _ in range(retry_cap):
        if ok[rows, perm].all():
            return perm
        perm = rng.permutation(n)
    if retry_cap and ok[rows, perm].all():
        return perm
    return _repair(perm, ok)


@dataclass(frozen=True)
class _Stratum:
    rows: np.ndarray  # canonical positions
    weeks: tuple[int, ...]
    perms: dict[str, np.ndarray] | None  # role -> permutation, None if invalid


class _SeasonPlanner:
    """Builds the final strata of one season for one (m, side)."""

    def __init__(self, frame: pd.DataFrame, m: int, side: str, retry_cap: int):
        self.frame = frame
        self.m, self.side, self.retry_cap = m, side, retry_cap
        self.season = int(frame["season"].iloc[0])
        self.week = frame["week"].to_numpy()
        self.band = frame["band_idx"].to_numpy()
        self.team = frame["team"].to_numpy(dtype=object)
        self.opp = frame["opponent"].to_numpy(dtype=object)

    def _evaluate(self, rows: np.ndarray) -> dict[str, np.ndarray] | None:
        first_week = int(self.week[rows].min())
        band = BANDS[int(self.band[rows].min())]
        team, opp = self.team[rows], self.opp[rows]
        perms: dict[str, np.ndarray] = {}
        specs = {"defense": (opp, [team, opp])}
        if self.side == "both":
            specs["offense"] = (team, [team])
        for role, (pool, banned) in specs.items():
            seed = stratum_seed(self.m, self.season, first_week, band, role)
            perm = _derange_stratum(pool, banned, seed, self.retry_cap)
            if perm is None:
                return None
            perms[role] = perm
        return perms

    def _stratum(self, rows: np.ndarray) -> _Stratum:
        weeks = tuple(sorted({int(w) for w in self.week[rows]}))
        return _Stratum(rows, weeks, self._evaluate(rows))

    def _week_strata(self, wk: int) -> list[_Stratum]:
        rows = np.flatnonzero(self.week == wk)
        groups = [[b] for b in sorted({int(b) for b in self.band[rows]})]
        while True:
            strata = [self._stratum(rows[np.isin(self.band[rows], g)]) for g in groups]
            bad = next((i for i, s in enumerate(strata) if s.perms is None), None)
            if bad is None or len(groups) == 1:
                return strata
            lo = bad if bad + 1 < len(groups) else bad - 1
            groups[lo : lo + 2] = [groups[lo] + groups[lo + 1]]

    @staticmethod
    def _extend(span: set[int], free: set[int]) -> int | None:
        """Next week above the span, else below; None if neither is available."""
        for candidate in (max(span) + 1, min(span) - 1):
            if candidate in free:
                return candidate
        return None

    def plan(self) -> list[_Stratum]:
        weeks = sorted({int(w) for w in self.week})
        week_set = set(weeks)
        by_week = {wk: self._week_strata(wk) for wk in weeks}
        final: dict[tuple[int, ...], list[_Stratum]] = {}  # keyed by weeks span
        owner: dict[int, tuple[int, ...]] = {}
        for wk in weeks:
            if wk in owner:
                continue
            strata = by_week[wk]
            if all(s.perms is not None for s in strata):
                final[(wk,)] = strata
                owner[wk] = (wk,)
                continue
            span = {wk}
            result: _Stratum | None = None
            for _ in range(MAX_WEEK_EXTENSIONS):
                free = {
                    w for w in week_set if len(owner.get(w, (w,))) == 1
                }  # never absorb another week-merged stratum
                nxt = self._extend(span, free)
                if nxt is None:
                    break
                span.add(nxt)
                final.pop((nxt,), None)
                rows = np.flatnonzero(np.isin(self.week, sorted(span)))
                result = self._stratum(rows)
                if result.perms is not None:
                    break
            if result is None:  # single-week season: nothing to merge with
                result = _Stratum(np.flatnonzero(self.week == wk), (wk,), None)
            key = tuple(sorted(span))
            final[key] = [result]
            for w in key:
                owner[w] = key
        return [s for key in sorted(final) for s in final[key]]


# ------------------------------------------------------------------- derange
def _canonical(structure: pd.DataFrame) -> pd.DataFrame:
    missing = [c for c in STRUCTURE_COLUMNS if c not in structure.columns]
    if missing:
        raise ValueError(f"structure lacks columns {missing}")
    frame = structure.loc[:, list(STRUCTURE_COLUMNS)].copy()
    bad = set(frame["band_opp"]) - set(BANDS)
    if bad:
        raise ValueError(f"unknown band_opp labels {sorted(bad)}")
    frame["band_idx"] = frame["band_opp"].map({b: i for i, b in enumerate(BANDS)})
    frame["_orig"] = np.arange(len(frame))
    return frame.sort_values(
        ["season", "week", "game_id", "team"], kind="stable"
    ).reset_index(drop=True)


def _cap_group(season: int) -> str | None:
    if season in SEASONS_TRAIN:
        return "training"
    if season in SEASONS_HEADLINE:
        return "headline"
    return None


def derange(
    structure: pd.DataFrame, m: int, *, side: str, retry_cap: int = RETRY_CAP
) -> DonorMap:
    """Derangement variant ``m`` for ``side`` in {"defense", "both"} (section 8)."""
    if side not in SIDES:
        raise ValueError(f"side must be one of {SIDES}")
    frame = _canonical(structure)
    n = len(frame)
    donor = {r: np.full(n, -1) for r in ("defense", "offense")}
    stratum_id = np.empty(n, dtype=object)
    valid_row = np.zeros(n, dtype=bool)
    span_row = np.zeros(n, dtype=int)
    band_merged = np.zeros(n, dtype=bool)
    failures: list[str] = []
    for season, sub in frame.groupby("season", sort=True):
        base = sub.index.to_numpy()
        planner = _SeasonPlanner(sub.reset_index(drop=True), m, side, retry_cap)
        for s in planner.plan():
            pos = base[s.rows]
            bands = sorted({int(b) for b in planner.band[s.rows]})
            sid = f"{season}:w{s.weeks[0]}-{s.weeks[-1]}:b{BANDS[bands[0]]}~{BANDS[bands[-1]]}"
            stratum_id[pos] = sid
            span_row[pos] = len(s.weeks)
            band_merged[pos] = len(bands) > 1
            if s.perms is None:
                failures.append(f"stratum {sid} invalid")
                continue
            valid_row[pos] = True
            for role, perm in s.perms.items():
                donor[role][pos] = pos[perm]
    week_merged = span_row > 1
    shares: dict[str, float] = {}
    for group in ("training", "headline"):
        mask = frame["season"].map(_cap_group).eq(group).to_numpy()
        shares[group] = float(week_merged[mask].mean()) if mask.any() else 0.0
        if shares[group] > WEEK_MERGED_ROW_CAP:
            failures.append(f"week-merged share {shares[group]:.4f} > cap ({group})")
    table = frame.loc[:, list(STRUCTURE_COLUMNS)].copy()
    table["stratum_id"] = stratum_id
    table["stratum_valid"] = valid_row
    table["band_merged"] = band_merged
    table["week_merged"] = week_merged
    table["weeks_span"] = span_row
    for role, col_team in (("defense", "opponent"), ("offense", "team")):
        if role == "offense" and side == "defense":
            continue
        idx = donor[role]
        have = idx >= 0
        safe = np.where(have, idx, 0)
        table[f"donor_{role}"] = np.where(
            have, frame[col_team].to_numpy(object)[safe], None
        )
        table[f"{role}_src_week"] = np.where(have, frame["week"].to_numpy()[safe], -1)
        table[f"{role}_src_kickoff"] = (
            frame["kickoff_utc"].iloc[safe].reset_index(drop=True).where(have)
        )
    table = (
        table.assign(_orig=frame["_orig"]).sort_values("_orig").drop(columns="_orig")
    )
    table = table.reset_index(drop=True)
    return DonorMap(m, side, table, not failures, shares, tuple(failures))


def derange_all(
    structure: pd.DataFrame, n: int = N_VARIANTS
) -> dict[str, list[DonorMap]]:
    """The ``n`` variants (m = 1..n) of ``int_plc`` and ``add_plc``."""
    return {
        "int_plc": [derange(structure, m, side="defense") for m in range(1, n + 1)],
        "add_plc": [derange(structure, m, side="both") for m in range(1, n + 1)],
    }


def validate_derangements(
    maps: list[DonorMap], *, raise_on_invalid: bool = True
) -> dict[str, object]:
    """Failure rule: any invalid variant is an acceptance failure."""
    invalid = {dm.m: list(dm.failures) for dm in maps if not dm.valid}
    report = {
        "n_variants": len(maps),
        "n_invalid": len(invalid),
        "all_valid": not invalid,
        "invalid_reasons": invalid,
    }
    if invalid and raise_on_invalid:
        raise DerangementInvalidError(f"invalid derangements: {invalid}")
    return report


# ------------------------------------------------------------- profile access
def _index_profiles(profiles: pd.DataFrame) -> pd.DataFrame:
    indexed = profiles.set_index(_KEY)
    if not indexed.index.is_unique:
        raise ValueError("profiles must be unique per (season, week, cutoff_utc, team)")
    return indexed


def _components(indexed: pd.DataFrame, season, week, cutoff, team) -> pd.DataFrame:
    keys = pd.MultiIndex.from_arrays(
        [
            np.asarray(season),
            np.asarray(week),
            pd.DatetimeIndex(cutoff),
            np.asarray(team),
        ]
    )
    loc = indexed.index.get_indexer(keys)
    if (loc < 0).any():
        raise ValueError(f"{int((loc < 0).sum())} profile lookups missing from T")
    return indexed.iloc[loc].reset_index(drop=True)


def _weaker(a: pd.Series, b: pd.Series) -> pd.Series:
    rank = {s: i for i, s in enumerate(STATE_ORDER)}
    ra, rb = a.map(rank), b.map(rank)
    return pd.Series(np.where(ra >= rb, a, b), index=a.index)


def _input_frame(comp: pd.DataFrame, inputs: tuple[str, ...]) -> pd.DataFrame:
    """Input values and ``<input>_state`` from component columns."""
    parts = {
        "PROE_O": (("proe_off",), None),
        "C_O": (("pass_sr_off", "rush_sr_off"), "diff"),
        "X20_O": (("x20_off",), None),
        "V_D": (("pass_sr_def", "rush_sr_def"), "diff"),
        "X20_D": (("x20_def",), None),
    }
    out = {}
    for k in inputs:
        cols, kind = parts[k]
        if kind == "diff":
            out[k] = comp[cols[0]] - comp[cols[1]]
            out[f"{k}_state"] = _weaker(
                comp[f"{cols[0]}_state"], comp[f"{cols[1]}_state"]
            )
        else:
            out[k] = comp[cols[0]]
            out[f"{k}_state"] = comp[f"{cols[0]}_state"]
    return pd.DataFrame(out)


def _role_inputs(role: str) -> tuple[str, ...]:
    return OFFENSE_INPUTS if role == "offense" else DEFENSE_INPUTS


def _role_values(
    indexed: pd.DataFrame, table: pd.DataFrame, role: str, which: str
) -> pd.DataFrame:
    """Input frame of a role: ``assigned`` (donor at recipient cutoff), ``true``
    (own team / true opponent at recipient cutoff) or ``source`` (donor at the
    source row's own cutoff)."""
    ok = table["stratum_valid"].to_numpy()
    sub = table.loc[ok]
    if which == "true":
        team = sub["team" if role == "offense" else "opponent"]
    else:
        team = sub[f"donor_{role}"]
    week = sub["week"] if which != "source" else sub[f"{role}_src_week"]
    cutoff = sub["kickoff_utc"] if which != "source" else sub[f"{role}_src_kickoff"]
    comp = _components(indexed, sub["season"], week, cutoff, team)
    frame = _input_frame(comp, _role_inputs(role))
    frame.index = sub.index
    return frame.reindex(table.index)


def apply_derangement(
    x: pd.DataFrame, donor_map: DonorMap, profiles: pd.DataFrame
) -> pd.DataFrame:
    """Copy of the game-row input frame ``x`` (schema X) with deranged inputs.

    ``defense`` replaces ``V_D``/``X20_D`` (and their states) by the donor
    defenses' values at the recipient cutoff; ``both`` additionally replaces
    ``PROE_O``/``C_O``/``X20_O``.  Kept columns are untouched (bitwise equal).
    Rows are matched on (season, game_id, team).
    """
    if not donor_map.valid:
        raise DerangementInvalidError(f"derangement m={donor_map.m} is invalid")
    table = donor_map.table
    keys = ["season", "game_id", "team"]
    pos = pd.MultiIndex.from_frame(x[keys]).get_indexer(
        pd.MultiIndex.from_frame(table[keys])
    )
    if (pos < 0).any() or len(set(pos)) != len(pos):
        raise ValueError("structure rows do not align one-to-one with x")
    indexed = _index_profiles(profiles)
    out = x.copy()
    for role in donor_map.roles:
        assigned = _role_values(indexed, table, role, "assigned")
        for col in assigned.columns:
            out.iloc[pos, out.columns.get_loc(col)] = assigned[col].to_numpy()
    return out


# ------------------------------------------------------------------ diagnostics
def identical_across_kickoffs(profiles: pd.DataFrame) -> list[tuple[int, int, str]]:
    """(season, week, team) whose profile differs across kickoffs in the week."""
    cols = ["games_played"] + [c for comp in COMPONENTS for c in (comp, f"{comp}_n")]
    nuniq = profiles.groupby(["season", "week", "team"], sort=True)[cols].nunique(
        dropna=False
    )
    differs = nuniq.gt(1).any(axis=1)
    return [(int(s), int(w), str(t)) for s, w, t in differs[differs].index]


def band_of(games_played: np.ndarray) -> np.ndarray:
    edges = np.array([2, 4, 6, 8])
    return np.searchsorted(edges, np.asarray(games_played), side="right")


def _corr(a: np.ndarray, b: np.ndarray) -> float:
    keep = ~(np.isnan(a) | np.isnan(b))
    if keep.sum() < 3 or np.std(a[keep]) == 0 or np.std(b[keep]) == 0:
        return float("nan")
    return float(np.corrcoef(a[keep], b[keep])[0, 1])


def derangement_diagnostics(
    donor_map: DonorMap,
    profiles: pd.DataFrame,
    *,
    training_sd: Mapping[str, float] | None = None,
) -> dict[str, object]:
    """Per-m outcome-free diagnostics of section 8 (valid rows only)."""
    table, indexed = donor_map.table, _index_profiles(profiles)
    valid = table["stratum_valid"].to_numpy()
    non_identical = set(identical_across_kickoffs(profiles))
    train_rows = table["season"].isin(SEASONS_TRAIN).to_numpy() & valid
    report: dict[str, object] = {
        "m": donor_map.m,
        "side": donor_map.side,
        "valid": donor_map.valid,
        "n_rows": int(len(table)),
        "n_rows_without_donor": int((~valid).sum()),
        "band_merged_share": float(table["band_merged"].mean()),
        "week_merged_share": float(table["week_merged"].mean()),
        "week_merged_share_training": donor_map.week_merged_share["training"],
        "week_merged_share_headline": donor_map.week_merged_share["headline"],
        "non_identical_team_weeks": sorted(non_identical),
    }
    roles: dict[str, object] = {}
    for role in donor_map.roles:
        true = _role_values(indexed, table, role, "true")
        assigned = _role_values(indexed, table, role, "assigned")
        source = _role_values(indexed, table, role, "source")
        sd = {
            k: (
                training_sd[k]
                if training_sd is not None
                else float(true.loc[train_rows if train_rows.any() else valid, k].std())
            )
            for k in _role_inputs(role)
        }
        true_team = table["team" if role == "offense" else "opponent"]
        gp_donor = _games_played(indexed, table, table[f"donor_{role}"], valid)
        gp_true = _games_played(indexed, table, true_team, valid)
        wm = table["week_merged"].to_numpy() & valid
        info: dict[str, object] = {
            "exact_band_match_share": float(
                (band_of(gp_donor) == band_of(gp_true)).mean()
            ),
            "mean_abs_games_played_diff": float(np.abs(gp_donor - gp_true).mean()),
            "donor_true_corr": {},
            "week_merged_value_shift_mean": {},
            "week_merged_value_shift_max": {},
            "ks_distance_by_season": {},
            "marginal_exact_row_share": _marginal_exact_rows(
                table, role, true, assigned, non_identical
            )
            / max(len(table), 1),
        }
        for k in _role_inputs(role):
            a, t = assigned[k].to_numpy(float), true[k].to_numpy(float)
            info["donor_true_corr"][k] = _corr(a[valid], t[valid])
            shift = np.abs(a - source[k].to_numpy(float))[wm] / sd[k]
            shift = shift[~np.isnan(shift)] if sd[k] > 0 else np.array([])
            info["week_merged_value_shift_mean"][k] = (
                float(shift.mean()) if len(shift) else float("nan")
            )
            info["week_merged_value_shift_max"][k] = (
                float(shift.max()) if len(shift) else float("nan")
            )
            for season, idx in table[valid].groupby("season").groups.items():
                x1, x2 = a[idx], t[idx]
                x1, x2 = x1[~np.isnan(x1)], x2[~np.isnan(x2)]
                info["ks_distance_by_season"].setdefault(int(season), {})[k] = (
                    float(ks_2samp(x1, x2).statistic)
                    if len(x1) and len(x2)
                    else float("nan")
                )
        roles[role] = info
    report["roles"] = roles
    report["marginal_exact_row_share"] = min(
        r["marginal_exact_row_share"] for r in roles.values()
    )
    return report


def _games_played(
    indexed: pd.DataFrame, table: pd.DataFrame, team: pd.Series, valid: np.ndarray
) -> np.ndarray:
    comp = _components(
        indexed,
        table["season"][valid],
        table["week"][valid],
        table["kickoff_utc"][valid],
        team[valid],
    )
    return comp["games_played"].to_numpy(float)


def _marginal_exact_rows(
    table: pd.DataFrame,
    role: str,
    true: pd.DataFrame,
    assigned: pd.DataFrame,
    non_identical: set[tuple[int, int, str]],
) -> int:
    """Rows in single-week strata verified identical whose assigned multiset of
    values equals the true multiset (checked, not assumed)."""
    count = 0
    pool_col = "team" if role == "offense" else "opponent"
    for _, g in table[table["stratum_valid"] & ~table["week_merged"]].groupby(
        "stratum_id"
    ):
        teams = set(g[pool_col]) | set(g[f"donor_{role}"])
        if any(
            (int(g["season"].iloc[0]), int(g["week"].iloc[0]), t) in non_identical
            for t in teams
        ):
            continue
        same = all(
            np.array_equal(
                np.sort(assigned.loc[g.index, k].to_numpy(float)),
                np.sort(true.loc[g.index, k].to_numpy(float)),
                equal_nan=True,
            )
            for k in _role_inputs(role)
        )
        count += len(g) if same else 0
    return count
