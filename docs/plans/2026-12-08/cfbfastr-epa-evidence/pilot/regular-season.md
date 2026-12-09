# EPA pilot, 2021 regular-season

## Decision summary

Hard checks passed: **True**. Complete possessions: 99.4749%. Complete team-games: 96.7609%.

| Policy | Eligible plays retained | EPA-valued plays | Possessions | Team-games | Teams lost | Teams losing >10% |
|---|---|---|---|---|---|---|
| (a) exclude incomplete possessions | 105148 | 105148 | 18943 | 1698 | 0 | 2 |
| (b) exclude incomplete team-games | 102077 | 102077 | 18402 | 1643 | 1: Montana State | 24 |
| (c) all available eligible plays (reference) | 105970 | 105858 | 19043 | 1698 | 0 | 0 |

| Policy | Spearman rho vs (c) | Teams compared | Teams lost |
|---|---|---|---|
| exclude_incomplete_possessions | 0.9958 | 227 | 0 |
| exclude_incomplete_team_games | 0.9938 | 226 | 1 |

Games: 849. Plays: 144,296. Hard checks passed: **True**.

## Hard checks

| Check | Passed |
|---|---|
| companion_keys | True |
| identity | True |
| ppa_exact | True |
| r_parity | True |

Identity: v2-only rows 1 (expected 1); differing cells outside the collided sequence: {}.

## Coverage counts

all plays (144,296)

| Category | Plays |
|---|---|
| both | 114141 |
| ppa_only | 271 |
| epa_only | 28133 |
| neither | 1751 |

| EPA missing reason | both | ppa_only | epa_only | neither |
|---|---|---|---|---|
| missing_input:down | 0 | 0 | 0 | 1 |
| missing_input:new_yardline | 0 | 1 | 0 | 25 |
| missing_input:play_text | 0 | 115 | 0 | 0 |
| none | 114141 | 0 | 28133 | 0 |
| not_a_play | 0 | 2 | 0 | 1682 |
| overtime | 0 | 152 | 0 | 43 |
| unresolved_transition | 0 | 1 | 0 | 0 |

| PPA missing reason | both | ppa_only | epa_only | neither |
|---|---|---|---|---|
| none | 114141 | 271 | 0 | 0 |
| provider_missing_ppa | 0 | 0 | 28133 | 1751 |

eligible plays (105,970)

| Category | Plays |
|---|---|
| both | 105601 |
| ppa_only | 104 |
| epa_only | 257 |
| neither | 8 |

| EPA missing reason | both | ppa_only | epa_only | neither |
|---|---|---|---|---|
| missing_input:new_yardline | 0 | 1 | 0 | 2 |
| missing_input:play_text | 0 | 103 | 0 | 0 |
| none | 105601 | 0 | 257 | 0 |
| not_a_play | 0 | 0 | 0 | 6 |

| PPA missing reason | both | ppa_only | epa_only | neither |
|---|---|---|---|---|
| none | 105601 | 104 | 0 | 0 |
| provider_missing_ppa | 0 | 0 | 257 | 8 |

## Disagreement (EPA minus PPA, eligible plays with both)

| Group | n | mean | median | p5 | p95 | mean_abs |
|---|---|---|---|---|---|---|
| overall | 105601 | -0.1280 | -0.0686 | -1.0733 | 0.7473 | 0.4304 |
| down: 1 | 46773 | 0.0073 | 0.0098 | -0.6452 | 0.7134 | 0.3220 |
| down: 2 | 34568 | -0.1249 | -0.0930 | -0.8707 | 0.6497 | 0.3802 |
| down: 3 | 21508 | -0.4435 | -0.5001 | -1.3682 | 0.7566 | 0.6762 |
| down: 4 | 2752 | 0.0018 | 0.1346 | -2.3135 | 1.6984 | 0.9838 |
| distance_bucket: 1-3 | 13521 | -0.1414 | -0.0610 | -1.3260 | 0.8815 | 0.5430 |
| distance_bucket: 4-6 | 14476 | -0.1793 | -0.1068 | -1.1982 | 0.8066 | 0.5005 |
| distance_bucket: 7-10 | 66469 | -0.0855 | -0.0429 | -0.9399 | 0.6990 | 0.3754 |
| distance_bucket: 11+ | 11135 | -0.2986 | -0.2818 | -1.1900 | 0.7390 | 0.5308 |
| field_position: unknown | 105601 | -0.1280 | -0.0686 | -1.0733 | 0.7473 | 0.4304 |
| clock_bucket: Q1 >=10 | 10637 | -0.1275 | -0.0548 | -1.0544 | 0.6152 | 0.3750 |
| clock_bucket: Q1 5-10 | 8820 | -0.1367 | -0.0689 | -1.0416 | 0.6724 | 0.4055 |
| clock_bucket: Q1 2-5 | 4897 | -0.1531 | -0.0748 | -1.0460 | 0.6506 | 0.4062 |
| clock_bucket: Q1 <2 | 3590 | -0.1433 | -0.0889 | -1.0312 | 0.6841 | 0.4063 |
| clock_bucket: Q2 >=10 | 10383 | -0.1258 | -0.0777 | -0.9846 | 0.6808 | 0.4014 |
| clock_bucket: Q2 5-10 | 8689 | -0.1302 | -0.0737 | -0.9680 | 0.6640 | 0.3947 |
| clock_bucket: Q2 2-5 | 5126 | -0.1203 | -0.1017 | -0.9625 | 0.7300 | 0.4207 |
| clock_bucket: Q2 <2 | 6469 | -0.0303 | 0.0298 | -1.4194 | 1.1069 | 0.6015 |
| clock_bucket: Q3 >=10 | 9616 | -0.1443 | -0.0694 | -1.0531 | 0.6451 | 0.4096 |
| clock_bucket: Q3 5-10 | 7983 | -0.1396 | -0.0779 | -1.0841 | 0.6939 | 0.4309 |
| clock_bucket: Q3 2-5 | 4377 | -0.1530 | -0.0877 | -1.0730 | 0.6660 | 0.4270 |
| clock_bucket: Q3 <2 | 3040 | -0.1494 | -0.0857 | -1.1745 | 0.7769 | 0.4660 |
| clock_bucket: Q4 >=10 | 7985 | -0.1273 | -0.0714 | -1.0251 | 0.7303 | 0.4206 |
| clock_bucket: Q4 5-10 | 6280 | -0.1349 | -0.0736 | -1.0109 | 0.7104 | 0.4225 |
| clock_bucket: Q4 2-5 | 4238 | -0.1401 | -0.0896 | -1.0398 | 0.7376 | 0.4447 |
| clock_bucket: Q4 <2 | 3471 | -0.1016 | 0.0135 | -1.7561 | 1.0582 | 0.6429 |
| turnover_type: interception | 1257 | -1.5017 | -1.4304 | -4.6328 | 1.4316 | 1.9592 |
| turnover_type: fumble | 307 | -2.0604 | -2.0428 | -4.9862 | 0.7838 | 2.2607 |
| turnover_type: turnover_on_downs | 1119 | -0.6783 | -0.6548 | -2.6686 | 1.2475 | 1.1376 |
| turnover_type: none | 102918 | -0.0994 | -0.0632 | -0.9904 | 0.7344 | 0.3986 |

## Largest disagreements (top 25 by |EPA - PPA|)

| # | Game | Play ID | EPA-PPA | Before | After | EP before | EP after | EPA | After rule | Next play | Type | PPA | Text |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 401282714 | 401282714102996201 | -11.1402 | TimeSecsRem=37.0, down=3.0, distance=2.0, yards_to_goal=53.0, pos_score_diff_start=0.0 | new_TimeSecsRem=37.0, new_down=1.0, new_distance=10.0, new_yardline=65.0, new_pos_score_diff_start=-7.0 | 1.4833 | -7.0000 | -8.4833 | fixed_defense_score |  | Sack | 2.6569 | Adrian Martinez sacked by Keith Randolph Jr. for a loss of 6 yards Adrian Martinez fumbled, recovered by Illin Calvin Hart Jr. , return for 41 yds for a TD, (James McCourt KICK) |
| 2 | 401309842 | -11028 | -8.8561 | TimeSecsRem=1046.0, down=2.0, distance=4.0, yards_to_goal=51.0, pos_score_diff_start=10.0 | new_TimeSecsRem=1038.0, new_down=1.0, new_distance=10.0, new_yardline=53.0, new_pos_score_diff_start=-10.0 | 3.1222 | -1.6602 | -4.7824 | model_after_state_sign_flipped |  | Passing Touchdown | 4.0737 | K.Slovis pass complete to USC 49. Catch made by E.Krommenhoek at USC 49. Gain of 6 yards. E.Krommenhoek FUMBLES, forced by J.Lenard. Fumble RECOVERED by SJS-J.Lenard at SJS 45. Tackled by USC at SJS 47. The Replay Official reviewed the fumble and the play was upheld. |
| 3 | 401310749 | 401310749103854803 | -8.1726 | TimeSecsRem=1791.0, down=1.0, distance=10.0, yards_to_goal=40.0, pos_score_diff_start=19.0 | new_TimeSecsRem=1751.0, new_down=1.0, new_distance=10.0, new_yardline=32.0, new_pos_score_diff_start=-19.0 | 4.3324 | -3.2988 | -7.6312 | model_after_state_sign_flipped |  | Sack | 0.5414 | Chevan Cordeiro sacked by Cian Quiroga for a loss of 10 yards to the Hawa 32 Chevan Cordeiro fumbled, recovered by ColSt Manny Jones , return for 0 yards , return for 18 yds to the Hawa 32 |
| 4 | 401282610 | -11437 | 7.8271 | TimeSecsRem=1369.0, down=4.0, distance=2.0, yards_to_goal=2.0, pos_score_diff_start=-7.0 | new_TimeSecsRem=1369.0, new_down=1.0, new_distance=6.0, new_yardline=98.0, new_pos_score_diff_start=7.0 | 3.3216 | 7.0000 | 3.6784 | fixed_offense_score |  | Pass Incompletion | -4.1486 | J.Yates pass complete to NIL 2. Catch made by K.McGowan at NIL 2. Gain of yards. K.McGowan for yards, TOUCHDOWN. The Replay Official reviewed the pass completion and the play was overturned. J.Yates steps back to pass. J.Yates pass incomplete intended for K.McGowan. |
| 5 | 401287950 | 401287950103876601 | -7.8064 | TimeSecsRem=1653.0, down=1.0, distance=10.0, yards_to_goal=80.0, pos_score_diff_start=8.0 | new_TimeSecsRem=1650.0, new_down=1.0, new_distance=10.0, new_yardline=50.0, new_pos_score_diff_start=2.0 | 1.4203 | -7.0000 | -8.4203 | fixed_defense_score |  | Interception | -0.6139 | Jarret Doege pass intercepted for a TD |
| 6 | 401308835 | -20036 | 7.5371 | TimeSecsRem=1018.0, down=2.0, distance=9.0, yards_to_goal=77.0, pos_score_diff_start=-4.0 | new_TimeSecsRem=1006.0, new_down=1.0, new_distance=10.0, new_yardline=82.0, new_pos_score_diff_start=-4.0 | -0.1909 | 7.0000 | 7.1909 | fixed_offense_score |  | Pass Incompletion | -0.3461 | D.Richardson pass complete to CMC 23. Catch made by R.Simmons at CMC 23. Gain of yards. R.Simmons for yards, TOUCHDOWN. PENALTY on CMC-J.Wilson, Ineligible Downfield Pass, 5 yards, accepted. No Play. |
| 7 | 401282635 | 401282635104875901 | -7.4453 | TimeSecsRem=760.0, down=1.0, distance=1.0, yards_to_goal=1.0, pos_score_diff_start=-21.0 | new_TimeSecsRem=750.0, new_down=1.0, new_distance=10.0, new_yardline=80.0, new_pos_score_diff_start=21.0 | 6.0212 | -2.3865 | -8.4077 | model_after_state_sign_flipped |  | Rush | -0.9623 | McKenzie Milton run for no gain McKenzie Milton fumbled, recovered by WFrst |
| 8 | 401309550 | 401309550104907009 | -7.3630 | TimeSecsRem=569.0, down=1.0, distance=10.0, yards_to_goal=50.0, pos_score_diff_start=-14.0 | new_TimeSecsRem=457.0, new_down=1.0, new_distance=10.0, new_yardline=26.0, new_pos_score_diff_start=14.0 | 1.8448 | -4.4239 | -6.2687 | model_after_state_sign_flipped |  | Sack | 1.0943 | Zevi Eckhaus sacked by Logan Hawkins for a loss of 15 yards to the Brynt 26 Zevi Eckhaus fumbled, recovered by Akron Michael Scott , return for 0 yards , return for 9 yds to the Brynt 26 |
| 9 | 401309903 | 401309903101976201 | -7.3187 | TimeSecsRem=1057.0, down=1.0, distance=3.0, yards_to_goal=3.0, pos_score_diff_start=-3.0 | new_TimeSecsRem=1049.0, new_down=1.0, new_distance=10.0, new_yardline=65.0, new_pos_score_diff_start=-10.0 | 5.8542 | -7.0000 | -12.8542 | fixed_defense_score |  | Fumble Recovery (Opponent) | -5.5355 | run for a loss of 9 yards fumbled, recovered by Colo Jack Lamb for a TD (Cole Becker KICK) |
| 10 | 401309885 | 401309885101877701 | -7.2577 | TimeSecsRem=1642.0, down=1.0, distance=10.0, yards_to_goal=69.0, pos_score_diff_start=-0.0 | new_TimeSecsRem=1642.0, new_down=1.0, new_distance=10.0, new_yardline=20.0, new_pos_score_diff_start=-0.0 | 1.4592 | -4.6565 | -6.1157 | model_after_state_sign_flipped |  | Fumble Recovery (Own) | 1.1420 | Jayden Daniels pass complete to Bryan Thompson for 12 yds Bryan Thompson fumbled, forced by Daniel Isom, recovered by WshSt Justus Rogers |
| 11 | 401282065 | 401282065101984901 | -7.2054 | TimeSecsRem=1010.0, down=1.0, distance=10.0, yards_to_goal=26.0, pos_score_diff_start=-7.0 | new_TimeSecsRem=980.0, new_down=1.0, new_distance=10.0, new_yardline=80.0, new_pos_score_diff_start=7.0 | 3.8906 | -1.5329 | -5.4235 | model_after_state_sign_flipped |  | Pass Reception | 1.7820 | Zeb Noland pass complete to Josh Vann for 25 yds Josh Vann fumbled, forced by Nolan Johnson, recovered by ECaro |
| 12 | 401282125 | 401282125102995301 | -7.0371 | TimeSecsRem=46.0, down=2.0, distance=10.0, yards_to_goal=81.0, pos_score_diff_start=-13.0 | new_TimeSecsRem=40.0, new_down=1.0, new_distance=10.0, new_yardline=65.0, new_pos_score_diff_start=-20.0 | 0.0657 | -7.0000 | -7.0657 | fixed_defense_score |  | Fumble Recovery (Opponent) | -0.0286 | Emory Jones run for 1 yd Emory Jones fumbled, forced by Aaron Sterling, recovered by SCaro Jabari Ellis for a TD (Parker White KICK) |
| 13 | 401282225 | 401282225102996901 | -6.9640 | TimeSecsRem=30.0, down=2.0, distance=9.0, yards_to_goal=9.0, pos_score_diff_start=-3.0 | new_TimeSecsRem=30.0, new_down=1.0, new_distance=10.0, new_yardline=65.0, new_pos_score_diff_start=-10.0 | 4.2239 | -7.0000 | -11.2239 | fixed_defense_score |  | Interception | -4.2600 | N'Kosi Perry pass intercepted for a TD (Matt Quinn KICK) |
| 14 | 401287893 | 401287893101884201 | -6.9177 | TimeSecsRem=1617.0, down=1.0, distance=10.0, yards_to_goal=80.0, pos_score_diff_start=-0.0 | new_TimeSecsRem=1617.0, new_down=1.0, new_distance=10.0, new_yardline=80.0, new_pos_score_diff_start=-7.0 | 0.5317 | -7.0000 | -7.5317 | fixed_defense_score |  | Interception | -0.6139 | Brady McBride pass intercepted for a TD, (Isaiah Hankins KICK) |
| 15 | 401282213 | 401282213101867501 | -6.7762 | TimeSecsRem=1704.0, down=1.0, distance=24.0, yards_to_goal=86.0, pos_score_diff_start=0.0 | new_TimeSecsRem=1704.0, new_down=1.0, new_distance=10.0, new_yardline=65.0, new_pos_score_diff_start=-7.0 | -0.4799 | -7.0000 | -6.5201 | fixed_defense_score |  | Fumble Recovery (Opponent) | 0.2562 | run for a loss of 14 yards fumbled, recovered by Memph Wardalis Ducksworth for a TD, (Joe Doyle KICK) |
| 16 | 401282711 | 401282711103865401 | -6.7689 | TimeSecsRem=1725.0, down=3.0, distance=2.0, yards_to_goal=67.0, pos_score_diff_start=24.0 | new_TimeSecsRem=1715.0, new_down=1.0, new_distance=10.0, new_yardline=13.0, new_pos_score_diff_start=-24.0 | 3.1790 | -4.2925 | -7.4715 | model_after_state_sign_flipped |  | Pass Interception Return | -0.7027 | Jack Coan pass intercepted Jonathan McGill return for 23 yds to the NDame 13 |
| 17 | 401282755 | 401282755103936202 | -6.6734 | TimeSecsRem=1297.0, down=1.0, distance=1.0, yards_to_goal=1.0, pos_score_diff_start=-9.0 | new_TimeSecsRem=1277.0, new_down=1.0, new_distance=10.0, new_yardline=80.0, new_pos_score_diff_start=9.0 | 6.3162 | -1.3195 | -7.6357 | model_after_state_sign_flipped |  | Rush | -0.9623 | Bryan Bradford run for no gain Bryan Bradford fumbled, recovered by Iowa |
| 18 | 401281949 | 401281949101977901 | -6.6471 | TimeSecsRem=1040.0, down=1.0, distance=10.0, yards_to_goal=56.0, pos_score_diff_start=-7.0 | new_TimeSecsRem=1040.0, new_down=1.0, new_distance=10.0, new_yardline=33.0, new_pos_score_diff_start=7.0 | 1.5533 | -4.2001 | -5.7534 | model_after_state_sign_flipped |  | Rush | 0.8937 | Marcus Williams Jr. run for loss of 11 yds to the LaTch 33. Fumble by Williams. Recovered by Miss. St |
| 19 | 401309546 | 401309546101000040 | -6.6184 | TimeSecsRem=900.0, down=2.0, distance=9.0, yards_to_goal=85.0, pos_score_diff_start=0.0 | new_TimeSecsRem=1800.0, new_down=1.0, new_distance=18.0, new_yardline=65.0, new_pos_score_diff_start=-5.0 | -0.3949 | -7.0000 | -6.6051 | fixed_defense_score |  | Interception | 0.0133 | Jake Bentley pass intercepted for a TD |
| 20 | 401309566 | -12572 | 6.5170 | TimeSecsRem=491.0, down=1.0, distance=10.0, yards_to_goal=59.0, pos_score_diff_start=-13.0 | new_TimeSecsRem=483.0, new_down=1.0, new_distance=10.0, new_yardline=64.0, new_pos_score_diff_start=-13.0 | 1.6218 | 7.0000 | 5.3782 | fixed_offense_score |  | Pass Incompletion | -1.1388 | K.Nelson pass complete to AKR 41. Catch made by M.Mathison at AKR 41. Gain of yards. M.Mathison for yards, TOUCHDOWN. PENALTY on AKR-M.Mathison, Illegal Motion, 5 yards, accepted. No Play. |
| 21 | 401301049 | 401301049103855318 | -6.4586 | TimeSecsRem=1786.0, down=1.0, distance=15.0, yards_to_goal=55.0, pos_score_diff_start=27.0 | new_TimeSecsRem=1420.0, new_down=1.0, new_distance=10.0, new_yardline=16.0, new_pos_score_diff_start=-27.0 | 4.3604 | -4.0734 | -8.4338 | model_after_state_sign_flipped |  | Fumble Recovery (Opponent) | -1.9752 | Shamari Brooks run for 37 yds to the Temp 18 Shamari Brooks fumbled, forced by DaeSean Winston, recovered by Temp Cameron Ruiz |
| 22 | 401282073 | 401282073104925901 | -6.4416 | TimeSecsRem=460.0, down=2.0, distance=12.0, yards_to_goal=35.0, pos_score_diff_start=-5.0 | new_TimeSecsRem=460.0, new_down=1.0, new_distance=10.0, new_yardline=65.0, new_pos_score_diff_start=-12.0 | 2.5706 | -7.0000 | -9.5706 | fixed_defense_score |  | Interception | -3.1291 | Cole Copeland pass intercepted for a TD (Matt Ruffolo KICK) |
| 23 | 401282153 | 401282153101877901 | -6.4040 | TimeSecsRem=1640.0, down=2.0, distance=2.0, yards_to_goal=50.0, pos_score_diff_start=0.0 | new_TimeSecsRem=1640.0, new_down=1.0, new_distance=10.0, new_yardline=65.0, new_pos_score_diff_start=-7.0 | 2.8339 | -7.0000 | -9.8339 | fixed_defense_score |  | Interception | -3.4299 | Mike Wright pass intercepted for a TD (Chase McGrath KICK) |
| 24 | 401309603 | 401309603103995601 | -6.3771 | TimeSecsRem=943.0, down=2.0, distance=10.0, yards_to_goal=31.0, pos_score_diff_start=-7.0 | new_TimeSecsRem=943.0, new_down=1.0, new_distance=10.0, new_yardline=65.0, new_pos_score_diff_start=-14.0 | 2.9527 | -7.0000 | -9.9527 | fixed_defense_score |  | Interception | -3.5756 | Lindsey Scott Jr. pass intercepted for a TD (Kenneth Almendares KICK) |
| 25 | 401281947 | 401281947104854901 | -6.3179 | TimeSecsRem=890.0, down=4.0, distance=18.0, yards_to_goal=27.0, pos_score_diff_start=24.0 | new_TimeSecsRem=855.0, new_down=1.0, new_distance=10.0, new_yardline=88.0, new_pos_score_diff_start=24.0 | 2.1652 | -5.4181 | -7.5833 | downs_turnover_next_play | 401281947104858401 | Rush | -1.2654 | Chris Rodriguez Jr. run for 15 yds to the LaMon 12 for a 1ST down |

PPA source: `output/ratings-lab/v1/runs/epa-byplay-v2-2021-dee7d8891103/byplay_v2.parquet` (SHA-256 `3a6944d04d907e44c307265a68569d171bc420debf80ed3097073a5c83a5a62d`).

## Coverage by situation (eligible plays; full team and game tables in JSON)

| down | Plays | EPA rate | PPA rate |
|---|---|---|---|
| 1 | 46949 | 0.9988 | 0.9975 |
| 2 | 34677 | 0.9991 | 0.9977 |
| 3 | 21574 | 0.9994 | 0.9976 |
| 4 | 2764 | 0.9989 | 0.9967 |
| other | 6 | 0.0000 | 0.0000 |

| field_position | Plays | EPA rate | PPA rate |
|---|---|---|---|
| unknown | 105970 | 0.9989 | 0.9975 |

| quarter | Plays | EPA rate | PPA rate |
|---|---|---|---|
| 1 | 28034 | 0.9986 | 0.9982 |
| 2 | 30783 | 0.9990 | 0.9971 |
| 3 | 25104 | 0.9990 | 0.9974 |
| 4 | 22049 | 0.9992 | 0.9973 |

Lowest EPA coverage, team (15 of 227)

| team | Plays | EPA rate | PPA rate |
|---|---|---|---|
| Montana State | 58 | 0.9483 | 0.9828 |
| Murray State | 119 | 0.9832 | 1.0000 |
| Bowling Green | 745 | 0.9866 | 0.9973 |
| Fordham | 94 | 0.9894 | 1.0000 |
| Old Dominion | 844 | 0.9905 | 0.9964 |
| Gardner-Webb | 122 | 0.9918 | 0.9836 |
| Marshall | 859 | 0.9919 | 0.9942 |
| UTEP | 636 | 0.9921 | 0.9969 |
| Portland State | 128 | 0.9922 | 0.9766 |
| Florida Atlantic | 786 | 0.9924 | 0.9987 |
| Central Michigan | 855 | 0.9930 | 0.9988 |
| UTSA | 858 | 0.9930 | 1.0000 |
| Ohio | 753 | 0.9934 | 0.9960 |
| Akron | 675 | 0.9941 | 0.9881 |
| Louisiana Tech | 810 | 0.9951 | 0.9988 |

Lowest EPA coverage, game (15 of 849)

| game | Plays | EPA rate | PPA rate |
|---|---|---|---|
| 401282237 | 123 | 0.9268 | 1.0000 |
| 401282217 | 137 | 0.9416 | 0.9927 |
| 401309560 | 133 | 0.9474 | 1.0000 |
| 401309551 | 135 | 0.9556 | 1.0000 |
| 401309546 | 141 | 0.9574 | 0.9858 |
| 401282249 | 142 | 0.9577 | 1.0000 |
| 401309574 | 113 | 0.9646 | 1.0000 |
| 401309548 | 89 | 0.9663 | 1.0000 |
| 401287944 | 152 | 0.9671 | 1.0000 |
| 401287930 | 127 | 0.9685 | 1.0000 |
| 401310697 | 130 | 0.9692 | 0.9923 |
| 401309591 | 165 | 0.9697 | 1.0000 |
| 401282262 | 70 | 0.9714 | 1.0000 |
| 401282270 | 145 | 0.9724 | 1.0000 |
| 401282242 | 109 | 0.9725 | 1.0000 |

## Missing eligible EPA

112 of 105,970 eligible plays.

| conference | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| ACC | 11046 | 0 | 0.0000 | 0.0000 |
| AWC | 218 | 0 | 0.0000 | 0.0000 |
| American Athletic | 8471 | 0 | 0.0000 | 0.0000 |
| Big 12 | 7561 | 12 | 0.0016 | 0.1071 |
| Big Sky | 907 | 4 | 0.0044 | 0.0357 |
| Big South | 541 | 1 | 0.0018 | 0.0089 |
| Big Ten | 10651 | 3 | 0.0003 | 0.0268 |
| CAA | 569 | 0 | 0.0000 | 0.0000 |
| Conference USA | 10783 | 44 | 0.0041 | 0.3929 |
| FBS Independents | 5059 | 1 | 0.0002 | 0.0089 |
| Ivy | 77 | 0 | 0.0000 | 0.0000 |
| MEAC | 270 | 0 | 0.0000 | 0.0000 |
| MVFC | 608 | 0 | 0.0000 | 0.0000 |
| Mid-American | 9409 | 31 | 0.0033 | 0.2768 |
| Mountain West | 9479 | 3 | 0.0003 | 0.0268 |
| NEC | 408 | 0 | 0.0000 | 0.0000 |
| OVC | 344 | 2 | 0.0058 | 0.0179 |
| Pac-12 | 9277 | 1 | 0.0001 | 0.0089 |
| Patriot | 266 | 1 | 0.0038 | 0.0089 |
| SEC | 10672 | 3 | 0.0003 | 0.0268 |
| SWAC | 570 | 0 | 0.0000 | 0.0000 |
| Southern | 399 | 0 | 0.0000 | 0.0000 |
| Southland | 477 | 0 | 0.0000 | 0.0000 |
| Sun Belt | 7762 | 6 | 0.0008 | 0.0536 |
| Western Athletic | 146 | 0 | 0.0000 | 0.0000 |

| field_position | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| unknown | 105970 | 112 | 0.0011 | 1.0000 |

| down | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| 1 | 46949 | 58 | 0.0012 | 0.5179 |
| 2 | 34677 | 31 | 0.0009 | 0.2768 |
| 3 | 21574 | 14 | 0.0006 | 0.1250 |
| 4 | 2764 | 3 | 0.0011 | 0.0268 |
| other | 6 | 6 | 1.0000 | 0.0536 |

| close_game | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| 0 | 97037 | 102 | 0.0011 | 0.9107 |
| 1 | 8933 | 10 | 0.0011 | 0.0893 |

| garbage | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| 0 | 105970 | 112 | 0.0011 | 1.0000 |

Teams with the most missing eligible EPA (15; all in JSON)

| team | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| Bowling Green | 745 | 10 | 0.0134 | 0.0893 |
| Old Dominion | 844 | 8 | 0.0095 | 0.0714 |
| Marshall | 859 | 7 | 0.0081 | 0.0625 |
| Central Michigan | 855 | 6 | 0.0070 | 0.0536 |
| Florida Atlantic | 786 | 6 | 0.0076 | 0.0536 |
| UTSA | 858 | 6 | 0.0070 | 0.0536 |
| Ohio | 753 | 5 | 0.0066 | 0.0446 |
| UTEP | 636 | 5 | 0.0079 | 0.0446 |
| Akron | 675 | 4 | 0.0059 | 0.0357 |
| Louisiana Tech | 810 | 4 | 0.0049 | 0.0357 |
| Baylor | 844 | 3 | 0.0036 | 0.0268 |
| Eastern Michigan | 788 | 3 | 0.0038 | 0.0268 |
| Montana State | 58 | 3 | 0.0517 | 0.0268 |
| Oklahoma | 757 | 3 | 0.0040 | 0.0268 |
| South Alabama | 798 | 3 | 0.0038 | 0.0268 |

## Completeness

| Unit | With eligible play | Complete | Incomplete | % complete | No eligible play |
|---|---|---|---|---|---|
| possessions | 19043 | 18943 | 100 | 99.4749 | 10189 |
| team_games | 1698 | 1643 | 55 | 96.7609 | 0 |

## Exclusion policies and team rankings

(a) exclude incomplete possessions vs (c): largest rank moves (10)

| Team | Rank (c) | Rank policy | Move | EPA/play (c) | EPA/play policy |
|---|---|---|---|---|---|
| Montana State | 23.0000 | 102.0000 | 79.0000 | 0.1791 | 0.0518 |
| Gardner-Webb | 102.0000 | 131.0000 | 29.0000 | 0.0537 | -0.0012 |
| UTEP | 64.0000 | 77.0000 | 13.0000 | 0.1104 | 0.0933 |
| Louisiana Tech | 105.0000 | 94.0000 | -11.0000 | 0.0497 | 0.0623 |
| Eastern Michigan | 72.0000 | 81.0000 | 9.0000 | 0.1010 | 0.0909 |
| UTSA | 38.0000 | 47.0000 | 9.0000 | 0.1587 | 0.1458 |
| Air Force | 42.0000 | 50.0000 | 8.0000 | 0.1486 | 0.1442 |
| Baylor | 48.0000 | 40.0000 | -8.0000 | 0.1455 | 0.1495 |
| Bowling Green | 160.0000 | 168.0000 | 8.0000 | -0.0578 | -0.0910 |
| Liberty | 51.0000 | 44.0000 | -7.0000 | 0.1440 | 0.1476 |

(b) exclude incomplete team-games vs (c): largest rank moves (10)

| Team | Rank (c) | Rank policy | Move | EPA/play (c) | EPA/play policy |
|---|---|---|---|---|---|
| Gardner-Webb | 102.0000 | 185.0000 | 83.0000 | 0.0537 | -0.1679 |
| Nebraska | 27.0000 | 53.0000 | 26.0000 | 0.1736 | 0.1378 |
| Bowling Green | 160.0000 | 182.0000 | 22.0000 | -0.0578 | -0.1549 |
| Kansas State | 55.0000 | 34.0000 | -21.0000 | 0.1397 | 0.1603 |
| Maryland | 70.0000 | 91.0000 | 21.0000 | 0.1041 | 0.0719 |
| Marshall | 81.0000 | 62.0000 | -19.0000 | 0.0941 | 0.1156 |
| LSU | 109.0000 | 93.0000 | -16.0000 | 0.0477 | 0.0675 |
| Iowa State | 34.0000 | 19.0000 | -15.0000 | 0.1625 | 0.1945 |
| North Texas | 97.0000 | 110.0000 | 13.0000 | 0.0581 | 0.0392 |
| Portland State | 65.0000 | 76.0000 | 11.0000 | 0.1085 | 0.0944 |

## Reconciliation (findings, not failures)

scoring: 130 of 144,296 plays (v2 scoring vs engine scoring_play). Categories: {'engine_scoring_not_v2': 46, 'v2_scoring_not_engine': 84}.

| Game | Play ID | Category | Type | Text |
|---|---|---|---|---|
| 401281949 | 401281949101877001 | engine_scoring_not_v2 | Field Goal Good | Brandon Ruiz 52 yd FG GOOD |
| 401281949 | 401281949104999901 | engine_scoring_not_v2 | Field Goal Good | Jacob Barnes 46 yd FG Missed |
| 401282049 | 401282049101949401 | engine_scoring_not_v2 | Field Goal Good | Ethan Albertson 38 yd FG GOOD |
| 401282054 | -20382 | engine_scoring_not_v2 | Passing Touchdown | M.Wright pass complete to ETSU 38. Catch made by C.Pierce at ETSU 38. Gain of yards. C.Pierce for yards, TOUCHDOWN. PENALTY on VAN-T.Steen, Ineligible Downfield Pass, 5 yards, accepted. No Play. |
| 401282064 | 401282064101855201 | v2_scoring_not_engine | Kickoff Return Touchdown | Lideatrick Griffin 100 Yd Kickoff Return (Brandon Ruiz Kick) |
| 401282064 | 401282064101855202 | v2_scoring_not_engine | Kickoff Return Touchdown | Trenton Gill kickoff 65 yards, Lideatrick Griffin returns 100 yards to NCS00, TOUCHDOWN (Brandon Ruiz Kick) |
| 401282081 | 401282081101855301 | v2_scoring_not_engine | Kickoff Return Touchdown | Briggs Bourgeois kickoff for 65 yds , Jameson Williams return for 100 yds for a TD, (Will Reichard KICK) |
| 401282081 | 401282081104868301 | v2_scoring_not_engine | Kickoff Return Touchdown | Briggs Bourgeois kickoff for 48 yds , Jameson Williams return for 83 yds for a TD, (Will Reichard KICK) |
| 401282093 | 401282093103886702 | v2_scoring_not_engine | Kickoff Return Touchdown | Kris Abrams-Draine 100 Yd Kickoff Return (Harrison Mevis Kick) |
| 401282101 | -12711 | engine_scoring_not_v2 | Passing Touchdown | C.Bazelak pass complete to NTX 8. Catch made by M.Cooper at NTX 8. Gain of yards. M.Cooper for yards, TOUCHDOWN. PENALTY on MIZ-M.Cooper, Illegal Motion, 5 yards, accepted. No Play. |
| 401282101 | -12844 | v2_scoring_not_engine | Interception | A.Aune pass INTERCEPTED at NTX 40. Intercepted by M.Wingo at NTX 40. M.Wingo for 40 yards, TOUCHDOWN. |
| 401282103 | 401282103103919501 | v2_scoring_not_engine | Kickoff Return Touchdown | Devon Achane 96 Yd Kickoff Return (Seth Small Kick) |
| 401282111 | 401282111104854801 | v2_scoring_not_engine | Fumble Recovery (Own) | Bryce Young run for 6 yds Bryce Young fumbled, forced by Jaylen McCollough, recovered by Alab Bryce Young for a TD, (Will Reichard KICK) |
| 401282126 | 401282126104869501 | v2_scoring_not_engine | Sack | Bo Nix sacked by Jayden Peevy for a loss of 11 yards Bo Nix fumbled, forced by Jayden Peevy, recovered by TexAM Micheal Clemons , return for 0 yards , return for 24 yds, (Zach Calzada pass  to Ainias Smith for Two-Point Conversion) |
| 401282129 | 401282129102924401 | v2_scoring_not_engine | Kickoff Return Touchdown | C. Howard kick for 63 yds,M. Washington return for 98 yds for a TD, (Z. Williams KICK) |
| 401282132 | 401282132103957101 | v2_scoring_not_engine | Sack | Jason Brown sacked for 0 yards (Harrison Mevis KICK) |
| 401282143 | 401282143102988102 | v2_scoring_not_engine | Kickoff Return Touchdown | Velus Jones Jr. 96 Yd Kickoff Return (Chase McGrath Kick) |
| 401282146 | 401282146107330251 | v2_scoring_not_engine | Two Point Pass | Bryce Young pass complete to John Metchie III for Two-Point Conversion |
| 401282146 | 401282146108360259 | v2_scoring_not_engine | Two Point Pass | Bryce Young pass complete to John Metchie III for Two-Point Conversion |
| 401282173 | -21104 | v2_scoring_not_engine | Interception | T.Muskett pass INTERCEPTED at MNM 44. Intercepted by T.Ross at MNM 44. T.Ross for 44 yards, TOUCHDOWN. |
| 401282175 | 401282175101885501 | engine_scoring_not_v2 | Field Goal Good | Ethan Mooney 51 yd FG GOOD |
| 401282178 | 401282178103935801 | v2_scoring_not_engine | Penalty | BETHUNE COOKMAN Penalty, Offsides (Andreas Wyatt) to the BthCk 0 (Gavin Baechle KICK) |
| 401282185 | -17095 | engine_scoring_not_v2 | Punt Return Touchdown | J.Velarde punts yards to MSH 20, Center-NCC. W.Johnson returned punt from the MSH 20. W.Johnson for yards, TOUCHDOWN. PENALTY on MSH-E.Hicks, Illegal Block Above the Waist, 10 yards, accepted. |
| 401282208 | 401282208102929801 | v2_scoring_not_engine | Kickoff Return Touchdown | Michael Hughes kickoff for 62 yds , Rasheen Ali return for 97 yds for a TD, (Shane Ciucci KICK) |
| 401282218 | 401282218103908002 | v2_scoring_not_engine | Kickoff Return Touchdown | Camron Harrell 95 Yd Kickoff Return (Briggs Bourgeois Kick) |
| 401282224 | 401282224103959801 | engine_scoring_not_v2 | Pass Reception | pass complete to Victor Tucker for 9 yds for a 1ST down |
| 401282244 | 401282244102994102 | v2_scoring_not_engine | Kickoff | Cesar Barajas kickoff for 65 yds , LaMareon James return for 100 yds for a TD |
| 401282249 | 401282249101855301 | v2_scoring_not_engine | Kickoff Return Touchdown | Jayden Harrison 99 Yd Kickoff Return (Shane Ciucci Kick) |
| 401282255 | -13492 | v2_scoring_not_engine | Interception | M.Bortenschlager pass INTERCEPTED at FIU 45. Intercepted by Q.Riley at FIU 45. Q.Riley for 45 yards, TOUCHDOWN. |
| 401282264 | -13941 | engine_scoring_not_v2 | Rushing Touchdown | D.Jones rushed to LT End Zone for yards. K.Abney for yards, TOUCHDOWN. The Replay Official reviewed the runner broke the plane and the play was overturned. D.Jones rushed to LT 1 for 14 yards. Tackled by C.Woods at LT 1. |
| 401282270 | 401282270104986001 | v2_scoring_not_engine | Sack | N'Kosi Perry sacked for a loss of 7 yards (Zeke Rankin KICK) |
| 401282272 | 401282272104878304 | v2_scoring_not_engine | Kickoff Return Touchdown | A.J. Brathwaite Jr. 43 Yd Kickoff Return (Brayden Narveson Kick) |
| 401282608 | -10848 | v2_scoring_not_engine | Kickoff Return Touchdown | D.Soos kicks 64 yards from ODU 35 to the WF 1. J.Taylor returns the kickoff. J.Taylor for 99 yards, TOUCHDOWN. |
| 401282610 | -11437 | engine_scoring_not_v2 | Pass Incompletion | J.Yates pass complete to NIL 2. Catch made by K.McGowan at NIL 2. Gain of yards. K.McGowan for yards, TOUCHDOWN. The Replay Official reviewed the pass completion and the play was overturned. J.Yates steps back to pass. J.Yates pass incomplete intended for K.McGowan. |
| 401282611 | -11213 | engine_scoring_not_v2 | Rushing Touchdown | D.Tuggle rushed to SYR 5 for 5 yards. Tackled by M.Jones; J.Simmons at SYR 5. |
| 401282613 | 401282613102967401 | engine_scoring_not_v2 | Field Goal Good | Ethan Chang 42 yd FG GOOD |
| 401282613 | 401282613103919801 | engine_scoring_not_v2 | Field Goal Good | Ethan Chang 36 yd FG GOOD |
| 401282620 | 401282620102939301 | v2_scoring_not_engine | Kickoff Return Touchdown | Jalen Virgil 100 Yd Kickoff Return (Chandler Staton Kick) |
| 401282623 | 401282623104915001 | v2_scoring_not_engine | Kickoff Return Touchdown | CJ Kolodziey kickoff for 61 yds , Travis Levy return for 96 yds for a TD, (Danny Longman KICK) |
| 401282642 | -17735 | engine_scoring_not_v2 | Passing Touchdown | T.Van Dyke pass complete to CCSU 43. Catch made by C.Rambo at CCSU 43. Gain of yards. C.Rambo for yards, TOUCHDOWN. The Replay Official reviewed the runner was in bounds and the play was overturned. T.Van Dyke pass complete to CCSU 43. Catch made by C.Rambo at CCSU 43. Gain of 42 yards. Tackled by CCSU at CCSU 1. |
| 401282653 | 401282653104997301 | engine_scoring_not_v2 | Pass Reception | pass complete to  for 19 yds for a 1ST down |
| 401282674 | 401282674101878701 | engine_scoring_not_v2 | Pass Reception | Kenny Pickett pass complete to Taysir Mack for 23 yds for a 1ST down pass complete to Taysir Mack for 24 yds for a 1ST down |
| 401282678 | 401282678102885102 | v2_scoring_not_engine | Kickoff Return Touchdown | Jaylen Stinson 86 Yd Kickoff Return (Charlie Ham Kick) |
| 401282684 | 401282684101855402 | v2_scoring_not_engine | Kickoff | B.T. Potter kickoff for 64 yds , Brian Brewton return for 99 yds for a TD |
| 401282686 | 401282686101875302 | v2_scoring_not_engine | Kickoff | Stephen Ruiz kickoff for 63 yds , Jahmyr Gibbs return for 98 yds for a TD |
| 401282690 | 401282690103855201 | v2_scoring_not_engine | Kickoff | Ivan Mora kickoff for 65 yds , Zonovan Knight return for 100 yds for a TD (Christopher Dunn KICK) |
| 401282695 | 401282695102969802 | v2_scoring_not_engine | Kickoff Return Touchdown | Zonovan Knight 97 Yd Kickoff Return (Christopher Dunn Kick) |
| 401282698 | 401282698102936001 | v2_scoring_not_engine | Kickoff Return Touchdown | Brendan Farrell kickoff for 63 yds , Israel Abanikanda return for 98 yds for a TD, (Sam Scarton KICK) |
| 401282701 | 401282701101917402 | v2_scoring_not_engine | Kickoff | Andres Borregales kickoff for 59 yds , Jaylen Stinson return for 94 yds for a TD |
| 401282707 | 401282707104859801 | v2_scoring_not_engine | Kickoff Return Touchdown | Chris Tyree 96 Yd Kickoff Return (Jonathan Doerer Kick) |

First 50 of 130 shown; the JSON lists every one.

turnover: 2,171 of 144,296 plays (v2 turnover/interception_turnover/fumble_turnover vs engine turnover/turnover_vec). Categories: {'engine_turnover_not_v2': 2171}.

| Game | Play ID | Category | Type | Text |
|---|---|---|---|---|
| 401281942 | 401281942102865001 | engine_turnover_not_v2 | Sack | D'Eriq King sacked by Christopher Allen for a loss of 3 yards to the MiaFl 33 D'Eriq King fumbled, forced by Christopher Allen, recovered by Alab Phidarian Mathis , return for 0 yards |
| 401281942 | 401281942103898001 | engine_turnover_not_v2 | Rush | D'Eriq King run for no gain to the Alab 1 |
| 401281942 | 401281942103968001 | engine_turnover_not_v2 | Sack | Bryce Young sacked by Chantz Williams for a loss of 9 yards to the Alab 25 Bryce Young fumbled, forced by Chantz Williams, recovered by MiaFl Jordan Miller , return for 0 yards |
| 401281943 | -418 | engine_turnover_not_v2 | Field Goal Missed | Collin Riccitelli 36 yard field goal is MISSED. |
| 401281943 | -424 | engine_turnover_not_v2 | Blocked Punt | Reid Bauer punt is blocked by Kenneth Orji. Plae Wyatt RETURNED from Ark21 for no gain. |
| 401281943 | -483 | engine_turnover_not_v2 | Rush | KJ Jefferson rush to Rice44 for 1 yard |
| 401281943 | -501 | engine_turnover_not_v2 | Rush | Jordan Myers rush to Ark19 for -1 yards |
| 401281944 | 401281944101999904 | engine_turnover_not_v2 | Rush | Anthony Williams Jr. run for no gain to the Akron 34 |
| 401281945 | 401281945101999401 | engine_turnover_not_v2 | Fumble Recovery (Own) | N'Kosi Perry sacked by Zachary Carter for a loss of 8 yards to the Fla 49 N'Kosi Perry fumbled, recovered by Fla Gervon Dexter , return for 0 yards |
| 401281945 | 401281945102928401 | engine_turnover_not_v2 | Rush | Javion Posey run for no gain to the Fla 47 |
| 401281945 | 401281945102966201 | engine_turnover_not_v2 | Rush | Emory Jones run for 2 yds to the FlAtl 2 |
| 401281945 | 401281945102998801 | engine_turnover_not_v2 | Pass Incompletion | N'Kosi Perry pass incomplete to Brandon Robinson |
| 401281946 | 401281946102858001 | engine_turnover_not_v2 | Field Goal Missed | Jack Podlesny 36 yd FG MISSED |
| 401281946 | 401281946104955101 | engine_turnover_not_v2 | Pass Incompletion | D.J. Uiagalelei pass incomplete to E.J. Williams |
| 401281947 | 401281947104904901 | engine_turnover_not_v2 | Sack | Beau Allen sacked by Quincy Ledet Jr. for a loss of 10 yards to the LaMon 41 Beau Allen fumbled, recovered by LaMon Ty Shelby , return for 0 yards |
| 401281948 | 401281948101905901 | engine_turnover_not_v2 | Fumble Recovery (Own) | Max Johnson run for 1 yd to the LSU 44 Max Johnson Max Johnson fumbled, forced by Mitchell Agude, recovered by LSU Tyrion Davis-Price |
| 401281949 | 401281949101977901 | engine_turnover_not_v2 | Rush | Marcus Williams Jr. run for loss of 11 yds to the LaTch 33. Fumble by Williams. Recovered by Miss. St |
| 401281949 | 401281949102884706 | engine_turnover_not_v2 | Rush | Jo'quavious Marks run for 8 yds to the LaTch 40 for a 1ST down Fumble by Marks. Recovered by LAT |
| 401281949 | 401281949102985701 | engine_turnover_not_v2 | Fumble Recovery (Own) | Will Rogers sacked by Ben Bell for a loss of 2 yards to the MisSt 39 Will Rogers fumbled, recovered by LaTch Levi Bell , return for 0 yards |
| 401281950 | 401281950103877401 | engine_turnover_not_v2 | Pass Incompletion | Connor Bazelak pass incomplete |
| 401281951 | 401281951101995001 | engine_turnover_not_v2 | Blocked Punt | punt blocked by blocked by |
| 401281951 | 401281951102986601 | engine_turnover_not_v2 | Blocked Punt | punt blocked by blocked by |
| 401281952 | 401281952103969301 | engine_turnover_not_v2 | Pass Incompletion | Matt McDonald pass incomplete to Andrew Bench |
| 401281952 | 401281952103984401 | engine_turnover_not_v2 | Rush | Jabari Small run for 1 yd to the BwGrn 35 |
| 401281952 | 401281952104857701 | engine_turnover_not_v2 | Fumble Recovery (Own) | Joe Milton III sacked by Darren Anders for a loss of 12 yards to the Tenn 42 Joe Milton III fumbled, recovered by BwGrn Darren Anders , return for 0 yards |
| 401281952 | 401281952104869501 | engine_turnover_not_v2 | Pass Reception | Matt McDonald pass complete to Terion Stewart for no gain to the Tenn 33 |
| 401282049 | 401282049103905901 | engine_turnover_not_v2 | Pass Incompletion | Jonah Johnson pass incomplete to Isaiah Garcia-Castaneda |
| 401282049 | 401282049104878701 | engine_turnover_not_v2 | Pass Incompletion | Calvin Brownholtz pass incomplete to Miles Banks |
| 401282049 | 401282049104924501 | engine_turnover_not_v2 | Pass Incompletion | Weston Eget pass incomplete to Juwaun Price |
| 401282049 | 401282049104955401 | engine_turnover_not_v2 | Rush | Weston Eget run for 19 yds to the UTEP 6 |
| 401282049 | 401282049104984801 | engine_turnover_not_v2 | Pass Incompletion | Weston Eget pass incomplete to Dominic Gicinto |
| 401282050 | 401282050102976201 | engine_turnover_not_v2 | Blocked Punt | Jack Dawson punt blocked by Grayson Cash, recovered by Cash at the JaxSt 15 |
| 401282050 | 401282050104909401 | engine_turnover_not_v2 | Field Goal Missed | Matt Quinn 52 yd FG MISSED |
| 401282050 | 401282050104927102 | engine_turnover_not_v2 | Pass Incompletion | Zerrick Cooper pass incomplete |
| 401282052 | 401282052103965801 | engine_turnover_not_v2 | Pass Incompletion | Gunnar Holmberg pass incomplete |
| 401282053 | 401282053102879201 | engine_turnover_not_v2 | Rush | Devon Achane run for a loss of 1 yard to the KntSt 30 |
| 401282053 | 401282053104968101 | engine_turnover_not_v2 | Field Goal Missed | Andrew Glass 25 yd FG MISSED |
| 401282053 | 401282053104999602 | engine_turnover_not_v2 | Field Goal Missed | Andrew Glass 24 Yard Field Goal Missed |
| 401282054 | -20311 | engine_turnover_not_v2 | Rush | J.Saylors rushed to VAN 40 for 0 yards. Tackled by N.Clifton at VAN 40. |
| 401282054 | -20386 | engine_turnover_not_v2 | Pass Incompletion | M.Wright steps back to pass. M.Wright pass incomplete intended for W.Sheppard. |
| 401282055 | 401282055101937401 | engine_turnover_not_v2 | Rush | Malik Cunningham run for a loss of 2 yards to the Miss 41 |
| 401282055 | 401282055102995501 | engine_turnover_not_v2 | Rush | Hassan Hall run for a loss of 6 yards to the Miss 25 Hassan Hall fumbled, recovered by Miss |
| 401282056 | 401282056101936001 | engine_turnover_not_v2 | Blocked Punt | TEAM punt blocked by Chris Braswell, Jase McClellan return for 33 yds for a TD, (Will Reichard KICK) |
| 401282057 | 401282057102865601 | engine_turnover_not_v2 | Field Goal Missed | Cameron Dicker 52 yd FG MISSED |
| 401282057 | 401282057102915001 | engine_turnover_not_v2 | Blocked Punt | Cameron Dicker punt blocked by Jake Yurachek blocked by Jake Yurachek |
| 401282057 | 401282057103938601 | engine_turnover_not_v2 | Rush | Bijan Robinson run for a loss of 1 yard to the Texas 42 |
| 401282057 | 401282057103979901 | engine_turnover_not_v2 | Sack | Hudson Card sacked by Zach Williams for a loss of 7 yards to the Texas 26 Hudson Card fumbled, recovered by Ark , return for 6 yds to the Texas 26 |
| 401282058 | 401282058101938201 | engine_turnover_not_v2 | Blocked Punt | Aubrey Grace punt blocked by Barton Lester blocked by Barton Lester |
| 401282058 | 401282058102938501 | engine_turnover_not_v2 | Blocked Field Goal Touchdown | Nehemiah Pritchett 80 Yd Return of Blocked Field Goal (Anders Carlson Kick) |
| 401282058 | 401282058102986301 | engine_turnover_not_v2 | Sack | Bo Nix sacked by Joshua Long for a loss of 4 yards to the AlbSt 36 Bo Nix fumbled, forced by Joshua Long, recovered by AlbSt Nicholas Terry , return for 0 yards |

First 50 of 2,171 shown; the JSON lists every one.

possession_change: 18,476 of 144,296 plays (v2 offense differs from next play's within the game (ordered by drive_number, play_number, source_play_id) vs engine change_of_pos_team). Categories: {'engine_change_not_v2_offense': 8690, 'v2_offense_change_not_engine': 9786}.

| Game | Play ID | Category | Type | Text |
|---|---|---|---|---|
| 401281942 | 401281942101849902 | v2_offense_change_not_engine | Kickoff | Andres Borregales kickoff for 65 yds for a touchback |
| 401281942 | 401281942101879201 | engine_change_not_v2_offense | Passing Touchdown | John Metchie III 37 Yd pass from Bryce Young (Will Reichard Kick) |
| 401281942 | 401281942101879203 | v2_offense_change_not_engine | Kickoff | Will Reichard kickoff for 65 yds for a touchback |
| 401281942 | 401281942101956001 | engine_change_not_v2_offense | Field Goal Good | Will Reichard 38 yd FG GOOD |
| 401281942 | 401281942101956002 | v2_offense_change_not_engine | Kickoff | Will Reichard kickoff for 65 yds for a touchback |
| 401281942 | 401281942102858701 | engine_change_not_v2_offense | Passing Touchdown | Bryce Young pass complete to Cameron Latu for 9 yds for a TD, (Will Reichard KICK) |
| 401281942 | 401281942102858703 | v2_offense_change_not_engine | Kickoff | Will Reichard kickoff for 65 yds for a touchback |
| 401281942 | 401281942102886601 | engine_change_not_v2_offense | Field Goal Good | Will Reichard 51 yd FG GOOD |
| 401281942 | 401281942102886602 | v2_offense_change_not_engine | Kickoff | Will Reichard kickoff for 65 yds for a touchback |
| 401281942 | 401281942102934401 | engine_change_not_v2_offense | Passing Touchdown | Bryce Young pass complete to Cameron Latu for 25 yds for a TD, (Will Reichard KICK) |
| 401281942 | 401281942102934403 | v2_offense_change_not_engine | Kickoff | Will Reichard kickoff for 65 yds for a touchback ALABAMA Penalty, Defensive Offside (-5 Yards) |
| 401281942 | 401281942102999902 | v2_offense_change_not_engine | End of Half | End of 2nd Quarter |
| 401281942 | 401281942103849901 | v2_offense_change_not_engine | Kickoff | Will Reichard kickoff for 65 yds for a touchback |
| 401281942 | 401281942103907001 | engine_change_not_v2_offense | Passing Touchdown | Bryce Young pass complete to Jameson Williams for 94 yds for a TD, (Will Reichard KICK) |
| 401281942 | 401281942103907004 | v2_offense_change_not_engine | Kickoff | Will Reichard kickoff for 50 yds for a touchback |
| 401281942 | 401281942103929801 | engine_change_not_v2_offense | Rushing Touchdown | Trey Sanders run for 20 yds for a TD, (Will Reichard KICK) |
| 401281942 | 401281942103929803 | v2_offense_change_not_engine | Kickoff | Jack Martin kickoff for 65 yds for a touchback |
| 401281942 | 401281942103948101 | engine_change_not_v2_offense | Passing Touchdown | D'Eriq King pass complete to Xavier Restrepo for 29 yds for a TD, (Andres Borregales KICK) |
| 401281942 | 401281942103948103 | v2_offense_change_not_engine | Kickoff | Andres Borregales kickoff for 61 yds , Jahleel Billingsley return for 17 yds to the Alab 21 |
| 401281942 | 401281942103996901 | engine_change_not_v2_offense | Field Goal Good | Andres Borregales 28 yd FG GOOD |
| 401281942 | 401281942103996902 | v2_offense_change_not_engine | Kickoff | Andres Borregales kickoff for 65 yds for a touchback |
| 401281942 | 401281942104924701 | engine_change_not_v2_offense | Field Goal Good | Will Reichard 40 yd FG GOOD |
| 401281942 | 401281942104924702 | v2_offense_change_not_engine | Kickoff | Jack Martin kickoff for 62 yds |
| 401281943 | -379 | v2_offense_change_not_engine | Kickoff Return (Offense) | Christian VanSickle kicks 65 yards from Rice35 to Ark0, LaDarrius Bishop returns to Ark28 for 28 yards. LaDarrius Bishop FUMBLES (FF-Isaiah Richardson), recovered at Ark28 by Austin Nix RETURNED for 0 yards. |
| 401281943 | -397 | engine_change_not_v2_offense | Rushing Touchdown | KJ Jefferson rush for 34 yards for a TOUCHDOWN Cam Little extra point is GOOD. |
| 401281943 | -398 | v2_offense_change_not_engine | Kickoff | Vito Calvaruso kicks 65 yards from Ark35 to Rice0, TOUCHBACK. |
| 401281943 | -431 | engine_change_not_v2_offense | Field Goal Good | Collin Riccitelli 25 yard field goal is GOOD. |
| 401281943 | -432 | v2_offense_change_not_engine | Kickoff Return (Offense) | Christian VanSickle kicks 59 yards from Rice35 to Ark6, LaDarrius Bishop returns to Ark23 for 17 yards |
| 401281943 | -456 | engine_change_not_v2_offense | Rushing Touchdown | Jordan Myers rush for 1 yard for a TOUCHDOWN Collin Riccitelli extra point is GOOD. |
| 401281943 | -457 | v2_offense_change_not_engine | Kickoff Return (Offense) | Christian VanSickle kicks 65 yards from Rice35 to Ark0, LaDarrius Bishop returns to Ark21 for 21 yards |
| 401281943 | -470 | engine_change_not_v2_offense | Rush | Trelon Smith rush to Ark27 for 7 yards |
| 401281943 | -471 | engine_change_not_v2_offense | End of Half | End of Half. |
| 401281943 | -472 | v2_offense_change_not_engine | Kickoff | Vito Calvaruso kicks 65 yards from Ark35 to Rice0, TOUCHBACK. |
| 401281943 | -485 | engine_change_not_v2_offense | Passing Touchdown | Wiley Green pass to August Pitre III for 41 yards for a TOUCHDOWN Collin Riccitelli extra point is GOOD. |
| 401281943 | -486 | v2_offense_change_not_engine | Kickoff Return (Offense) | Christian VanSickle kicks 64 yards from Rice35 to Ark1, LaDarrius Bishop returns to Ark43 for 42 yards |
| 401281943 | -492 | engine_change_not_v2_offense | Rushing Touchdown | KJ Jefferson rush for 5 yards for a TOUCHDOWN Cam Little extra point is GOOD. |
| 401281943 | -493 | v2_offense_change_not_engine | Kickoff | Vito Calvaruso kicks 65 yards from Ark35 to Rice0, TOUCHBACK. |
| 401281943 | -512 | engine_change_not_v2_offense | Field Goal Good | Cam Little 34 yard field goal is GOOD. |
| 401281943 | -513 | v2_offense_change_not_engine | Kickoff Return (Offense) | Vito Calvaruso kicks 62 yards from Ark35 to Rice3, Jordan Myers returns to Rice19 for 16 yards |
| 401281943 | -526 | engine_change_not_v2_offense | Rushing Touchdown | Trelon Smith rush for 2 yards for a TOUCHDOWN Cam Little extra point is GOOD. |
| 401281943 | -527 | v2_offense_change_not_engine | Kickoff | Vito Calvaruso kicks 65 yards from Ark35 to Rice0, TOUCHBACK. |
| 401281943 | -551 | engine_change_not_v2_offense | Passing Touchdown | KJ Jefferson pass to Tyson Morris for 9 yards for a TOUCHDOWN Cam Little extra point is GOOD. |
| 401281943 | -552 | v2_offense_change_not_engine | Kickoff | Vito Calvaruso kicks 65 yards from Ark35 to Rice0, TOUCHBACK. |
| 401281943 | -564 | engine_change_not_v2_offense | Rushing Touchdown | Dominique Johnson rush for 3 yards for a TOUCHDOWN Cam Little extra point is GOOD. |
| 401281943 | -565 | v2_offense_change_not_engine | Kickoff | Vito Calvaruso kicks 65 yards from Ark35 to Rice0, TOUCHBACK. |
| 401281944 | 401281944101849903 | v2_offense_change_not_engine | Kickoff | Anders Carlson kickoff for 65 yds for a touchback |
| 401281944 | 401281944101849909 | v2_offense_change_not_engine | Pass Reception | Kato Nelson pass complete to Jr.  George Qualls for 7 yds to the Akron 33 |
| 401281944 | 401281944101849912 | v2_offense_change_not_engine | Kickoff | Anders Carlson kickoff for 65 yds for a touchback |
| 401281944 | 401281944101907601 | engine_change_not_v2_offense | Punt | Ethan Slike punt for 47 yds |
| 401281944 | 401281944101907607 | engine_change_not_v2_offense | Pass Reception | Bo Nix pass complete to Shedrick Jackson for 9 yds to the Akron 32 for a 1ST down |

First 50 of 18,476 shown; the JSON lists every one.
