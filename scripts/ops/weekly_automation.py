#!/usr/bin/env python3
"""Unattended weekly season update (GitHub Actions controller).

Mirrors the manual path in docs/ops/weekly_runbook.md (``make season-close-week``,
``season-market-revision``, ``season-prepare``, ``season-release``) without zsh or
the macOS Keychain: credentials come from the environment and every child process
gets an explicitly built environment (no inheritance across roles).

Modes
  close-week      Sunday: capture lines, build the next week's revision, refresh
                  score exceptions, commit+push to ``dev``, prepare, check parity,
                  release Preview then Production, probe live health.
  market-refresh  Monday: refresh the active week's lines only, same release tail.
  plan-only       Week detection, credential presence, read-only role checks and
                  cutoff arithmetic. No captures, no writes.

Exit codes: 0 done or nothing to do, 1 stopped (a human is needed), 2 bad setup.
The repository is public: this module prints only IDs, hashes and counts. Child
output is shown (redacted, tail only) only when a step fails.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Sequence
from unittest import mock
from zoneinfo import ZoneInfo

SEASON = 2026
# The last regular-season week in the 2026 provider schedule (verified
# 2026-11-11: weeks 14 and 16 hold no regular games; week 15 is Army-Navy on
# 2026-12-12). The official record ends here; postseason is never ingested.
FINAL_REGULAR_WEEK = 15
CONF = Path(f"conf/season/{SEASON}")
EXCEPTIONS_FILE = CONF / "score_reconciliation_exceptions.json"
MODEL_MANIFEST = CONF / "model_manifest_v1.json"
SEASON_OUTPUT = Path(f"artifacts/season/{SEASON}/preview")
RECEIPT_DIR = Path(f"artifacts/season/{SEASON}/weekly-automation")
HEALTH_URL = "https://c-ks-picks-cfb.vercel.app/api/health"
CUTOFF_MARGIN = timedelta(minutes=5)
EARLIER_KICKOFF_MARGIN = timedelta(hours=6)
MAX_CUTOFF_WAIT = timedelta(minutes=20)
HEALTH_TIMEOUT_S = 600
HEALTH_POLL_S = 20

# Explicit stale-cutoff corrections for one specific build. The Week 9 manifests
# carry pre_week_cutoffs["8"]=2026-10-20T18:00:00Z while the certified w8_v3 has
# 14:39:00Z (no numeric effect; last Week 8 capture was 14:33:30Z). The Week 10
# build corrects it; no other week passes a correction.
CUTOFF_CORRECTIONS: dict[int, tuple[str, ...]] = {
    10: ("8:pre=2026-10-20T14:39:00Z",),
}

PREVIEW_R2 = (
    "CFB_R2_PREVIEW_BUCKET",
    "CFB_R2_PREVIEW_ACCOUNT_ID",
    "CFB_R2_PREVIEW_ACCESS_KEY",
    "CFB_R2_PREVIEW_SECRET_KEY",
)
REQUIRED_SECRETS = (
    "CFBD_API_KEY",
    "PREVIEW_DATABASE_URL",
    "PRODUCTION_PIPELINE_DATABASE_URL",
    *PREVIEW_R2,
)
PASSTHROUGH = (
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "TMPDIR",
    "UV_CACHE_DIR",
    "UV_PROJECT_ENVIRONMENT",
    "VIRTUAL_ENV",
    "XDG_CACHE_HOME",
    "SSL_CERT_FILE",
    "REQUESTS_CA_BUNDLE",
)


class StopRunError(Exception):
    """A human is needed; the run ends with a failing exit code."""


class SkipRunError(Exception):
    """Nothing to do; the run ends successfully."""


# ---------------------------------------------------------------- pure logic


@dataclass(frozen=True)
class Game:
    game_id: int
    start: datetime | None
    final: bool
    #: The provider's kickoff time is a placeholder, not an announced time.
    time_tbd: bool = False


EASTERN = ZoneInfo("America/New_York")


def is_placeholder_kickoff(start: datetime, tbd_flag: bool | None = None) -> bool:
    """Is ``start`` the provider's "time not announced" placeholder?

    CFBD's ``start_time_tbd`` flag decides when present. Without it the
    placeholder is exactly midnight Eastern, in daylight or standard time (the
    rule of ``isTimeTbd`` in ``web/src/lib/time-et.ts``).
    """
    if tbd_flag is not None:
        return bool(tbd_flag)
    local = start.astimezone(EASTERN)
    return (local.hour, local.minute, local.second, local.microsecond) == (0, 0, 0, 0)


@dataclass(frozen=True)
class Decision:
    action: str  # run | skip | stop
    reason: str
    completed_week: int
    upcoming_week: int
    #: A final close: the last regular week is complete and no later week opens.
    final: bool = False
    #: Market refresh only: active-release placeholder games whose real kickoff
    #: time the provider now shows. Non-zero means refresh the schedule first.
    announced_placeholders: int = 0


def iso_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_z(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def first_kickoff(games: Sequence[Game]) -> datetime | None:
    starts = [g.start for g in games if g.start]
    return min(starts) if starts else None


def last_kickoff(games: Sequence[Game]) -> datetime | None:
    starts = [g.start for g in games if g.start]
    return max(starts) if starts else None


def decide_close_week(
    *,
    now: datetime,
    active_week: int,
    completed: Sequence[Game],
    upcoming: Sequence[Game],
    final_week: int = FINAL_REGULAR_WEEK,
    final_released: bool = False,
) -> Decision:
    done, nxt = active_week, active_week + 1
    is_final = nxt > final_week

    def d(action: str, reason: str) -> Decision:
        return Decision(action, reason, done, nxt, final=is_final and action == "run")

    if is_final and final_released:
        return d(
            "skip", f"the final regular-season close (week {done}) is already live"
        )
    if is_final and upcoming:
        return d("skip", f"week {nxt} is past the final regular-season week")
    if not completed:
        return d("stop", f"no games found for completed week {done}")
    missing = [g for g in completed if not g.final]
    if missing:
        kick = first_kickoff(completed)
        if kick is not None and kick > now:
            return d("skip", f"week {done} has not started (already rolled over)")
        return d("stop", f"{len(missing)} week {done} game(s) have no final score")
    if is_final:
        return d("run", f"week {done} is final; closing the regular season")
    if not upcoming:
        return d("skip", f"week {nxt} has no scheduled games")
    kick = first_kickoff(upcoming)
    if kick is None:
        return d("stop", f"week {nxt} has no kickoff times")
    if kick <= now:
        return d("stop", f"week {nxt} first kickoff {iso_z(kick)} already passed")
    return d("run", "completed week final; upcoming week not started")


def decide_market_refresh(
    *,
    now: datetime,
    active_week: int,
    upcoming: Sequence[Game],
    lined: int,
    total: int,
    force: bool,
    active_placeholders: frozenset[int] = frozenset(),
) -> Decision:
    """``active_placeholders``: game IDs whose kickoff in the active release is a placeholder."""
    announced = sum(
        1
        for g in upcoming
        if g.game_id in active_placeholders and g.start is not None and not g.time_tbd
    )

    def d(action: str, reason: str) -> Decision:
        return Decision(
            action,
            reason,
            active_week - 1,
            active_week,
            announced_placeholders=announced if action == "run" else 0,
        )

    kick = first_kickoff(upcoming)
    if kick is None:
        return d("skip", f"week {active_week} has no scheduled games")
    if kick <= now:
        return d("skip", f"week {active_week} first kickoff already passed")
    times = (
        f"{announced} of {len(active_placeholders)} placeholder kickoff times announced"
    )
    if total and lined >= total and not force:
        if announced:
            return d(
                "run", f"week {active_week} fully lined ({lined}/{total}); {times}"
            )
        reason = f"week {active_week} already fully lined ({lined}/{total})"
        if active_placeholders:
            reason += f"; {times}"
        return d("skip", reason)
    reason = f"week {active_week} lined {lined}/{total}"
    return d("run", f"{reason}; {times}" if active_placeholders else reason)


def pre_week_cutoff(last_capture_end: datetime) -> datetime:
    """Last capture plus five minutes, truncated to whole seconds."""
    return (last_capture_end + CUTOFF_MARGIN).replace(microsecond=0)


def check_cutoff_window(
    cutoff: datetime,
    *,
    upcoming_first_kickoff: datetime | None,
    completed_last_kickoff: datetime | None,
) -> None:
    if upcoming_first_kickoff is not None and cutoff >= upcoming_first_kickoff:
        raise StopRunError(f"cutoff {iso_z(cutoff)} is not before the first kickoff")
    if (
        completed_last_kickoff is not None
        and cutoff < completed_last_kickoff + EARLIER_KICKOFF_MARGIN
    ):
        raise StopRunError(
            f"cutoff {iso_z(cutoff)} is under 6h after the last earlier kickoff"
        )


def manifest_versions(conf: Path, week: int) -> dict[int, Path]:
    pattern = re.compile(rf"revision_manifest_w{week}_v(\d+)\.json")
    found = {}
    for path in conf.glob(f"revision_manifest_w{week}_v*.json"):
        match = pattern.fullmatch(path.name)
        if match:
            found[int(match.group(1))] = path
    return found


def lined_improved(new_lined: int, active_lined: int) -> bool:
    return new_lined > active_lined


def child_env(
    role: str, secrets: dict[str, str], base: dict[str, str]
) -> dict[str, str]:
    """Environment for one subprocess, built from scratch.

    ``role``: ``preview`` (capture, build, prepare, Preview release, parity),
    ``odds`` (preview plus the Odds API key), ``production`` (Production release),
    ``git`` (no credentials).
    """
    env = {k: base[k] for k in PASSTHROUGH if k in base}
    if role == "git":
        return env
    env["PYTHONPATH"] = "src:."
    env["CFB_STORAGE_BACKEND"] = "r2"
    preview_url = secrets["PREVIEW_DATABASE_URL"]
    if role in ("preview", "odds"):
        env.update({k: secrets[k] for k in PREVIEW_R2})
        env["CFBD_API_KEY"] = secrets["CFBD_API_KEY"]
        env["CFB_ARTIFACT_ENV"] = "preview"
        env["PREVIEW_DATABASE_URL"] = preview_url
        env["DATABASE_URL"] = preview_url
        env["CFB_RUNTIME_TARGET_RESOLVED"] = "preview"
        if role == "odds":
            env["THE_ODDS_API_KEY"] = secrets["THE_ODDS_API_KEY"]
        return env
    if role == "production":
        # Same bucket under both prefixes (runbook, Environments); the release
        # reads only local files, this just satisfies storage resolution.
        for key in PREVIEW_R2:
            env[key] = secrets[key]
            env[key.replace("CFB_R2_PREVIEW_", "CFB_R2_")] = secrets[key]
        env["CFB_ARTIFACT_ENV"] = "production"
        env["DATABASE_URL"] = secrets["PRODUCTION_PIPELINE_DATABASE_URL"]
        env["PREVIEW_DATABASE_URL"] = preview_url
        return env
    raise ValueError(f"unknown role {role}")


def redact(text: str, secrets: dict[str, str]) -> str:
    for value in secrets.values():
        if value and len(value) >= 6:
            text = text.replace(value, "***")
    return re.sub(r"postgres(ql)?://\S+", "postgres://***", text)


# --------------------------------------------------------------------- seams


@dataclass
class Deps:
    """Everything touching the clock, subprocesses, databases and the network."""

    now: Callable[[], datetime]
    sleep: Callable[[float], None]
    run: Callable[[Sequence[str], dict[str, str], int], tuple[int, str]]
    query: Callable[[str, str, tuple], list[tuple]]  # (role, sql, params)
    games: Callable[[int], list[Game]]
    health: Callable[[], dict | None]
    lined_in_manifest: Callable[[Path, int], int]


def default_deps(secrets: dict[str, str]) -> Deps:
    def run(argv, env, timeout):
        proc = subprocess.run(
            list(argv),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout

    def query(role, sql, params):
        import psycopg

        url = secrets[
            "PRODUCTION_PIPELINE_DATABASE_URL"
            if role == "production"
            else "PREVIEW_DATABASE_URL"
        ]
        with psycopg.connect(url, options="-c default_transaction_read_only=on") as c:
            return [tuple(r) for r in c.execute(sql, params).fetchall()]

    def games(week):
        import cfbd

        from cks_picks_cfb.data.base import BaseIngester

        api = cfbd.GamesApi(
            cfbd.ApiClient(cfbd.Configuration(access_token=secrets["CFBD_API_KEY"]))
        )
        out = []
        for g in api.get_games(
            year=SEASON, week=week, season_type="regular", classification="fbs"
        ):
            r = BaseIngester.provider_value(g)
            start = r.get("startDate", r.get("start_date"))
            if isinstance(start, str):
                start = parse_z(start)
            pts = (
                r.get("homePoints", r.get("home_points")),
                r.get("awayPoints", r.get("away_points")),
            )
            final = bool(r.get("completed")) and None not in pts
            tbd = (
                is_placeholder_kickoff(
                    start, r.get("startTimeTbd", r.get("start_time_tbd"))
                )
                if start
                else False
            )
            out.append(Game(int(r["id"]), start, final, tbd))
        return out

    def health():
        import requests

        try:
            resp = requests.get(HEALTH_URL, timeout=15)
            return resp.json() if resp.status_code == 200 else None
        except (requests.RequestException, ValueError):
            return None

    def lined_in_manifest(manifest_path, week):
        from cks_picks_cfb.data.storage import get_storage
        from cks_picks_cfb.season.inputs import frame

        manifest = json.loads(manifest_path.read_text())
        # In-process storage read: scope the Preview storage env to this call.
        with mock.patch.dict(
            os.environ, child_env("preview", secrets, dict(os.environ))
        ):
            store = get_storage(environment="preview")
            schedule = frame(store, manifest["inputs"]["schedule"])
            quotes = frame(store, manifest["inputs"]["market_quotes"])
        ids = set(schedule.loc[schedule.week == week, "game_id"])
        q = quotes[quotes.game_id.isin(ids)]
        both = q.groupby("game_id").agg(s=("spread", "count"), t=("total", "count"))
        return int(((both.s > 0) & (both.t > 0)).sum())

    return Deps(
        now=lambda: datetime.now(timezone.utc),
        sleep=time.sleep,
        run=run,
        query=query,
        games=games,
        health=health,
        lined_in_manifest=lined_in_manifest,
    )


# ---------------------------------------------------------------- controller


@dataclass
class Controller:
    mode: str
    force: bool
    skip_production: bool
    secrets: dict[str, str]
    deps: Deps
    base_env: dict[str, str]
    root: Path = Path(".")
    summary: dict[str, Any] = field(default_factory=dict)
    #: Owner-chosen, one run only: completed weeks whose pregame snapshot
    #: ``cutoff_utc`` the close-week parity gate may accept as changed.
    accept_cutoff_corrections: tuple[int, ...] = ()
    #: What this run actually does, resolved by ``detect``. ``mode`` is never
    #: rewritten (plan-only must stay plan-only); a market-refresh run for a
    #: week that kicked off without a rollover becomes "close-week".
    effective_mode: str = ""

    # -- plumbing
    def log(self, message: str) -> None:
        print(message, flush=True)

    def conf(self) -> Path:
        return self.root / CONF

    def step(
        self, name: str, argv: Sequence[str], role: str, timeout: int = 1800
    ) -> str:
        env = child_env(role, self.secrets, self.base_env)
        started = self.deps.now()
        code, output = self.deps.run(argv, env, timeout)
        seconds = int((self.deps.now() - started).total_seconds())
        self.summary.setdefault("steps", []).append(
            {"step": name, "exit": code, "seconds": seconds}
        )
        if code != 0:
            tail = "\n".join(redact(output, self.secrets).splitlines()[-40:])
            self.log(f"step {name} failed (exit {code}); output tail:\n{tail}")
            raise StopRunError(f"step {name} failed")
        self.log(f"step {name} ok ({seconds}s)")
        return output

    def py(self, script: str, *args: str) -> list[str]:
        return ["uv", "run", "--frozen", "python", script, *map(str, args)]

    def git(self, *args: str) -> str:
        return self.step(f"git {args[0]}", ["git", *args], "git", timeout=300)

    # -- database facts
    def active_production(self) -> tuple[str, int]:
        rows = self.deps.query(
            "production",
            "SELECT release_id, active_week FROM season_releases "
            "WHERE environment = 'production' AND season = %s AND status = 'active'",
            (SEASON,),
        )
        if len(rows) != 1:
            raise StopRunError(
                f"expected one active Production release, found {len(rows)}"
            )
        return rows[0][0], int(rows[0][1])

    def active_release(self, role: str) -> str | None:
        env = "production" if role == "production" else "preview"
        rows = self.deps.query(
            role,
            "SELECT release_id FROM season_releases "
            "WHERE environment = %s AND season = %s AND status = 'active'",
            (env, SEASON),
        )
        return rows[0][0] if rows else None

    def preview_active_week(self) -> int | None:
        rows = self.deps.query(
            "preview",
            "SELECT active_week FROM season_releases "
            "WHERE environment = 'preview' AND season = %s AND status = 'active'",
            (SEASON,),
        )
        return int(rows[0][0]) if rows else None

    def preview_candidate_state(self, release_id: str, run_manifest_sha: str) -> str:
        """``absent``, ``verified`` (this exact candidate is active) or ``collision``.

        The release id derives from the code commit, so a rerun at the same HEAD
        reuses it, yet every prepare yields different payload bytes. Production
        demands a verified Preview activation of the same bytes, so only an
        active row with the same run-manifest hash (which pins the payload sha)
        counts; any other row under this id cannot be re-staged.
        """
        rows = self.deps.query(
            "preview",
            "SELECT status, run_manifest_sha256 FROM season_releases "
            "WHERE release_id = %s",
            (f"preview-{release_id}",),
        )
        if not rows:
            return "absent"
        return (
            "verified"
            if tuple(rows[0]) == ("active", run_manifest_sha)
            else "collision"
        )

    def production_coverage(self, release_id: str, week: int) -> tuple[int, int]:
        rows = self.deps.query(
            "production",
            "SELECT count(*), count(*) FILTER (WHERE home_team_spread_line IS NOT NULL "
            "AND total_line IS NOT NULL) FROM season_release_games "
            "WHERE release_id = %s AND week = %s",
            (release_id, week),
        )
        return int(rows[0][1]), int(rows[0][0])

    def active_placeholder_ids(self, release_id: str, week: int) -> frozenset[int]:
        """Week games whose kickoff in the active release is a placeholder.

        The release stores no provider flag, so this uses the midnight-Eastern rule.
        """
        rows = self.deps.query(
            "production",
            "SELECT game_id, start_date FROM season_release_games "
            "WHERE release_id = %s AND week = %s",
            (release_id, week),
        )
        return frozenset(int(g) for g, start in rows if is_placeholder_kickoff(start))

    def active_manifest_sha(self, release_id: str) -> str | None:
        rows = self.deps.query(
            "production",
            "SELECT revision_manifest_sha256 FROM season_releases WHERE release_id = %s",
            (release_id,),
        )
        return rows[0][0] if rows else None

    # -- checks
    def check_secrets(self, need_odds: bool) -> dict[str, bool]:
        names = (*REQUIRED_SECRETS, "THE_ODDS_API_KEY")
        present = {n: bool(self.secrets.get(n)) for n in names}
        missing = [n for n in REQUIRED_SECRETS if not present[n]]
        if need_odds and not present["THE_ODDS_API_KEY"]:
            missing.append("THE_ODDS_API_KEY")
        self.summary["secrets_present"] = present
        if missing:
            raise StopRunError("missing credentials: " + ", ".join(missing))
        return present

    def check_roles(self) -> None:
        prev = self.deps.query(
            "preview",
            "SELECT current_user, has_table_privilege(current_user, "
            "'catalog.source_captures', 'INSERT'), has_table_privilege(current_user, "
            "'season_releases', 'INSERT')",
            (),
        )[0]
        prod = self.deps.query(
            "production",
            "SELECT current_user, has_table_privilege(current_user, "
            "'season_releases', 'SELECT')",
            (),
        )[0]
        self.summary["roles"] = {
            "preview_login": prev[0],
            "preview_source_captures_insert": bool(prev[1]),
            "preview_season_releases_insert": bool(prev[2]),
            "production_login": prod[0],
            "production_season_releases_select": bool(prod[1]),
        }
        if prev[0] != "cks_preview_pipeline":
            raise StopRunError(
                "the Preview secret is not the cks_preview_pipeline login"
            )
        if not (prev[1] and prev[2] and prod[1]):
            raise StopRunError("database role grants are insufficient")

    # -- entry
    def run(self) -> int:
        try:
            self.summary.update({"mode": self.mode, "force": self.force})
            started = self.deps.now()
            self.summary["started_at"] = iso_z(started)
            self.check_secrets(need_odds=self.mode != "plan-only")
            release_id, active_week = self.active_production()
            self.summary.update(
                {"active_production_release": release_id, "active_week": active_week}
            )
            if self.mode == "plan-only":
                self.check_roles()
            decision = self.detect(started, release_id, active_week)
            self.summary["decision"] = decision.__dict__
            self.log(f"decision: {decision.action} - {decision.reason}")
            if decision.action == "skip":
                raise SkipRunError(decision.reason)
            if decision.action == "stop":
                raise StopRunError(decision.reason)
            if self.mode == "plan-only":
                self.plan_cutoffs(decision)
                self.summary["result"] = "planned"
                return 0
            if self.effective_mode == "close-week":
                self.close_week(decision, started)
            else:
                self.market_refresh(decision, release_id)
            self.summary["result"] = "released"
            return 0
        except SkipRunError as exc:
            self.summary["result"] = f"skipped: {exc}"
            return 0
        except StopRunError as exc:
            self.summary["result"] = f"stopped: {exc}"
            self.log(f"STOP: {exc}")
            return 1
        finally:
            self.write_receipt()

    def detect(self, now: datetime, release_id: str, active_week: int) -> Decision:
        if self.mode == "market-refresh" or (
            self.mode == "plan-only" and now.weekday() == 0
        ):
            upcoming = self.deps.games(active_week)
            kick = first_kickoff(upcoming)
            if kick is not None and kick <= now:
                # The active week already started, so the Sunday close never
                # rolled it over. Finish that rollover instead of skipping.
                self.effective_mode = "close-week"
                self.log(
                    f"catch-up: week {active_week} kicked off without rollover; "
                    "running close-week"
                )
                self.summary.update(
                    {"caught_up": True, "effective_mode": self.effective_mode}
                )
                return decide_close_week(
                    now=now,
                    active_week=active_week,
                    completed=upcoming,
                    upcoming=self.deps.games(active_week + 1),
                    final_released=self.final_released(release_id, active_week),
                )
            self.effective_mode = "market-refresh"
            lined, total = self.production_coverage(release_id, active_week)
            self.summary["coverage"] = {"lined": lined, "total": total}
            placeholders = self.active_placeholder_ids(release_id, active_week)
            self.summary["placeholder_kickoffs"] = len(placeholders)
            return decide_market_refresh(
                now=now,
                active_week=active_week,
                upcoming=upcoming,
                lined=lined,
                total=total,
                force=self.force,
                active_placeholders=placeholders,
            )
        self.effective_mode = "close-week"
        completed = self.deps.games(active_week)
        upcoming = self.deps.games(active_week + 1)
        self.summary["games"] = {
            "completed": len(completed),
            "completed_final": sum(g.final for g in completed),
            "upcoming": len(upcoming),
        }
        return decide_close_week(
            now=now,
            active_week=active_week,
            completed=completed,
            upcoming=upcoming,
            final_released=self.final_released(release_id, active_week),
        )

    def final_released(self, release_id: str, active_week: int) -> bool:
        """Is the active Production release the final close (its revision manifest)?

        The pre-final release and the final one both have active week 15, so the
        committed final manifest's hash is what tells them apart.
        """
        if active_week != FINAL_REGULAR_WEEK:
            return False
        versions = manifest_versions(self.conf(), FINAL_REGULAR_WEEK + 1)
        if not versions:
            return False
        top = versions[max(versions)]
        final_sha = hashlib.sha256(top.read_bytes()).hexdigest()
        live = self.active_manifest_sha(release_id)
        if live == final_sha:
            return True
        return live is not None and self.derived_from_final(live, top, final_sha)

    def derived_from_final(self, live: str, final: Path, final_sha: str) -> bool:
        """Is the live manifest a committed EPA derivation of the final manifest?"""
        pattern = f"revision_manifest_w{FINAL_REGULAR_WEEK + 1}_epa_v*.json"
        for path in self.conf().glob(pattern):
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != live:
                continue
            try:
                source = json.loads(raw)["derived_from"]
                return (
                    source["sha256"] == final_sha
                    and Path(source["path"]).name == final.name
                )
            except (ValueError, KeyError, TypeError):
                return False
        return False

    def plan_cutoffs(self, decision: Decision) -> None:
        now = self.deps.now()
        upcoming = [] if decision.final else self.deps.games(decision.upcoming_week)
        completed = self.deps.games(decision.completed_week)
        cutoff = pre_week_cutoff(now)
        upcoming_kickoff = first_kickoff(upcoming)
        check_cutoff_window(
            cutoff,
            upcoming_first_kickoff=upcoming_kickoff,
            completed_last_kickoff=last_kickoff(completed)
            if self.effective_mode == "close-week"
            else None,
        )
        self.summary["planned_cutoffs"] = {
            "post_week": iso_z(now),
            "pre_week_if_captured_now": iso_z(cutoff),
            "upcoming_first_kickoff": upcoming_kickoff and iso_z(upcoming_kickoff),
        }

    # -- close-week
    def close_week(self, decision: Decision, started: datetime) -> None:
        done, nxt = decision.completed_week, decision.upcoming_week
        manifest = self.conf() / f"revision_manifest_w{nxt}_v1.json"
        if decision.final:
            self.summary["final_close"] = True
        if manifest.exists():
            self.log(f"manifest for week {nxt} exists on dev; resuming at prepare")
            self.summary["resumed"] = True
        else:
            self.build_close_week(done, nxt, started, manifest, final=decision.final)
        self.prepare_and_release(
            manifest, nxt, "close-week", done, final=decision.final
        )

    def capture(self, week: int, odds: bool = True) -> datetime:
        self.step(
            f"capture cfbd lines w{week}",
            self.py(
                "scripts/data/ingest_week.py",
                "--year",
                SEASON,
                "--week",
                week,
                "--entities",
                "betting_lines",
            ),
            "preview",
        )
        end = self.deps.now()
        return end

    def capture_odds(self, week: int) -> datetime:
        self.step(
            f"capture odds quotes w{week}",
            self.py(
                "scripts/data/fetch_odds_api_market_quotes.py",
                "--year",
                SEASON,
                "--week",
                week,
                "--confirm",
            ),
            "odds",
        )
        return self.deps.now()

    def build_close_week(
        self,
        done: int,
        nxt: int,
        started: datetime,
        manifest: Path,
        *,
        final: bool = False,
    ) -> None:
        last = self.capture(done)
        if final:
            # No later week: nothing to line. The "pre-week" cutoff of the
            # nonexistent week only fixes the run's as-of, after the last capture.
            upcoming_kickoff = None
        else:
            self.capture(nxt)
            last = self.capture_odds(nxt)
            upcoming_kickoff = first_kickoff(self.deps.games(nxt))
        cutoff = pre_week_cutoff(last)
        check_cutoff_window(
            cutoff,
            upcoming_first_kickoff=upcoming_kickoff,
            completed_last_kickoff=last_kickoff(self.deps.games(done)),
        )
        post = iso_z(started)
        self.summary["cutoffs"] = {"post_week": post, "pre_week": iso_z(cutoff)}
        run_id = f"w{nxt}-revision-{started.strftime('%Y%m%d%H%M')}"
        build = self.py(
            "scripts/pipeline/build_season_revision.py",
            "--season", SEASON, "--week", nxt, "--environment", "preview",
            "--incremental", "--as-of", post, "--pre-week-cutoff", iso_z(cutoff),
            "--pipeline-run-id", run_id,
        )  # fmt: skip
        for correction in CUTOFF_CORRECTIONS.get(nxt, ()):
            build += ["--correct-cutoff", correction]
        self.step("build revision", build, "preview", timeout=3000)
        report = self.receipts() / "score-exceptions.json"
        self.step(
            "refresh score exceptions",
            self.py(
                "scripts/pipeline/refresh_score_exceptions.py",
                "--season", SEASON, "--environment", "preview",
                "--revision-manifest", manifest, "--exceptions", EXCEPTIONS_FILE,
                "--completed-week", done, "--report", report,
            ),
            "preview",
        )  # fmt: skip
        self.commit_push(
            [manifest, EXCEPTIONS_FILE],
            "chore(season): add the final regular-season revision manifest"
            if final
            else f"chore(season): add the Week {nxt} revision manifest",
        )

    def commit_push(self, paths: list[Path], message: str) -> None:
        rel = [str(p) for p in paths]
        self.git("add", "--", *rel)
        self.git("commit", "-m", message)
        self.push_clean()

    def push_clean(self) -> None:
        self.git("push", "origin", "HEAD:dev")
        if self.git("status", "--porcelain").strip():
            raise StopRunError("working tree is dirty after commit")
        self.summary["commit"] = self.git("rev-parse", "HEAD").strip()

    def receipts(self) -> Path:
        path = self.root / RECEIPT_DIR
        path.mkdir(parents=True, exist_ok=True)
        return path

    # -- market refresh
    def market_refresh(self, decision: Decision, release_id: str) -> None:
        week = decision.upcoming_week
        versions = manifest_versions(self.conf(), week)
        if not versions:
            raise StopRunError(f"no revision manifest for week {week} on dev")
        top = max(versions)
        top_path = versions[top]
        live_sha = self.active_manifest_sha(release_id)
        top_sha = hashlib.sha256(top_path.read_bytes()).hexdigest()
        if live_sha != top_sha:
            self.log(f"{top_path.name} is committed but not live; resuming at prepare")
            self.summary["resumed"] = True
            live = next(
                (
                    p
                    for p in versions.values()
                    if hashlib.sha256(p.read_bytes()).hexdigest() == live_sha
                ),
                None,
            )
            self.prepare_and_release(
                top_path, week, "market-refresh", week - 1, previous_manifest=live
            )
            return
        schedule_ref = (
            self.refresh_schedule(week, top_path)
            if decision.announced_placeholders
            else None
        )
        self.capture(week)
        last = self.capture_odds(week)
        cutoff = pre_week_cutoff(last)
        check_cutoff_window(
            cutoff,
            upcoming_first_kickoff=first_kickoff(self.deps.games(week)),
            completed_last_kickoff=None,
        )
        new_path = self.conf() / f"revision_manifest_w{week}_v{top + 1}.json"
        self.step(
            "build market revision",
            self.py(
                "-m", "scripts.pipeline.build_market_revision",
                "--from-manifest", top_path, "--to-manifest", new_path,
                "--revision-id", f"season-{SEASON}-w{week}-preview-r{top + 1}",
                "--cutoff", iso_z(cutoff), "--target-week", week,
                *(["--schedule-ref", schedule_ref] if schedule_ref else []),
            ),
            "preview",
        )  # fmt: skip
        active_lined, _ = self.production_coverage(release_id, week)
        new_lined = self.deps.lined_in_manifest(new_path, week)
        self.summary["market_coverage"] = {"active": active_lined, "new": new_lined}
        # Announced kickoff times are an improvement of their own.
        if (
            not self.force
            and not schedule_ref
            and not lined_improved(new_lined, active_lined)
        ):
            new_path.unlink(missing_ok=True)
            raise SkipRunError(
                f"line coverage did not improve ({new_lined} vs {active_lined})"
            )
        self.commit_push(
            [new_path], f"chore(season): add the Week {week} market-refresh revision"
        )
        self.prepare_and_release(
            new_path, week, "market-refresh", week - 1, previous_manifest=top_path
        )

    def refresh_schedule(self, week: int, active_manifest: Path) -> str:
        """Re-fetch the schedule into new Silver; return the new games ref key."""
        started = self.deps.now()
        run_id = f"w{week}-schedule-{started.strftime('%Y%m%d%H%M')}"
        self.step(
            "refresh schedule",
            self.py(
                "-m", "cks_picks_cfb.ops", "refresh-schedule",
                "--year", SEASON, "--week", week, "--as-of", iso_z(started),
                "--environment", "preview", "--pipeline-run-id", run_id,
                "--previous-manifest", active_manifest,
            ),
            "preview",
            timeout=1800,
        )  # fmt: skip
        self.summary["schedule_refreshed"] = run_id
        return f"artifacts/preview/pipeline-runs/{run_id}/games_ref.json"

    # -- shared tail
    def prepare_and_release(
        self,
        manifest: Path,
        nxt: int,
        parity_mode: str,
        done: int,
        *,
        final: bool = False,
        previous_manifest: Path | None = None,
    ) -> None:
        revision = json.loads(manifest.read_text())
        as_of = parse_z(revision["pre_week_cutoffs"][str(nxt)])
        wait = as_of - self.deps.now()
        if wait > MAX_CUTOFF_WAIT:
            raise StopRunError(
                f"cutoff {iso_z(as_of)} is too far in the future to wait"
            )
        if wait.total_seconds() > 0:
            self.deps.sleep(wait.total_seconds() + 5)
        candidate = self.prepare(manifest, nxt, as_of, final=final)
        production_active = self.active_release("production")
        if production_active == f"production-{candidate['release_id']}":
            raise SkipRunError("candidate is already active in Production")
        state = self.preview_candidate_state(
            candidate["release_id"], candidate["run_manifest_sha256"]
        )
        if state == "collision":
            self.log(
                "Preview already holds this release id with different bytes; "
                "committing an empty retry commit for a fresh candidate"
            )
            self.git(
                "commit", "--allow-empty", "-m",
                f"chore(season): retry the Week {nxt} release with a fresh candidate",
            )  # fmt: skip
            self.push_clean()
            self.summary["retried_with_fresh_candidate"] = True
            candidate = self.prepare(manifest, nxt, as_of, final=final)
            state = self.preview_candidate_state(
                candidate["release_id"], candidate["run_manifest_sha256"]
            )
            if state == "collision":
                raise StopRunError(
                    "the retried candidate also collides with an existing Preview "
                    "release; resolve manually"
                )
        release_id, sha = candidate["release_id"], candidate["projection_sha256"]
        run_manifest = candidate["run_manifest"]
        preview_active = self.active_release("preview")
        if state != "verified":
            # An active Preview already on the upcoming week (an earlier run
            # whose Production release failed) is a same-week republish.
            if parity_mode == "close-week" and self.preview_active_week() == nxt:
                parity_mode = "market-refresh"
            corrections: list[Any] = []
            if parity_mode == "close-week":
                for week in self.accept_cutoff_corrections:
                    corrections += ["--accept-cutoff-correction", week]
                if self.accept_cutoff_corrections:
                    self.summary["accepted_cutoff_corrections"] = list(
                        self.accept_cutoff_corrections
                    )
            elif previous_manifest is not None:
                # Lets parity accept moved kickoff times when the schedule pin moved.
                corrections += ["--previous-manifest", previous_manifest]
            self.step(
                "check release parity",
                self.py(
                    "scripts/pipeline/check_release_parity.py",
                    "--candidate-dir", Path(candidate["candidate_dir"]),
                    "--mode", parity_mode, "--completed-week", done,
                    # A final close has no later week: the final week itself
                    # (already predicted in full) is the week parity must see.
                    "--upcoming-week", done if final else nxt,
                    "--report", self.receipts() / "parity.json",
                    *corrections,
                ),
                "preview",
            )  # fmt: skip
            self.step(
                "release preview",
                self.release_args("preview", preview_active, run_manifest, sha),
                "preview",
            )
        if self.skip_production:
            raise SkipRunError(
                "skip_production set; Preview released, Production untouched"
            )
        self.step(
            "release production",
            self.release_args("production", production_active, run_manifest, sha),
            "production",
        )
        self.probe_health(release_id, done if final else nxt)

    def prepare(
        self, manifest: Path, nxt: int, as_of: datetime, *, final: bool = False
    ) -> dict[str, str]:
        self.step(
            "prepare candidate",
            self.py(
                "scripts/pipeline/run_season.py", "prepare",
                "--model-manifest", MODEL_MANIFEST,
                "--revision-manifest", manifest,
                "--through-week", nxt - 1,
                *([] if final else ["--next-week", nxt]),
                "--as-of", iso_z(as_of), "--output", SEASON_OUTPUT,
                "--environment", "preview",
            ),
            "preview",
            timeout=2400,
        )  # fmt: skip
        candidate = self.read_candidate()
        self.summary["candidate"] = candidate
        return candidate

    def release_args(
        self, environment: str, expected: str | None, run_manifest: str, sha: str
    ) -> list[str]:
        previous = (
            ["--expected-previous-release-id", expected] if expected else ["--initial"]
        )
        return self.py(
            "scripts/pipeline/run_season.py", "release",
            "--environment", environment, *previous,
            "--run-manifest", run_manifest, "--projection-payload-sha256", sha,
        )  # fmt: skip

    def read_candidate(self) -> dict[str, str]:
        root = self.root / SEASON_OUTPUT
        manifests = sorted(
            root.glob("*/run-manifest.json"), key=lambda p: p.stat().st_mtime
        )
        if not manifests:
            raise StopRunError("prepare produced no run manifest")
        path = manifests[-1]
        data = json.loads(path.read_text())
        ref = data["output_refs"]["serving_projections"]
        (self.receipts() / "run-manifest.json").write_text(path.read_text())
        return {
            "release_id": data["release_id"],
            "projection_sha256": ref["sha256"],
            "run_manifest": str(path),
            "run_manifest_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "candidate_dir": str(Path(ref["uri"]).parent),
        }

    def probe_health(self, release_id: str, week: int) -> None:
        deadline = self.deps.now() + timedelta(seconds=HEALTH_TIMEOUT_S)
        while self.deps.now() < deadline:
            body = self.deps.health() or {}
            active = body.get("activeRelease") or {}
            if str(active.get("releaseId", "")).endswith(release_id):
                self.summary["live_health"] = {
                    "release_id": active.get("releaseId"),
                    "week": active.get("week"),
                    "coverage": body.get("coverage"),
                }
                if active.get("week") != week:
                    raise StopRunError(
                        "live health reports the release at an unexpected week"
                    )
                return
            self.deps.sleep(HEALTH_POLL_S)
        raise StopRunError("live health did not report the new release in time")

    # -- receipts
    def write_receipt(self) -> None:
        try:
            out = self.receipts()
            (out / "summary.json").write_text(
                json.dumps(self.summary, indent=2, sort_keys=True, default=str) + "\n"
            )
            lines = [f"## Weekly season update ({self.mode})", ""]
            lines.append(f"Result: `{self.summary.get('result', 'unknown')}`")
            for key in (
                "active_week",
                "decision",
                "commit",
                "candidate",
                "live_health",
            ):
                if key in self.summary:
                    lines.append(
                        f"- {key}: `{json.dumps(self.summary[key], default=str)}`"
                    )
            (out / "summary.md").write_text("\n".join(lines) + "\n")
        except OSError as exc:  # receipts must never mask the real result
            print(f"could not write receipt: {exc}", file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode", choices=("close-week", "market-refresh", "plan-only"), required=True
    )
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--skip-production", action="store_true")
    parser.add_argument(
        "--accept-cutoff-correction",
        type=int,
        action="append",
        default=[],
        metavar="WEEK",
        help="close-week only, one run: accept WEEK's corrected pregame cutoff",
    )
    args = parser.parse_args(argv)
    if args.accept_cutoff_correction and args.mode != "close-week":
        parser.error("--accept-cutoff-correction applies to close-week only")
    secrets = {
        k: os.environ[k]
        for k in (*REQUIRED_SECRETS, "THE_ODDS_API_KEY")
        if os.environ.get(k)
    }
    controller = Controller(
        mode=args.mode,
        force=args.force,
        skip_production=args.skip_production,
        accept_cutoff_corrections=tuple(args.accept_cutoff_correction),
        secrets=secrets,
        deps=default_deps(secrets),
        base_env=dict(os.environ),
    )
    return controller.run()


if __name__ == "__main__":
    raise SystemExit(main())
