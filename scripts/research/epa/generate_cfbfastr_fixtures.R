# Generate cfbfastR reference fixtures for the Python EP/EPA port.
#
# Usage, from the repository root, offline:
#   R_LIBS_USER=<cfbfastR library> Rscript scripts/research/epa/generate_cfbfastr_fixtures.R
#
# Inputs (committed, written by prepare_cfbfastr_fixture_inputs.py):
#   tests/fixtures/epa/ep_model_layer_input.csv
#   tests/fixtures/epa/epa_sequences_input.csv
#   tests/fixtures/epa/epa_clock_recovered_input.csv
# Outputs:
#   tests/fixtures/epa/ep_model_layer.csv
#   tests/fixtures/epa/epa_sequences_expected.csv
#   tests/fixtures/epa/epa_clock_recovered_expected.csv
#   tests/fixtures/epa/session_info.txt
#
# Lab mode, `Rscript ... --week N` or `Rscript ... --postseason`: reads
# epa_sequences_input.csv and receipt.json from
# $CFB_LAB_LOCAL_ROOT/output/epa-r-reference/2021-weekN/ or 2021-postseason/
# (written by prepare_cfbfastr_fixture_inputs.py with the same flag), runs only layer 2
# and writes epa_sequences_expected.csv and session_info.txt there, adding their
# SHA-256s to receipt.json. Create-once: refuses if either output exists.
# Outputs are written under .tmp names and renamed only after every game ran.
# A trailing `--fumble-rule` after `--week N` uses the <season>-weekN-fumble-rule/
# directory instead (2026 input with the fumble coverage rule applied).
#
# Reference: cfbfastR 3.1.0 installed with R CMD INSTALL from source commit
# cd679d3112226460ea29214e96fef4714d3b478e. The EP and FG boosters are the
# repository copies pinned in conf/research/epa/cfbfastr_ep_model.json; their
# SHA-256s are checked before use and cfbfastR is never allowed to download a
# model (.cfb_model() / load_ep_model() are not called). The EP class
# permutation is derived from the pin's class_order, pre-seeded into cfbfastR's
# model environment in place of the bundle MANIFEST.json (which cfbfastR would
# otherwise fetch), and asserted to be c(7, 3, 4, 6, 2, 5, 1).
#
# Layer 1 (ep_model_layer.csv): each state is scored with
# cfbfastR:::.ep_predict(); features TimeSecsRem = seconds_left_in_half,
# yards_to_goal, distance, down (one-hot down_1..down_4 inside cfbfastR),
# pos_score_diff_start = pos_score_diff. ep = sum(prob * c(0, 3, -3, -2, -7, 2, 7))
# in cfbfastR's class order No_Score, FG, Opp_FG, Opp_Safety, Opp_TD, Safety, TD.
#
# Layer 2 (epa_sequences_expected.csv): the byplay_v2 rows of three 2021 games,
# joined one-to-one to Silver plays, run through the engine stages of
# cfbfastR:::.run_epa_wpa() (clean_text = TRUE, the CFBD path) from
# .pbp_ensure_play_order() through .pbp_create_epa(), stopping before
# .pbp_add_vegas_wp(). Games:
#   401310699  New Mexico State at San Diego State. The provider-id collision
#              game: drive 5 play 6 carries two provider plays, -217 and -218,
#              and the game uses negative provider play and drive ids.
#   401331241  The smallest 2021 game whose clocks are missing (138 v2 rows).
#              No 2021 game has only some clocks missing: all 38 null-clock
#              games are null on every row, so this one is null throughout.
#   401309648  South Alabama at Coastal Carolina: overtime (period 5) and six
#              v2 turnovers.
# epa_clock_recovered_expected.csv is layer 2 on game 401331241 alone, with
# its clocks recovered from the raw capture (see the Python script).
#
# Input mapping, Silver plays column -> cfbfastR raw frame column (the frame
# cfbd_pbp_data_v2() hands to .run_epa_wpa_by_game() after clean_names(), the
# drive join, its renames and .cfbd_to_epa_input()):
#   play_id -> id_play (character); game_id -> game_id (integer);
#   drive_id -> drive_id (numeric, as cfbd_pbp_data_v2 does);
#   offense -> offense_play; defense -> defense_play; yardline -> yard_line;
#   week -> wk; season -> season; drive_number, play_number,
#   offense_conference, defense_conference, home, away, offense_score,
#   defense_score, period, clock_minutes, clock_seconds, offense_timeouts,
#   defense_timeouts, yards_to_goal, down, distance, scoring, yards_gained,
#   play_type, play_text, ppa, wallclock keep their names (CFBD /plays camelCase
#   after janitor::clean_names() equals the Silver names).
# Substitutes, none of which any stage up to .pbp_create_epa() reads to compute
# EP or EPA (checked in the cd679d31 source):
#   - CFBD /drives fields (drive_start_yards_to_goal, drive_end_yards_to_goal,
#     drive_yards, drive_result, drive_pts, orig_drive_number) are NA. The
#     engine only passes them through; the Silver drives mirror is a derived
#     per-team table, not the /drives response, so it is not substituted.
#   - Betting fields (spread, formatted_spread, over_under) are NA; only the
#     WP stages after .pbp_create_epa() read them.
#   - Team identity (home_team_id, away_team_id, *_abbreviation,
#     offense_play_id, defense_play_id) is NA, the branch cfbd_pbp_data_v2()
#     takes when /games has no ids; it feeds attribution and player ids only.
#   - roster and participants are NULL (player-id stages become no-ops).
# cfbd_pbp_data_v2()'s .goal_to_go_distance() rewrite runs before the engine.
# Rows fed are only the byplay_v2 rows: Silver plays rows absent from v2
# (Timeout, End Period, Uncategorized, placeholder) are not fed, although the
# CFBD API response cfbfastR normally sees would contain them.

suppressPackageStartupMessages({
  library(cfbfastR)
  library(xgboost)
  library(data.table)
})

CFBFASTR_COMMIT <- "cd679d3112226460ea29214e96fef4714d3b478e"
SEASON <- 2021  # default; `--season N` overrides (lab mode only)
EP_SHA256 <- "44516f5618363c1d3d935eec74784a46f22010a2b0fde95e4cf2c2b6ed51da6e"
FG_SHA256 <- "0da7e487cbda215447c88c8997e9e3872ad18033ba4115f735b40b4e946ff0a8"
EP_PERMUTATION <- c(7L, 3L, 4L, 6L, 2L, 5L, 1L)
EP_WEIGHTS <- c(0, 3, -3, -2, -7, 2, 7)
EP_CLASSES <- c("No_Score", "FG", "Opp_FG", "Opp_Safety", "Opp_TD", "Safety", "TD")
FIXTURES <- "tests/fixtures/epa"

usage <- "Usage: generate_cfbfastr_fixtures.R [--season N] [--week N [--fumble-rule] | --postseason]"
args <- commandArgs(trailingOnly = TRUE)
if (length(args) >= 2 && args[[1]] == "--season") {
  if (!grepl("^[0-9]{4}$", args[[2]])) stop(usage)
  SEASON <- as.integer(args[[2]])
  args <- args[-(1:2)]
}
SUFFIX <- ""
if (length(args) == 3 && args[[1]] == "--week" && args[[3]] == "--fumble-rule") {
  SUFFIX <- "-fumble-rule"
  args <- args[1:2]
}
LAB <- NULL  # lab-mode directory label: "weekN" or "postseason"
if (length(args)) {
  if (identical(args, "--postseason")) {
    LAB <- "postseason"
  } else if (length(args) == 2 && args[[1]] == "--week" && grepl("^[0-9]+$", args[[2]])) {
    LAB <- sprintf("week%d", as.integer(args[[2]]))
  } else {
    stop(usage)
  }
  lab_root <- Sys.getenv("CFB_LAB_LOCAL_ROOT")
  if (!nzchar(lab_root)) stop("Set CFB_LAB_LOCAL_ROOT to the local lab root.")
  FIXTURES <- file.path(path.expand(lab_root), "output/epa-r-reference",
                        sprintf("%d-%s%s", SEASON, LAB, SUFFIX))
  existing <- file.exists(file.path(FIXTURES, c("epa_sequences_expected.csv", "session_info.txt")))
  if (any(existing)) stop(sprintf("Refusing to overwrite existing outputs in %s", FIXTURES))
} else if (SEASON != 2021) {
  stop("--season other than 2021 requires lab mode (--week N or --postseason); the committed fixtures are 2021.")
}

if (!file.exists("conf/research/epa/cfbfastr_ep_model.json")) {
  stop("Run from the repository root.")
}
if (packageVersion("cfbfastR") != "3.1.0") stop("cfbfastR 3.1.0 is required.")

sha256 <- function(path) {
  out <- system2("shasum", c("-a", "256", shQuote(path)), stdout = TRUE)
  sub(" .*$", "", out[[1]])
}
load_pinned_booster <- function(path, expected) {
  actual <- sha256(path)
  if (!identical(actual, expected)) {
    stop(sprintf("SHA-256 mismatch for %s: %s != %s", path, actual, expected))
  }
  xgboost::xgb.load(path)
}
ep_model <- load_pinned_booster("src/cks_picks_cfb/epa/models/ep_model.ubj", EP_SHA256)
fg_model <- load_pinned_booster("src/cks_picks_cfb/epa/models/fg_model.ubj", FG_SHA256)

pin <- jsonlite::fromJSON("conf/research/epa/cfbfastr_ep_model.json")
permutation <- match(EP_CLASSES, pin$ep_model$class_order)
assign(
  "manifest",
  list(ep_class_contract = list(permutation_to_cfbfastR_lev_1based = as.list(permutation))),
  envir = cfbfastR:::.cfb_model_env
)
if (!identical(cfbfastR:::.ep_class_permutation(), EP_PERMUTATION)) {
  stop("EP class permutation is not c(7, 3, 4, 6, 2, 5, 1).")
}
if (!identical(cfbfastR:::.EP_LEV, EP_CLASSES)) stop("Unexpected cfbfastR EP class order.")

# Every number is written at 17 significant digits; NA is an empty field.
format_column <- function(x) {
  if (is.factor(x)) x <- as.character(x)
  if (is.numeric(x)) {
    out <- sprintf("%.17g", x)
  } else {
    out <- as.character(x)
  }
  out[is.na(x)] <- NA_character_
  out
}
# Outputs go to <name>.tmp and are renamed by publish_outputs() at the end.
tmp_path <- function(name) file.path(FIXTURES, paste0(name, ".tmp"))
write_fixture <- function(frame, name) {
  frame <- as.data.frame(lapply(frame, format_column), stringsAsFactors = FALSE)
  data.table::fwrite(frame, tmp_path(name), na = "", eol = "\n")
}
publish_outputs <- function(names) {
  for (name in names) {
    if (!file.rename(tmp_path(name), file.path(FIXTURES, name))) stop("Rename failed: ", name)
  }
}
read_fixture <- function(name, character_columns) {
  utils::read.csv(
    file.path(FIXTURES, name),
    colClasses = stats::setNames(rep("character", length(character_columns)), character_columns),
    na.strings = "", stringsAsFactors = FALSE
  )
}

# Layer 1: the EP model on synthetic and sampled states (default mode only).
if (is.null(LAB)) {
  states <- read_fixture("ep_model_layer_input.csv", c("source", "game_id", "source_play_id"))
  probs <- cfbfastR:::.ep_predict(ep_model, data.frame(
    TimeSecsRem = states$seconds_left_in_half,
    yards_to_goal = states$yards_to_goal,
    distance = states$distance,
    down = states$down,
    pos_score_diff_start = states$pos_score_diff
  ))
  model_layer <- data.frame(
    states,
    p_td = probs$TD, p_opp_td = probs$Opp_TD, p_fg = probs$FG, p_opp_fg = probs$Opp_FG,
    p_safety = probs$Safety, p_opp_safety = probs$Opp_Safety, p_no_score = probs$No_Score,
    ep = apply(as.matrix(probs[EP_CLASSES]), 1, function(row) sum(row * EP_WEIGHTS))
  )
  write_fixture(model_layer, "ep_model_layer.csv")
} else {
  receipt <- jsonlite::fromJSON(file.path(FIXTURES, "receipt.json"))
  input_sha <- sha256(file.path(FIXTURES, "epa_sequences_input.csv"))
  if (!identical(input_sha, receipt[["epa_sequences_input.csv"]]$sha256)) {
    stop("epa_sequences_input.csv does not match its receipt.json SHA-256.")
  }
}

# Layer 2: full sequences through cfbfastR's EPA path.
# The cfbfastR raw frame for one sequence input CSV.
raw_frame <- function(input_name) {
  plays <- read_fixture(
    input_name,
    c("source_play_id", "play_id", "drive_id", "play_type", "play_text", "wallclock")
  )
  plays$game_id <- as.integer(plays$game_id)
  raw <- data.frame(
    id_play = plays$play_id,
    game_id = plays$game_id,
    drive_id = as.numeric(plays$drive_id),
    drive_number = plays$drive_number,
    play_number = plays$play_number,
    offense_play = plays$offense,
    offense_conference = plays$offense_conference,
    defense_play = plays$defense,
    defense_conference = plays$defense_conference,
    home = plays$home,
    away = plays$away,
    offense_score = plays$offense_score,
    defense_score = plays$defense_score,
    period = plays$period,
    clock_minutes = plays$clock_minutes,
    clock_seconds = plays$clock_seconds,
    offense_timeouts = plays$offense_timeouts,
    defense_timeouts = plays$defense_timeouts,
    yard_line = plays$yardline,
    yards_to_goal = plays$yards_to_goal,
    down = plays$down,
    distance = plays$distance,
    yards_gained = plays$yards_gained,
    scoring = as.logical(plays$scoring),
    play_type = plays$play_type,
    play_text = plays$play_text,
    ppa = plays$ppa,
    wallclock = plays$wallclock,
    spread = NA_real_,
    formatted_spread = NA_character_,
    over_under = NA_real_,
    drive_start_yards_to_goal = NA_real_,
    drive_end_yards_to_goal = NA_real_,
    drive_yards = NA_real_,
    drive_result = NA_character_,
    drive_pts = NA_real_,
    orig_drive_number = NA_real_,
    season = SEASON,
    wk = plays$week,
    home_team_id = NA_character_,
    away_team_id = NA_character_,
    home_team_abbreviation = NA_character_,
    away_team_abbreviation = NA_character_,
    offense_play_id = NA_character_,
    defense_play_id = NA_character_,
    stringsAsFactors = FALSE
  )
  raw$distance <- cfbfastR:::.goal_to_go_distance(raw$distance, raw$down, raw$yards_to_goal)
  raw
}

# The .run_epa_wpa() chain (clean_text = TRUE), stopped after .pbp_create_epa().
# Returns the frame entering .pbp_create_epa() and its output.
run_epa_stages <- function(df) {
  ns <- asNamespace("cfbfastR")
  df <- ns$clean_play_text(df)
  df <- ns$.pbp_ensure_play_order(df)
  prepared <- df |>
    ns$penalty_detection() |>
    ns$.penalty_enforcement() |>
    ns$.pbp_add_play_counts() |>
    ns$.pbp_clean_pbp_dat(season = SEASON) |>
    ns$.pbp_clean_drive_dat() |>
    ns$add_yardage(season = SEASON) |>
    ns$.pbp_add_air_yards_cols() |>
    ns$add_player_cols() |>
    ns$.pbp_add_pass_direction_cols() |>
    ns$.pbp_join_participants(participants = NULL) |>
    ns$.pbp_add_attribution_cols() |>
    ns$.pbp_attach_player_ids(roster = NULL) |>
    ns$.pbp_prep_epa_df_after(season = SEASON)
  scored <- ns$.pbp_create_epa(prepared, ep_model = ep_model, fg_model = fg_model, season = SEASON)
  list(prepared = as.data.frame(prepared), scored = as.data.frame(scored))
}

AFTER_STATE <- c("new_TimeSecsRem", "new_down", "new_distance", "new_yardline",
                 "new_pos_score_diff_start")
FLAGS <- c("turnover", "turnover_vec", "downs_turnover", "change_of_pos_team",
           "end_of_half", "scoring_play", "kickoff_play", "kickoff_tb", "punt")
# Scores every game of one sequence input CSV; stops if cfbfastR drops a row.
sequence_expected <- function(input_name) {
  raw <- raw_frame(input_name)
  expected <- do.call(rbind, lapply(sort(unique(raw$game_id)), function(gid) {
    game <- raw[raw$game_id == gid, , drop = FALSE]
    out <- tryCatch(run_epa_stages(game), error = function(e) {
      stop(sprintf("cfbfastR failed on game %s: %s", gid, conditionMessage(e)), call. = FALSE)
    })
    prepared <- out$prepared
    scored <- out$scored
    if (anyDuplicated(scored$id_play) || anyDuplicated(prepared$id_play)) {
      stop(sprintf("Duplicate id_play in game %s", gid))
    }
    after <- prepared[match(scored$id_play, prepared$id_play), AFTER_STATE]
    before_eligible <- (as.numeric(scored$down) > 0 & scored$period <= 4) %in% TRUE
    data.frame(
      game_id = as.character(scored$game_id),
      source_play_id = scored$id_play,
      play_order = scored$play_order,
      period = scored$period,
      input_play_type = game$play_type[match(scored$id_play, game$id_play)],
      play_type = scored$play_type,
      TimeSecsRem = scored$TimeSecsRem,
      down = as.numeric(scored$down),
      distance = scored$distance,
      yards_to_goal = scored$yards_to_goal,
      pos_score_diff_start = scored$pos_score_diff_start,
      after,
      TimeSecsRem_end = scored$TimeSecsRem_end,
      down_end = as.numeric(as.character(scored$down_end)),
      distance_end = scored$distance_end,
      yards_to_goal_end = scored$yards_to_goal_end,
      pos_score_diff_start_end = scored$pos_score_diff_start_end,
      scored[FLAGS],
      epa_before_eligible = before_eligible,
      epa_after_eligible = before_eligible & (as.numeric(after$new_down) > 0) %in% TRUE,
      TD_before = scored$TD_before,
      Opp_TD_before = scored$Opp_TD_before,
      FG_before = scored$FG_before,
      Opp_FG_before = scored$Opp_FG_before,
      Safety_before = scored$Safety_before,
      Opp_Safety_before = scored$Opp_Safety_before,
      No_Score_before = scored$No_Score_before,
      fg_make_prob = scored$fg_make_prob,
      ep_before = scored$ep_before,
      ep_after = scored$ep_after,
      EPA = scored$EPA,
      epa_missing = is.na(scored$EPA),
      stringsAsFactors = FALSE
    )
  }))
  missing_rows <- setdiff(paste(raw$game_id, raw$id_play), paste(expected$game_id, expected$source_play_id))
  if (length(missing_rows)) {
    stop(sprintf("cfbfastR dropped %d input rows: %s", length(missing_rows),
                 paste(utils::head(missing_rows), collapse = ", ")))
  }
  expected
}
expected <- sequence_expected("epa_sequences_input.csv")
write_fixture(expected, "epa_sequences_expected.csv")
if (is.null(LAB)) {
  write_fixture(sequence_expected("epa_clock_recovered_input.csv"),
                "epa_clock_recovered_expected.csv")
}

session_lines <- c(
  sprintf("generated_utc: %s", format(Sys.time(), "%Y-%m-%dT%H:%M:%SZ", tz = "UTC")),
  sprintf("R.version.string: %s", R.version.string),
  sprintf("cfbfastR: %s (source commit %s)", packageVersion("cfbfastR"), CFBFASTR_COMMIT),
  sprintf("xgboost: %s", packageVersion("xgboost")),
  sprintf("library_paths: %s", paste(.libPaths(), collapse = ":")),
  sprintf("ep_model.ubj sha256: %s", EP_SHA256),
  sprintf("fg_model.ubj sha256: %s", FG_SHA256),
  sprintf("ep_class_permutation: %s", paste(EP_PERMUTATION, collapse = ",")),
  "",
  utils::capture.output(print(utils::sessionInfo()))
)
writeLines(sub("[[:space:]]+$", "", session_lines), tmp_path("session_info.txt"))

outputs <- c(
  if (is.null(LAB)) c("ep_model_layer.csv", "epa_clock_recovered_expected.csv"),
  "epa_sequences_expected.csv", "session_info.txt"
)
publish_outputs(outputs)
if (!is.null(LAB)) {
  receipt$cfbfastR_commit <- CFBFASTR_COMMIT
  receipt$ep_model.ubj <- list(sha256 = EP_SHA256)
  receipt$fg_model.ubj <- list(sha256 = FG_SHA256)
  receipt$epa_sequences_expected.csv <- list(
    rows = nrow(expected), sha256 = sha256(file.path(FIXTURES, "epa_sequences_expected.csv"))
  )
  receipt$session_info.txt <- list(sha256 = sha256(file.path(FIXTURES, "session_info.txt")))
  jsonlite::write_json(receipt, tmp_path("receipt.json"), auto_unbox = TRUE, pretty = TRUE)
  publish_outputs("receipt.json")
}
