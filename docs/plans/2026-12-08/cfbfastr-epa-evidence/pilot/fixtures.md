# EPA pilot, 2021 fixtures

_small sample: descriptive only_

Games: 3. Plays: 485. Hard checks passed: **True**.

## Hard checks

| Check | Passed |
|---|---|
| companion_keys | True |
| identity | True |
| ppa_exact | True |
| r_parity | True |

Identity: v2-only rows 1 (expected 1); differing cells outside the collided sequence: {}.

## Coverage counts

all plays (485)

| Category | Plays |
|---|---|
| both | 385 |
| ppa_only | 1 |
| epa_only | 90 |
| neither | 9 |

| EPA missing reason | both | ppa_only | epa_only | neither |
|---|---|---|---|---|
| none | 385 | 0 | 90 | 0 |
| not_a_play | 0 | 1 | 0 | 5 |
| overtime | 0 | 0 | 0 | 4 |

| PPA missing reason | both | ppa_only | epa_only | neither |
|---|---|---|---|---|
| none | 385 | 1 | 0 | 0 |
| provider_missing_ppa | 0 | 0 | 90 | 9 |

eligible plays (357)

| Category | Plays |
|---|---|
| both | 357 |
| ppa_only | 0 |
| epa_only | 0 |
| neither | 0 |

| EPA missing reason | both | ppa_only | epa_only | neither |
|---|---|---|---|---|
| none | 357 | 0 | 0 | 0 |

| PPA missing reason | both | ppa_only | epa_only | neither |
|---|---|---|---|---|
| none | 357 | 0 | 0 | 0 |

## Disagreement (EPA minus PPA, eligible plays with both)

| Group | n | mean | median | p5 | p95 | mean_abs |
|---|---|---|---|---|---|---|
| overall | 357 | -0.1516 | -0.0926 | -1.2179 | 0.7601 | 0.4441 |
| down: 1 | 160 | -0.0511 | -0.0028 | -0.6152 | 0.6071 | 0.3351 |
| down: 2 | 113 | -0.1030 | -0.0993 | -0.8565 | 0.6295 | 0.3625 |
| down: 3 | 72 | -0.4305 | -0.4646 | -1.4641 | 0.8486 | 0.7069 |
| down: 4 | 12 | -0.2758 | -0.0913 | -2.1246 | 1.1599 | 1.0913 |
| distance_bucket: 1-3 | 52 | -0.2404 | -0.1201 | -1.7071 | 1.0220 | 0.6664 |
| distance_bucket: 4-6 | 47 | -0.1789 | -0.1142 | -1.2809 | 0.7174 | 0.4338 |
| distance_bucket: 7-10 | 221 | -0.1007 | -0.0409 | -0.9119 | 0.5914 | 0.3630 |
| distance_bucket: 11+ | 37 | -0.2962 | -0.4179 | -1.3909 | 1.2003 | 0.6300 |
| field_position: Opponent | 41 | -0.0411 | -0.0020 | -0.9024 | 0.7191 | 0.3218 |
| field_position: Own | 24 | -0.2203 | -0.0775 | -1.7140 | 0.6818 | 0.5252 |
| field_position: Own Red Zone | 1 | -0.3437 | -0.3437 | -0.3437 | -0.3437 | 0.3437 |
| field_position: Red Zone | 16 | -0.2124 | -0.2056 | -1.3035 | 0.6910 | 0.5016 |
| field_position: unknown | 275 | -0.1578 | -0.1251 | -1.1564 | 0.7952 | 0.4523 |
| clock_bucket: Q1 >=10 | 39 | -0.1314 | -0.0357 | -1.0504 | 0.4511 | 0.3721 |
| clock_bucket: Q1 5-10 | 28 | 0.0198 | 0.0749 | -0.9084 | 1.1229 | 0.4291 |
| clock_bucket: Q1 2-5 | 11 | -0.0945 | -0.2598 | -0.7094 | 0.6604 | 0.5124 |
| clock_bucket: Q1 <2 | 11 | -0.2941 | -0.1537 | -1.1702 | 0.5178 | 0.5385 |
| clock_bucket: Q2 >=10 | 43 | -0.0846 | -0.1688 | -0.9464 | 0.7894 | 0.4348 |
| clock_bucket: Q2 5-10 | 28 | -0.1117 | -0.0881 | -0.7271 | 0.4723 | 0.2985 |
| clock_bucket: Q2 2-5 | 20 | -0.0718 | -0.0304 | -0.9052 | 0.5484 | 0.3297 |
| clock_bucket: Q2 <2 | 15 | 0.0182 | -0.1243 | -0.9839 | 1.2682 | 0.5908 |
| clock_bucket: Q3 >=10 | 45 | -0.1629 | -0.0558 | -1.3113 | 0.9722 | 0.4705 |
| clock_bucket: Q3 5-10 | 23 | -0.2316 | -0.0315 | -1.3972 | 0.3636 | 0.3915 |
| clock_bucket: Q3 2-5 | 18 | -0.2086 | -0.1844 | -0.8692 | 0.3652 | 0.3801 |
| clock_bucket: Q3 <2 | 11 | -0.7039 | -0.1893 | -3.1729 | 0.1873 | 0.7773 |
| clock_bucket: Q4 >=10 | 26 | -0.1113 | -0.0205 | -1.1070 | 0.8936 | 0.4503 |
| clock_bucket: Q4 5-10 | 15 | -0.4586 | -0.3442 | -1.8444 | 0.3835 | 0.5846 |
| clock_bucket: Q4 2-5 | 17 | -0.2395 | -0.1657 | -0.9769 | 0.6432 | 0.4723 |
| clock_bucket: Q4 <2 | 7 | 0.0931 | 0.3399 | -1.0135 | 0.7729 | 0.5561 |
| turnover_type: interception | 10 | -0.8482 | -0.2364 | -3.3048 | 0.6676 | 1.1595 |
| turnover_type: fumble | 3 | -1.8652 | -0.6216 | -4.2290 | -0.3720 | 1.8652 |
| turnover_type: turnover_on_downs | 4 | -1.9165 | -1.9780 | -2.2471 | -1.4998 | 1.9165 |
| turnover_type: none | 340 | -0.0952 | -0.0640 | -0.9251 | 0.7537 | 0.3932 |

## Largest disagreements (top 25 by |EPA - PPA|)

| # | Game | Play ID | EPA-PPA | Before | After | EP before | EP after | EPA | After rule | Next play | Type | PPA | Text |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 401309648 | 401309648103986001 | -4.6298 | TimeSecsRem=999.0, down=1.0, distance=10.0, yards_to_goal=83.0, pos_score_diff_start=-3.0 | new_TimeSecsRem=989.0, new_down=1.0, new_distance=10.0, new_yardline=19.0, new_pos_score_diff_start=3.0 | 0.3944 | -4.7002 | -5.0946 | model_after_state_sign_flipped |  | Fumble Recovery (Opponent) | -0.4648 | Braydon Bennett run for no gain to the CCaro 19 Braydon Bennett fumbled, recovered by SAlab Wy'Kevious Thomas |
| 2 | 401310699 | -289 | -4.6048 | TimeSecsRem=1723.0, down=1.0, distance=10.0, yards_to_goal=75.0, pos_score_diff_start=3.0 | new_TimeSecsRem=1723.0, new_down=1.0, new_distance=10.0, new_yardline=21.0, new_pos_score_diff_start=-3.0 | 1.0296 | -4.4975 | -5.5270 | model_after_state_sign_flipped |  | Pass Interception Return | -0.9222 | Jonah Johnson pass intercepted by Michael Shawcroft RETURNED from NMSt27 for 6 yards. |
| 3 | 401309648 | 401309648104917205 | -2.2931 | TimeSecsRem=507.0, down=4.0, distance=3.0, yards_to_goal=54.0, pos_score_diff_start=-1.0 | new_TimeSecsRem=380.0, new_down=1.0, new_distance=10.0, new_yardline=39.0, new_pos_score_diff_start=1.0 | -0.2261 | -3.1376 | -2.9115 | downs_turnover_next_play | 401309648104937901 | Sack | -0.6185 | Jake Bentley sacked by Josaiah Stewart for a loss of 7 yards to the SAlab 39 |
| 4 | 401310699 | -377 | -2.1246 | TimeSecsRem=180.0, down=3.0, distance=30.0, yards_to_goal=50.0, pos_score_diff_start=-18.0 | new_TimeSecsRem=0.0, new_down=4.0, new_distance=100.0, new_yardline=100.0, new_pos_score_diff_start=-18.0 | 0.3264 | 0.0000 | -0.3264 | half_end |  | Pass Reception | 1.7982 | Jonah Johnson pass to Alex Escobar to SDSU31 for 19 yards |
| 5 | 401331241 | 401331241103948501 | -1.9868 | TimeSecsRem=1214.0, down=4.0, distance=1.0, yards_to_goal=44.0, pos_score_diff_start=-21.0 | new_TimeSecsRem=1205.0, new_down=1.0, new_distance=10.0, new_yardline=56.0, new_pos_score_diff_start=21.0 | -0.3446 | -3.9934 | -3.6488 | downs_turnover_next_play | 401331241103949401 | Rush | -1.6621 | Josh Williams run for no gain to the KanSt 44 |
| 6 | 401310699 | -298 | -1.9692 | TimeSecsRem=1500.0, down=4.0, distance=2.0, yards_to_goal=73.0, pos_score_diff_start=3.0 | new_TimeSecsRem=1489.0, new_down=1.0, new_distance=10.0, new_yardline=27.0, new_pos_score_diff_start=3.0 | -1.3973 | -3.3164 | -1.9191 | downs_turnover_next_play | -299 | Fumble Recovery (Own) | 0.0501 | Josh Carlson punts 36 yards to SDSU37, Out of Bounds. Dezjhon Malone FUMBLES, ball out of bounds at SDSU35 |
| 7 | 401331241 | 401331241103994001 | -1.7160 | TimeSecsRem=959.0, down=2.0, distance=6.0, yards_to_goal=50.0, pos_score_diff_start=-21.0 | new_TimeSecsRem=941.0, new_down=1.0, new_distance=10.0, new_yardline=55.0, new_pos_score_diff_start=21.0 | 0.3651 | -4.0082 | -4.3733 | model_after_state_sign_flipped |  | Pass Interception Return | -2.6573 | Jontre Kirklin pass intercepted Ross Elder return for 32 yds to the KanSt 45 |
| 8 | 401331241 | 401331241102999401 | -1.7027 | TimeSecsRem=5.0, down=1.0, distance=15.0, yards_to_goal=60.0, pos_score_diff_start=14.0 | new_TimeSecsRem=0.0, new_down=1.0, new_distance=10.0, new_yardline=36.0, new_pos_score_diff_start=14.0 | 0.3719 | 1.1636 | 0.7917 | model_after_state |  | Pass Reception | 2.4944 | Skylar Thompson pass complete to Eric Hommel for 24 yds to the LSU 36 for a 1ST down |
| 9 | 401310699 | -351 | -1.6521 | TimeSecsRem=506.0, down=3.0, distance=5.0, yards_to_goal=84.0, pos_score_diff_start=18.0 | new_TimeSecsRem=468.0, new_down=4.0, new_distance=7.0, new_yardline=86.0, new_pos_score_diff_start=18.0 | 0.2111 | -1.6611 | -1.8722 | model_after_state |  | Rush | -0.2201 | Chance Bell rush to SDSU14 for -2 yards |
| 10 | 401331241 | 401331241102899801 | -1.6316 | TimeSecsRem=601.0, down=3.0, distance=10.0, yards_to_goal=91.0, pos_score_diff_start=-14.0 | new_TimeSecsRem=560.0, new_down=1.0, new_distance=10.0, new_yardline=43.0, new_pos_score_diff_start=14.0 | -2.3176 | -3.6476 | -1.3300 | model_after_state_sign_flipped |  | Pass Interception Return | 0.3016 | Jontre Kirklin pass intercepted Russ Yeast return for no gain to the LSU 43 |
| 11 | 401310699 | -194 | -1.4926 | TimeSecsRem=1640.0, down=3.0, distance=3.0, yards_to_goal=59.0, pos_score_diff_start=0.0 | new_TimeSecsRem=1621.0, new_down=4.0, new_distance=13.0, new_yardline=69.0, new_pos_score_diff_start=0.0 | 1.2018 | -1.6884 | -2.8901 | model_after_state |  | Sack | -1.3975 | Jordon Brookshire sacked at SDSU31 for -10 yards |
| 12 | 401309648 | 401309648104855007 | 1.4792 | TimeSecsRem=889.0, down=2.0, distance=1.0, yards_to_goal=42.0, pos_score_diff_start=-4.0 | new_TimeSecsRem=889.0, new_down=1.0, new_distance=10.0, new_yardline=11.0, new_pos_score_diff_start=-4.0 | 3.1684 | 4.9265 | 1.7581 | model_after_state |  | Pass Reception | 0.2790 | Jake Bentley pass complete to Jalen Tolbert for 31 yds to the CCaro 11 for a 1ST down |
| 13 | 401310699 | -312 | -1.4554 | TimeSecsRem=1220.0, down=2.0, distance=10.0, yards_to_goal=56.0, pos_score_diff_start=3.0 | new_TimeSecsRem=1214.0, new_down=1.0, new_distance=10.0, new_yardline=73.0, new_pos_score_diff_start=-3.0 | 1.8869 | -1.0371 | -2.9240 | model_after_state_sign_flipped |  | Interception | -1.4686 | Jonah Johnson pass intercepted by Tayler Hawkins RETURNED from SDSU27 for no gain. |
| 14 | 401310699 | -339 | -1.4407 | TimeSecsRem=817.0, down=3.0, distance=4.0, yards_to_goal=69.0, pos_score_diff_start=-18.0 | new_TimeSecsRem=786.0, new_down=4.0, new_distance=15.0, new_yardline=80.0, new_pos_score_diff_start=-18.0 | -0.9982 | -3.1861 | -2.1879 | model_after_state |  | Sack | -0.7472 | Jonah Johnson sacked at NMSt20 for -11 yards |
| 15 | 401310699 | -187 | -1.4236 | TimeSecsRem=1777.0, down=3.0, distance=3.0, yards_to_goal=68.0, pos_score_diff_start=0.0 | new_TimeSecsRem=1770.0, new_down=4.0, new_distance=3.0, new_yardline=68.0, new_pos_score_diff_start=0.0 | 0.5136 | -1.4239 | -1.9376 | model_after_state |  | Pass Incompletion | -0.5139 | Jonah Johnson incomplete pass intended for Dominic Gicinto |
| 16 | 401331241 | 401331241102997901 | 1.4234 | TimeSecsRem=20.0, down=2.0, distance=15.0, yards_to_goal=23.0, pos_score_diff_start=-21.0 | new_TimeSecsRem=20.0, new_down=1.0, new_distance=10.0, new_yardline=80.0, new_pos_score_diff_start=14.0 | 2.1782 | 7.0000 | 4.8218 | fixed_offense_score |  | Passing Touchdown | 3.3984 | Jontre Kirklin pass complete to Jaray Jenkins for 23 yds for a TD (Preston Stafford KICK) |
| 17 | 401309648 | 401309648101985902 | -1.4170 | TimeSecsRem=1000.0, down=4.0, distance=1.0, yards_to_goal=29.0, pos_score_diff_start=-7.0 | new_TimeSecsRem=994.0, new_down=1.0, new_distance=10.0, new_yardline=70.0, new_pos_score_diff_start=7.0 | 2.3131 | -2.1595 | -4.4725 | downs_turnover_next_play | 401309648101986501 | Rush | -3.0555 | Grayson McCall run for a loss of 1 yard to the SAlab 30 |
| 18 | 401310699 | -280 | 1.4125 | TimeSecsRem=2460.0, down=3.0, distance=9.0, yards_to_goal=79.0, pos_score_diff_start=-10.0 | new_TimeSecsRem=300.0, new_down=1.0, new_distance=10.0, new_yardline=69.0, new_pos_score_diff_start=-10.0 | -1.9190 | 1.0512 | 2.9702 | model_after_state |  | Rush | 1.5577 | Kaegun Williams rush to SDSU31 for 10 yards |
| 19 | 401310699 | -297 | -1.4097 | TimeSecsRem=1535.0, down=3.0, distance=2.0, yards_to_goal=73.0, pos_score_diff_start=3.0 | new_TimeSecsRem=1500.0, new_down=4.0, new_distance=2.0, new_yardline=73.0, new_pos_score_diff_start=3.0 | 0.4646 | -1.3973 | -1.8619 | model_after_state |  | Rush | -0.4522 | Jonah Johnson rush to NMSt27 for no gain |
| 20 | 401310699 | -367 | -1.3880 | TimeSecsRem=91.0, down=2.0, distance=10.0, yards_to_goal=55.0, pos_score_diff_start=-18.0 | new_TimeSecsRem=68.0, new_down=1.0, new_distance=10.0, new_yardline=41.0, new_pos_score_diff_start=-18.0 | 1.2800 | 2.0900 | 0.8100 | model_after_state |  | Pass Reception | 2.1980 | Jonah Johnson pass to Terrell Warner to SDSU41 for 14 yards |
| 21 | 401331241 | 401331241103969901 | -1.3129 | TimeSecsRem=1080.0, down=3.0, distance=19.0, yards_to_goal=29.0, pos_score_diff_start=21.0 | new_TimeSecsRem=1048.0, new_down=4.0, new_distance=10.0, new_yardline=20.0, new_pos_score_diff_start=21.0 | 3.0731 | 2.6152 | -0.4579 | model_after_state |  | Pass Reception | 0.8551 | Skylar Thompson pass complete to Kade Warner for 9 yds to the LSU 20 |
| 22 | 401309648 | 401309648103884816 | 1.2530 | TimeSecsRem=1611.0, down=3.0, distance=11.0, yards_to_goal=34.0, pos_score_diff_start=-10.0 | new_TimeSecsRem=1611.0, new_down=1.0, new_distance=10.0, new_yardline=20.0, new_pos_score_diff_start=-10.0 | 1.0828 | 4.3223 | 3.2395 | model_after_state |  | Pass Reception | 1.9865 | Grayson McCall pass complete to Jaivon Heiligh for 14 yds to the SAlab 20 for a 1ST down |
| 23 | 401309648 | 401309648102996601 | 1.2017 | TimeSecsRem=33.0, down=1.0, distance=10.0, yards_to_goal=65.0, pos_score_diff_start=10.0 | new_TimeSecsRem=0.0, new_down=4.0, new_distance=100.0, new_yardline=100.0, new_pos_score_diff_start=10.0 | 0.6465 | 0.0000 | -0.6465 | half_end |  | Sack | -1.8482 | Jake Bentley sacked by Josaiah Stewart for a loss of 8 yards to the SAlab 27 |
| 24 | 401331241 | 401331241102886001 | -1.1941 | TimeSecsRem=699.0, down=2.0, distance=1.0, yards_to_goal=1.0, pos_score_diff_start=7.0 | new_TimeSecsRem=699.0, new_down=1.0, new_distance=10.0, new_yardline=65.0, new_pos_score_diff_start=-14.0 | 6.2937 | 7.0000 | 0.7063 | fixed_offense_score |  | Rushing Touchdown | 1.9004 | Deuce Vaughn run for 1 yd for a TD (Ty Zentner KICK) |
| 25 | 401309648 | 401309648101936803 | 1.1871 | TimeSecsRem=1291.0, down=3.0, distance=14.0, yards_to_goal=81.0, pos_score_diff_start=-7.0 | new_TimeSecsRem=1291.0, new_down=1.0, new_distance=10.0, new_yardline=66.0, new_pos_score_diff_start=-7.0 | -2.3555 | 0.7838 | 3.1393 | model_after_state |  | Pass Reception | 1.9522 | Grayson McCall pass complete to Kameron Brown for 15 yds to the CCaro 34 for a 1ST down |

PPA source: `output/ratings-lab/v1/runs/epa-byplay-v2-2021-dee7d8891103/byplay_v2.parquet` (SHA-256 `3a6944d04d907e44c307265a68569d171bc420debf80ed3097073a5c83a5a62d`).

## Coverage by situation (eligible plays; full team and game tables in JSON)

| down | Plays | EPA rate | PPA rate |
|---|---|---|---|
| 1 | 160 | 1.0000 | 1.0000 |
| 2 | 113 | 1.0000 | 1.0000 |
| 3 | 72 | 1.0000 | 1.0000 |
| 4 | 12 | 1.0000 | 1.0000 |

| field_position | Plays | EPA rate | PPA rate |
|---|---|---|---|
| Opponent | 41 | 1.0000 | 1.0000 |
| Own | 24 | 1.0000 | 1.0000 |
| Own Red Zone | 1 | 1.0000 | 1.0000 |
| Red Zone | 16 | 1.0000 | 1.0000 |
| unknown | 275 | 1.0000 | 1.0000 |

| quarter | Plays | EPA rate | PPA rate |
|---|---|---|---|
| 1 | 89 | 1.0000 | 1.0000 |
| 2 | 106 | 1.0000 | 1.0000 |
| 3 | 97 | 1.0000 | 1.0000 |
| 4 | 65 | 1.0000 | 1.0000 |

Lowest EPA coverage, team (15 of 6)

| team | Plays | EPA rate | PPA rate |
|---|---|---|---|
| Coastal Carolina | 70 | 1.0000 | 1.0000 |
| Kansas State | 50 | 1.0000 | 1.0000 |
| LSU | 32 | 1.0000 | 1.0000 |
| New Mexico State | 84 | 1.0000 | 1.0000 |
| San Diego State | 61 | 1.0000 | 1.0000 |
| South Alabama | 60 | 1.0000 | 1.0000 |

Lowest EPA coverage, game (15 of 3)

| game | Plays | EPA rate | PPA rate |
|---|---|---|---|
| 401309648 | 130 | 1.0000 | 1.0000 |
| 401310699 | 145 | 1.0000 | 1.0000 |
| 401331241 | 82 | 1.0000 | 1.0000 |

## Missing eligible EPA

0 of 357 eligible plays.

| conference | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| Big 12 | 50 | 0 | 0.0000 |  |
| FBS Independents | 84 | 0 | 0.0000 |  |
| Mountain West | 61 | 0 | 0.0000 |  |
| SEC | 32 | 0 | 0.0000 |  |
| Sun Belt | 130 | 0 | 0.0000 |  |

| field_position | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| Opponent | 41 | 0 | 0.0000 |  |
| Own | 24 | 0 | 0.0000 |  |
| Own Red Zone | 1 | 0 | 0.0000 |  |
| Red Zone | 16 | 0 | 0.0000 |  |
| unknown | 275 | 0 | 0.0000 |  |

| down | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| 1 | 160 | 0 | 0.0000 |  |
| 2 | 113 | 0 | 0.0000 |  |
| 3 | 72 | 0 | 0.0000 |  |
| 4 | 12 | 0 | 0.0000 |  |

| close_game | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| 0 | 324 | 0 | 0.0000 |  |
| 1 | 33 | 0 | 0.0000 |  |

| garbage | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| 0 | 357 | 0 | 0.0000 |  |

Teams with the most missing eligible EPA (15; all in JSON)

| team | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| Coastal Carolina | 70 | 0 | 0.0000 |  |
| Kansas State | 50 | 0 | 0.0000 |  |
| LSU | 32 | 0 | 0.0000 |  |
| New Mexico State | 84 | 0 | 0.0000 |  |
| San Diego State | 61 | 0 | 0.0000 |  |
| South Alabama | 60 | 0 | 0.0000 |  |

## Completeness

| Unit | With eligible play | Complete | Incomplete | % complete | No eligible play |
|---|---|---|---|---|---|
| possessions | 68 | 68 | 0 | 100.0000 | 31 |
| team_games | 6 | 6 | 0 | 100.0000 | 0 |

## Decision summary (small sample: descriptive only)

Hard checks passed: **True**. Complete possessions: 100.0000%. Complete team-games: 100.0000%.

| Policy | Eligible plays retained | EPA-valued plays | Possessions | Team-games | Teams lost | Teams losing >10% |
|---|---|---|---|---|---|---|
| (a) exclude incomplete possessions | 357 | 357 | 68 | 6 | 0 | 0 |
| (b) exclude incomplete team-games | 357 | 357 | 68 | 6 | 0 | 0 |
| (c) all available eligible plays (reference) | 357 | 357 | 68 | 6 | 0 | 0 |

| Policy | Spearman rho vs (c) | Teams compared | Teams lost |
|---|---|---|---|
| exclude_incomplete_possessions | 1.0000 | 6 | 0 |
| exclude_incomplete_team_games | 1.0000 | 6 | 0 |

## Exclusion policies and team rankings

_small sample: descriptive only_

(a) exclude incomplete possessions vs (c): largest rank moves (10)

| Team | Rank (c) | Rank policy | Move | EPA/play (c) | EPA/play policy |
|---|---|---|---|---|---|
| Coastal Carolina | 3.0000 | 3.0000 | 0.0000 | 0.0951 | 0.0951 |
| Kansas State | 1.0000 | 1.0000 | 0.0000 | 0.3592 | 0.3592 |
| LSU | 2.0000 | 2.0000 | 0.0000 | 0.1345 | 0.1345 |
| New Mexico State | 6.0000 | 6.0000 | 0.0000 | -0.3239 | -0.3239 |
| San Diego State | 5.0000 | 5.0000 | 0.0000 | -0.1146 | -0.1146 |
| South Alabama | 4.0000 | 4.0000 | 0.0000 | -0.0700 | -0.0700 |

(b) exclude incomplete team-games vs (c): largest rank moves (10)

| Team | Rank (c) | Rank policy | Move | EPA/play (c) | EPA/play policy |
|---|---|---|---|---|---|
| Coastal Carolina | 3.0000 | 3.0000 | 0.0000 | 0.0951 | 0.0951 |
| Kansas State | 1.0000 | 1.0000 | 0.0000 | 0.3592 | 0.3592 |
| LSU | 2.0000 | 2.0000 | 0.0000 | 0.1345 | 0.1345 |
| New Mexico State | 6.0000 | 6.0000 | 0.0000 | -0.3239 | -0.3239 |
| San Diego State | 5.0000 | 5.0000 | 0.0000 | -0.1146 | -0.1146 |
| South Alabama | 4.0000 | 4.0000 | 0.0000 | -0.0700 | -0.0700 |

Per-team play counts

| Team | eligible_plays | exclude_incomplete_possessions_retained | exclude_incomplete_team_games_retained | all_available_retained | all_available_valued |
|---|---|---|---|---|---|
| Coastal Carolina | 70 | 70 | 70 | 70 | 70 |
| Kansas State | 50 | 50 | 50 | 50 | 50 |
| LSU | 32 | 32 | 32 | 32 | 32 |
| New Mexico State | 84 | 84 | 84 | 84 | 84 |
| San Diego State | 61 | 61 | 61 | 61 | 61 |
| South Alabama | 60 | 60 | 60 | 60 | 60 |

## Reconciliation (findings, not failures)

scoring: 0 of 485 plays (v2 scoring vs engine scoring_play). Categories: {}.

| Game | Play ID | Category | Type | Text |
|---|---|---|---|---|

turnover: 4 of 485 plays (v2 turnover/interception_turnover/fumble_turnover vs engine turnover/turnover_vec). Categories: {'engine_turnover_not_v2': 4}.

| Game | Play ID | Category | Type | Text |
|---|---|---|---|---|
| 401309648 | 401309648101985902 | engine_turnover_not_v2 | Rush | Grayson McCall run for a loss of 1 yard to the SAlab 30 |
| 401309648 | 401309648104917205 | engine_turnover_not_v2 | Sack | Jake Bentley sacked by Josaiah Stewart for a loss of 7 yards to the SAlab 39 |
| 401331241 | 401331241102999901 | engine_turnover_not_v2 | Field Goal Missed | Ty Zentner 54 yd FG MISSED |
| 401331241 | 401331241103948501 | engine_turnover_not_v2 | Rush | Josh Williams run for no gain to the KanSt 44 |

possession_change: 52 of 485 plays (v2 offense differs from next play's within the game (ordered by drive_number, play_number, source_play_id) vs engine change_of_pos_team). Categories: {'engine_change_not_v2_offense': 22, 'v2_offense_change_not_engine': 30}.

| Game | Play ID | Category | Type | Text |
|---|---|---|---|---|
| 401309648 | 401309648101849902 | v2_offense_change_not_engine | Kickoff | Diego Guajardo kickoff for 44 yds |
| 401309648 | 401309648101935701 | engine_change_not_v2_offense | Passing Touchdown | Jake Bentley pass complete to Lincoln Sefcik for 8 yds for a TD, (Diego Guajardo KICK) |
| 401309648 | 401309648101935703 | v2_offense_change_not_engine | Kickoff Return (Offense) | Diego Guajardo kickoff for 50 yds , Aaron Bedgood return for 23 yds to the SOUTHALA 42 COASTL CAROLINA Penalty, personal foul (15 Yards) to the CCaro 23 |
| 401309648 | 401309648102878501 | engine_change_not_v2_offense | Field Goal Good | Diego Guajardo 30 yd FG GOOD |
| 401309648 | 401309648102878502 | v2_offense_change_not_engine | Kickoff | Diego Guajardo kickoff for 59 yds |
| 401309648 | 401309648102996602 | v2_offense_change_not_engine | End of Half | End of 2nd Quarter |
| 401309648 | 401309648103849902 | v2_offense_change_not_engine | Kickoff | Kieran Colahan kickoff for 62 yds |
| 401309648 | 401309648103977501 | engine_change_not_v2_offense | Passing Touchdown | Grayson McCall pass complete to Jaivon Heiligh for 10 yds for a TD, (Massimo Biscardi KICK) |
| 401309648 | 401309648103977503 | v2_offense_change_not_engine | Kickoff Return (Offense) | Kieran Colahan kickoff for 63 yds , Caullin Lacy return for 25 yds to the SAlab 27 |
| 401309648 | 401309648104855001 | engine_change_not_v2_offense | Rushing Touchdown | Shermari Jones run for 75 yds for a TD, (Massimo Biscardi KICK) |
| 401309648 | 401309648104855003 | v2_offense_change_not_engine | Kickoff | Kieran Colahan kickoff for 58 yds |
| 401309648 | 401309648104888501 | engine_change_not_v2_offense | Field Goal Good | Diego Guajardo 33 yd FG GOOD |
| 401309648 | 401309648104888502 | v2_offense_change_not_engine | Kickoff | Diego Guajardo kickoff for 65 yds for a touchback |
| 401309648 | 401309648104957501 | engine_change_not_v2_offense | Passing Touchdown | Jake Bentley pass complete to Jalen Tolbert for 57 yds for a TD, (Jake Bentley pass  to Caullin Lacy for Two-Point Conversion) |
| 401309648 | 401309648104957503 | v2_offense_change_not_engine | Kickoff Return (Offense) | Diego Guajardo kickoff for 64 yds , Fred Jackson return for 17 yds to the CCaro 18 |
| 401309648 | 401309648104996001 | engine_change_not_v2_offense | Rushing Touchdown | Bryce Carpenter run for 2 yds for a TD, (Massimo Biscardi KICK) |
| 401309648 | 401309648104996003 | v2_offense_change_not_engine | Kickoff Return (Offense) | Kieran Colahan kickoff for 55 yds , Caullin Lacy return for 18 yds to the SAlab 28 |
| 401310699 | -184 | v2_offense_change_not_engine | Kickoff | Matt Araiza kicks 65 yards from SDSU35 to NMSt0, TOUCHBACK. |
| 401310699 | -205 | engine_change_not_v2_offense | Field Goal Good | Ethan Albertson 31 yard field goal is GOOD. |
| 401310699 | -206 | v2_offense_change_not_engine | Kickoff | Ethan Albertson kicks 65 yards from NMSt35 to SDSU0, Jordan Byrd Fair Catch |
| 401310699 | -240 | engine_change_not_v2_offense | Passing Touchdown | Jonah Johnson pass to Dominic Gicinto for 8 yards for a TOUCHDOWN |
| 401310699 | -241 | v2_offense_change_not_engine | Kickoff | Ethan Albertson kicks 65 yards from NMSt35 to SDSU0, TOUCHBACK. |
| 401310699 | -283 | v2_offense_change_not_engine | End of Half | End of Half |
| 401310699 | -284 | v2_offense_change_not_engine | Kickoff | Ethan Albertson kicks 30 yards from NMSt35 to SDSU35, |
| 401310699 | -287 | engine_change_not_v2_offense | Rushing Touchdown | Greg Bell rush for 23 yards for a TOUCHDOWN Matt Araiza extra point is GOOD. |
| 401310699 | -288 | v2_offense_change_not_engine | Kickoff | Matt Araiza kicks 65 yards from SDSU35 to NMSt0, TOUCHBACK. |
| 401310699 | -319 | engine_change_not_v2_offense | Rushing Touchdown | Jordon Brookshire rush for 18 yards for a TOUCHDOWN Matt Araiza extra point is GOOD. |
| 401310699 | -320 | v2_offense_change_not_engine | Kickoff | Matt Araiza kicks 65 yards from SDSU35 to NMSt0, TOUCHBACK. |
| 401310699 | -324 | v2_offense_change_not_engine | Interception Return Touchdown | Jonah Johnson pass intercepted by Andrew Aleki RETURNED for 25 yards for a TOUCHDOWN. Matt Araiza extra point is GOOD. |
| 401310699 | -325 | v2_offense_change_not_engine | Kickoff | Matt Araiza kicks 65 yards from SDSU35 to NMSt0, TOUCHBACK. |
| 401310699 | -335 | engine_change_not_v2_offense | Rushing Touchdown | Jordan Byrd rush for 43 yards for a TOUCHDOWN |
| 401310699 | -336 | v2_offense_change_not_engine | Kickoff | Matt Araiza kicks 65 yards from SDSU35 to NMSt0, TOUCHBACK. |
| 401331241 | 401331241101849902 | v2_offense_change_not_engine | Kickoff | Avery Atkins kickoff for 65 yds for a touchback |
| 401331241 | 401331241101908601 | engine_change_not_v2_offense | Passing Touchdown | Skylar Thompson pass complete to Malik Knowles for 25 yds for a TD (Ty Zentner KICK) |
| 401331241 | 401331241101908603 | v2_offense_change_not_engine | Kickoff | Ty Zentner kickoff for 65 yds , Corey Kiner return for 27 yds to the LSU 27 |
| 401331241 | 401331241102886001 | engine_change_not_v2_offense | Rushing Touchdown | Deuce Vaughn run for 1 yd for a TD (Ty Zentner KICK) |
| 401331241 | 401331241102886003 | v2_offense_change_not_engine | Kickoff | Ty Zentner kickoff for 65 yds , Corey Kiner return for 9 yds to the LSU 9 |
| 401331241 | 401331241102929801 | engine_change_not_v2_offense | Passing Touchdown | Skylar Thompson pass complete to Malik Knowles for 5 yds for a TD (Ty Zentner KICK) |
| 401331241 | 401331241102929803 | v2_offense_change_not_engine | Kickoff | Ty Zentner kickoff for 65 yds for a touchback |
| 401331241 | 401331241102997901 | engine_change_not_v2_offense | Passing Touchdown | Jontre Kirklin pass complete to Jaray Jenkins for 23 yds for a TD (Preston Stafford KICK) |
| 401331241 | 401331241102997904 | v2_offense_change_not_engine | Kickoff | Avery Atkins kickoff for 71 yds , Malik Knowles return for 36 yds to the KanSt 45 |
| 401331241 | 401331241102999901 | engine_change_not_v2_offense | Field Goal Missed | Ty Zentner 54 yd FG MISSED |
| 401331241 | 401331241102999902 | engine_change_not_v2_offense | End of Half | End of 2nd Quarter |
| 401331241 | 401331241103849901 | v2_offense_change_not_engine | Kickoff | Ty Zentner kickoff for 64 yds for a touchback |
| 401331241 | 401331241103915301 | engine_change_not_v2_offense | Rushing Touchdown | Deuce Vaughn run for 18 yds for a TD (Ty Zentner KICK) |
| 401331241 | 401331241103915304 | v2_offense_change_not_engine | Kickoff | Ty Zentner kickoff for 56 yds for a touchback |
| 401331241 | 401331241104854301 | engine_change_not_v2_offense | Passing Touchdown | Skylar Thompson pass complete to Deuce Vaughn for 2 yds for a TD (Ty Zentner KICK) |
| 401331241 | 401331241104854303 | v2_offense_change_not_engine | Kickoff | Ty Zentner kickoff for 65 yds for a touchback |
| 401331241 | 401331241104898401 | engine_change_not_v2_offense | Rushing Touchdown | Deuce Vaughn run for 1 yd for a TD (Ty Zentner KICK) |
| 401331241 | 401331241104898403 | v2_offense_change_not_engine | Kickoff | Ty Zentner kickoff for 65 yds for a touchback |

First 50 of 52 shown; the JSON lists every one.
