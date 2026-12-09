# EPA pilot, 2021 week5

_small sample: descriptive only_

Games: 61. Plays: 10,415. Hard checks passed: **True**.

## Hard checks

| Check | Passed |
|---|---|
| companion_keys | True |
| identity | True |
| ppa_exact | True |
| r_parity | True |

Identity: v2-only rows 0 (expected 0); differing cells outside the collided sequence: {}.

## Coverage counts

all plays (10,415)

| Category | Plays |
|---|---|
| both | 8232 |
| ppa_only | 26 |
| epa_only | 2030 |
| neither | 127 |

| EPA missing reason | both | ppa_only | epa_only | neither |
|---|---|---|---|---|
| missing_input:play_text | 0 | 16 | 0 | 0 |
| none | 8232 | 0 | 2030 | 0 |
| not_a_play | 0 | 0 | 0 | 125 |
| overtime | 0 | 10 | 0 | 2 |

| PPA missing reason | both | ppa_only | epa_only | neither |
|---|---|---|---|---|
| none | 8232 | 26 | 0 | 0 |
| provider_missing_ppa | 0 | 0 | 2030 | 127 |

eligible plays (7,633)

| Category | Plays |
|---|---|
| both | 7601 |
| ppa_only | 16 |
| epa_only | 16 |
| neither | 0 |

| EPA missing reason | both | ppa_only | epa_only | neither |
|---|---|---|---|---|
| missing_input:play_text | 0 | 16 | 0 | 0 |
| none | 7601 | 0 | 16 | 0 |

| PPA missing reason | both | ppa_only | epa_only | neither |
|---|---|---|---|---|
| none | 7601 | 16 | 0 | 0 |
| provider_missing_ppa | 0 | 0 | 16 | 0 |

## Disagreement (EPA minus PPA, eligible plays with both)

| Group | n | mean | median | p5 | p95 | mean_abs |
|---|---|---|---|---|---|---|
| overall | 7601 | -0.1234 | -0.0633 | -1.0497 | 0.7344 | 0.4234 |
| down: 1 | 3377 | 0.0091 | 0.0097 | -0.5927 | 0.6879 | 0.3161 |
| down: 2 | 2483 | -0.1168 | -0.0906 | -0.8790 | 0.6807 | 0.3784 |
| down: 3 | 1543 | -0.4202 | -0.4775 | -1.3241 | 0.7463 | 0.6645 |
| down: 4 | 198 | -0.1531 | 0.0395 | -2.3838 | 1.3455 | 0.9398 |
| distance_bucket: 1-3 | 965 | -0.1582 | -0.0682 | -1.3162 | 0.8111 | 0.5442 |
| distance_bucket: 4-6 | 1049 | -0.1725 | -0.0834 | -1.1711 | 0.7373 | 0.4807 |
| distance_bucket: 7-10 | 4788 | -0.0780 | -0.0393 | -0.9045 | 0.6822 | 0.3698 |
| distance_bucket: 11+ | 799 | -0.2893 | -0.2554 | -1.2180 | 0.7737 | 0.5237 |
| field_position: unknown | 7601 | -0.1234 | -0.0633 | -1.0497 | 0.7344 | 0.4234 |
| clock_bucket: Q1 >=10 | 819 | -0.1180 | -0.0496 | -1.0384 | 0.6313 | 0.3748 |
| clock_bucket: Q1 5-10 | 576 | -0.1233 | -0.0714 | -1.0049 | 0.7031 | 0.4059 |
| clock_bucket: Q1 2-5 | 350 | -0.1558 | -0.0854 | -1.0539 | 0.7378 | 0.4369 |
| clock_bucket: Q1 <2 | 302 | -0.1064 | -0.0698 | -0.9060 | 0.7072 | 0.3813 |
| clock_bucket: Q2 >=10 | 770 | -0.1216 | -0.0588 | -1.0563 | 0.7121 | 0.4157 |
| clock_bucket: Q2 5-10 | 591 | -0.1525 | -0.0870 | -0.9613 | 0.6306 | 0.3941 |
| clock_bucket: Q2 2-5 | 385 | -0.1264 | -0.0800 | -0.9571 | 0.7235 | 0.4161 |
| clock_bucket: Q2 <2 | 436 | -0.0519 | 0.0059 | -1.2430 | 1.0087 | 0.5664 |
| clock_bucket: Q3 >=10 | 712 | -0.1392 | -0.0728 | -1.0311 | 0.5996 | 0.3846 |
| clock_bucket: Q3 5-10 | 552 | -0.1494 | -0.0733 | -1.0616 | 0.6389 | 0.4216 |
| clock_bucket: Q3 2-5 | 313 | -0.1738 | -0.0483 | -0.9876 | 0.6146 | 0.4190 |
| clock_bucket: Q3 <2 | 205 | -0.0603 | -0.0317 | -1.0923 | 0.9058 | 0.4610 |
| clock_bucket: Q4 >=10 | 560 | -0.1048 | -0.0581 | -0.9667 | 0.8253 | 0.4319 |
| clock_bucket: Q4 5-10 | 453 | -0.1381 | -0.0609 | -0.9489 | 0.6523 | 0.3899 |
| clock_bucket: Q4 2-5 | 333 | -0.1373 | -0.1268 | -0.9873 | 0.7296 | 0.4338 |
| clock_bucket: Q4 <2 | 244 | -0.0548 | 0.0545 | -1.7185 | 1.1275 | 0.6328 |
| turnover_type: interception | 90 | -1.5010 | -1.6378 | -4.3972 | 1.3495 | 2.0359 |
| turnover_type: fumble | 19 | -2.2047 | -1.8291 | -5.2693 | 0.1757 | 2.3208 |
| turnover_type: turnover_on_downs | 83 | -0.8652 | -0.7509 | -2.6428 | 0.9323 | 1.1436 |
| turnover_type: none | 7409 | -0.0930 | -0.0586 | -0.9616 | 0.7275 | 0.3909 |

## Largest disagreements (top 25 by |EPA - PPA|)

| # | Game | Play ID | EPA-PPA | Before | After | EP before | EP after | EPA | After rule | Next play | Type | PPA | Text |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 401308835 | -20036 | 7.5371 | TimeSecsRem=1018.0, down=2.0, distance=9.0, yards_to_goal=77.0, pos_score_diff_start=-4.0 | new_TimeSecsRem=1006.0, new_down=1.0, new_distance=10.0, new_yardline=82.0, new_pos_score_diff_start=-4.0 | -0.1909 | 7.0000 | 7.1909 | fixed_offense_score |  | Pass Incompletion | -0.3461 | D.Richardson pass complete to CMC 23. Catch made by R.Simmons at CMC 23. Gain of yards. R.Simmons for yards, TOUCHDOWN. PENALTY on CMC-J.Wilson, Ineligible Downfield Pass, 5 yards, accepted. No Play. |
| 2 | 401287915 | 401287915103897002 | -5.8821 | TimeSecsRem=1529.0, down=1.0, distance=10.0, yards_to_goal=29.0, pos_score_diff_start=-6.0 | new_TimeSecsRem=1511.0, new_down=1.0, new_distance=10.0, new_yardline=66.0, new_pos_score_diff_start=6.0 | 3.9392 | -1.9890 | -5.9282 | model_after_state_sign_flipped |  | Sack | -0.0461 | Max Duggan sacked by Anthony Cook for a loss of 16 yards to the Texas 49 Max Duggan fumbled, recovered by Texas Anthony Cook , return for 0 yards , return for 4 yds to the Texas 49 |
| 3 | 401282729 | 401282729101965801 | -5.6825 | TimeSecsRem=1121.0, down=2.0, distance=10.0, yards_to_goal=80.0, pos_score_diff_start=7.0 | new_TimeSecsRem=1090.0, new_down=1.0, new_distance=10.0, new_yardline=13.0, new_pos_score_diff_start=-7.0 | 0.9804 | -4.7574 | -5.7378 | model_after_state_sign_flipped |  | Pass Interception Return | -0.0553 | Sean Clifford pass intercepted Raheem Layne II return for 23 yds to the PnSt 13 |
| 4 | 401282217 | 401282217101868001 | -5.6825 | TimeSecsRem=1699.0, down=1.0, distance=20.0, yards_to_goal=70.0, pos_score_diff_start=0.0 | new_TimeSecsRem=1495.0, new_down=1.0, new_distance=10.0, new_yardline=12.0, new_pos_score_diff_start=-0.0 | 0.8876 | -5.0931 | -5.9806 | model_after_state_sign_flipped |  | Fumble Recovery (Opponent) | -0.2981 | D.J. Mack Jr. pass complete to Ali Jennings III for 17 yds D.J. Mack Jr. fumbled, recovered by UTEP Dy'vonne Inyang  Dy'vonne Inyang fumbled, recovered by UTEP Walter Neil |
| 5 | 401282646 | 401282646103898001 | -5.5524 | TimeSecsRem=1519.0, down=1.0, distance=10.0, yards_to_goal=79.0, pos_score_diff_start=12.0 | new_TimeSecsRem=1515.0, new_down=1.0, new_distance=10.0, new_yardline=18.0, new_pos_score_diff_start=-12.0 | 1.8097 | -4.4122 | -6.2219 | model_after_state_sign_flipped |  | Pass Interception Return | -0.6695 | Brennan Armstrong pass intercepted Corey Flagg Jr. return for 9 yds to the Virg 18 |
| 6 | 401282219 | 401282219102866401 | -5.5184 | TimeSecsRem=815.0, down=1.0, distance=10.0, yards_to_goal=80.0, pos_score_diff_start=4.0 | new_TimeSecsRem=815.0, new_down=1.0, new_distance=10.0, new_yardline=32.0, new_pos_score_diff_start=-4.0 | 0.8755 | -3.7762 | -4.6516 | model_after_state_sign_flipped |  | Fumble Recovery (Own) | 0.8667 | Chris Reynolds pass complete to Grant DuBose for 12 yds Grant DuBose fumbled, forced by Sydney Brown, recovered by Illin Kerby Joseph |
| 7 | 401287913 | 401287913101915401 | -5.2234 | TimeSecsRem=1425.0, down=1.0, distance=10.0, yards_to_goal=13.0, pos_score_diff_start=0.0 | new_TimeSecsRem=1418.0, new_down=1.0, new_distance=10.0, new_yardline=19.0, new_pos_score_diff_start=-0.0 | 5.0055 | -4.6790 | -9.6845 | model_after_state_sign_flipped |  | Fumble Recovery (Opponent) | -4.4611 | Jacardia Wright run for 2 yds to the Okla 11 Jacardia Wright fumbled, recovered by Okla , return for 70 yds to the KanSt 19 |
| 8 | 401309615 | -12481 | -5.0910 | TimeSecsRem=1077.0, down=1.0, distance=10.0, yards_to_goal=51.0, pos_score_diff_start=8.0 | new_TimeSecsRem=1058.0, new_down=1.0, new_distance=10.0, new_yardline=55.0, new_pos_score_diff_start=-8.0 | 3.0208 | -1.7169 | -4.7378 | model_after_state_sign_flipped |  | Rush | 0.3532 | M.Johnson rushed to SAB 45 for 6 yards. M.Johnson FUMBLES, forced by K.Brown. Fumble RECOVERED by SAB-C.Henderson at SAB 45. Tackled by ULL at SAB 45. |
| 9 | 401282094 | 401282094104918201 | -4.9223 | TimeSecsRem=497.0, down=3.0, distance=6.0, yards_to_goal=36.0, pos_score_diff_start=-6.0 | new_TimeSecsRem=497.0, new_down=1.0, new_distance=10.0, new_yardline=72.0, new_pos_score_diff_start=6.0 | 2.2960 | -1.2126 | -3.5086 | model_after_state_sign_flipped |  | Fumble Recovery (Own) | 1.4136 | Taylor Powell pass complete to Reggie Todd for 8 yds Reggie Todd fumbled, forced by Jaylan Foster, recovered by SCaro Zacch Pickens |
| 10 | 401309562 | 401309562103948201 | -4.7253 | TimeSecsRem=1217.0, down=1.0, distance=10.0, yards_to_goal=68.0, pos_score_diff_start=0.0 | new_TimeSecsRem=1217.0, new_down=1.0, new_distance=10.0, new_yardline=34.0, new_pos_score_diff_start=-0.0 | 1.5703 | -3.7387 | -5.3089 | model_after_state_sign_flipped |  | Fumble Recovery (Own) | -0.5837 | Matt McDonald pass complete to Levi Gazarek for 2 yds Levi Gazarek fumbled, forced by Nico Bolden, recovered by KntSt CJ West |
| 11 | 401286302 | 401286302102954503 | -4.6126 | TimeSecsRem=294.0, down=1.0, distance=10.0, yards_to_goal=58.0, pos_score_diff_start=-10.0 | new_TimeSecsRem=256.0, new_down=1.0, new_distance=10.0, new_yardline=5.0, new_pos_score_diff_start=10.0 | 1.6857 | -5.3651 | -7.0509 | model_after_state_sign_flipped |  | Pass Interception Return | -2.4383 | Brady Olson pass intercepted Nate Bauer return for 41 yds to the UMass 5 |
| 12 | 401282708 | 401282708102867801 | -4.6076 | TimeSecsRem=801.0, down=3.0, distance=7.0, yards_to_goal=75.0, pos_score_diff_start=0.0 | new_TimeSecsRem=791.0, new_down=1.0, new_distance=10.0, new_yardline=8.0, new_pos_score_diff_start=-0.0 | -0.5405 | -5.1346 | -4.5941 | model_after_state_sign_flipped |  | Pass Interception Return | 0.0135 | Tyler Buchner pass intercepted Deshawn Pace return for 27 yds to the NDame 8 |
| 13 | 401286302 | 401286302102987405 | -4.4884 | TimeSecsRem=85.0, down=2.0, distance=8.0, yards_to_goal=73.0, pos_score_diff_start=-24.0 | new_TimeSecsRem=49.0, new_down=1.0, new_distance=10.0, new_yardline=7.0, new_pos_score_diff_start=24.0 | 0.2910 | -4.6670 | -4.9580 | model_after_state_sign_flipped |  | Pass Interception Return | -0.4696 | Garrett Dzuro pass intercepted for a 1ST down Dyontae Johnson return for 27 yds to the MASS 46 for a 1ST down TOLEDO Penalty, personal foul (8 Yards) to the UMass 7 for a 1ST down |
| 14 | 401309866 | 401309866101936801 | -4.4056 | TimeSecsRem=1291.0, down=3.0, distance=1.0, yards_to_goal=55.0, pos_score_diff_start=3.0 | new_TimeSecsRem=1291.0, new_down=1.0, new_distance=10.0, new_yardline=27.0, new_pos_score_diff_start=-3.0 | 2.0585 | -4.1457 | -6.2041 | model_after_state_sign_flipped |  | Fumble Recovery (Opponent) | -1.7985 | run for a loss of 18 yards to the UCLA 27 fumbled, recovered by ArzSt Michael Matus |
| 15 | 401287915 | 401287915101964102 | -4.3518 | TimeSecsRem=1138.0, down=2.0, distance=9.0, yards_to_goal=53.0, pos_score_diff_start=-3.0 | new_TimeSecsRem=1120.0, new_down=1.0, new_distance=10.0, new_yardline=23.0, new_pos_score_diff_start=3.0 | 1.8208 | -4.4250 | -6.2458 | model_after_state_sign_flipped |  | Fumble Recovery (Opponent) | -1.8940 | Derius Davis run for a loss of 9 yards to the TCU 23 Derius Davis fumbled, recovered by Texas D'Shawn Jamison  , return for 15 yds to the TCU 23 |
| 16 | 401287914 | 401287914103916201 | -4.2857 | TimeSecsRem=1417.0, down=3.0, distance=4.0, yards_to_goal=72.0, pos_score_diff_start=14.0 | new_TimeSecsRem=1395.0, new_down=1.0, new_distance=10.0, new_yardline=31.0, new_pos_score_diff_start=-14.0 | 1.3151 | -3.2329 | -4.5480 | model_after_state_sign_flipped |  | Pass Interception Return | -0.2623 | Spencer Sanders pass intercepted Dillon Doyle return for 5 yds to the OKSt 31 |
| 17 | 401282216 | 401282216103968901 | -4.2854 | TimeSecsRem=1090.0, down=2.0, distance=8.0, yards_to_goal=85.0, pos_score_diff_start=14.0 | new_TimeSecsRem=1090.0, new_down=1.0, new_distance=10.0, new_yardline=32.0, new_pos_score_diff_start=-14.0 | 1.1473 | -3.1809 | -4.3282 | model_after_state_sign_flipped |  | Interception | -0.0427 | Chase Cunningham pass intercepted |
| 18 | 401282091 | 401282091104865401 | -4.1883 | TimeSecsRem=825.0, down=2.0, distance=14.0, yards_to_goal=70.0, pos_score_diff_start=-3.0 | new_TimeSecsRem=819.0, new_down=1.0, new_distance=10.0, new_yardline=29.0, new_pos_score_diff_start=3.0 | 0.3296 | -4.0276 | -4.3571 | model_after_state_sign_flipped |  | Pass Interception Return | -0.1689 | Emory Jones pass intercepted J.J. Weaver return for 20 yds to the Fla 29 |
| 19 | 401301013 | 401301013103964203 | -4.1316 | TimeSecsRem=1137.0, down=3.0, distance=2.0, yards_to_goal=90.0, pos_score_diff_start=-6.0 | new_TimeSecsRem=1075.0, new_down=1.0, new_distance=10.0, new_yardline=10.0, new_pos_score_diff_start=6.0 | -1.0665 | -5.1695 | -4.1031 | model_after_state_sign_flipped |  | Fumble Recovery (Opponent) | 0.0285 | Tai Lavatai run for a loss of 1 yard to the Navy 10 Tai Lavatai fumbled, forced by Cam Goode, recovered by UCF Quadric Bullard |
| 20 | 401282089 | 401282089102976001 | -4.0126 | TimeSecsRem=159.0, down=1.0, distance=10.0, yards_to_goal=77.0, pos_score_diff_start=-21.0 | new_TimeSecsRem=153.0, new_down=1.0, new_distance=10.0, new_yardline=14.0, new_pos_score_diff_start=21.0 | 0.4074 | -4.6911 | -5.0985 | model_after_state_sign_flipped |  | Sack | -1.0859 | Matt Corral sacked by Phidarian Mathis for a loss of 9 yards to the Miss 14 Matt Corral fumbled, forced by Phidarian Mathis, recovered by Alab Justin Eboigbe , return for 0 yards |
| 21 | 401309863 | 401309863102898501 | -3.9997 | TimeSecsRem=614.0, down=1.0, distance=10.0, yards_to_goal=66.0, pos_score_diff_start=11.0 | new_TimeSecsRem=614.0, new_down=1.0, new_distance=10.0, new_yardline=30.0, new_pos_score_diff_start=-11.0 | 2.1426 | -3.5204 | -5.6630 | model_after_state_sign_flipped |  | Interception | -1.6632 | Jayden de Laura pass intercepted |
| 22 | 401282093 | 401282093101986301 | -3.9680 | TimeSecsRem=996.0, down=1.0, distance=10.0, yards_to_goal=79.0, pos_score_diff_start=-18.0 | new_TimeSecsRem=991.0, new_down=1.0, new_distance=10.0, new_yardline=1.0, new_pos_score_diff_start=18.0 | -0.8156 | -5.4531 | -4.6374 | model_after_state_sign_flipped |  | Interception | -0.6695 | Connor Bazelak pass intercepted |
| 23 | 401282216 | 401282216103875501 | -3.9525 | TimeSecsRem=1664.0, down=1.0, distance=10.0, yards_to_goal=62.0, pos_score_diff_start=14.0 | new_TimeSecsRem=1656.0, new_down=1.0, new_distance=10.0, new_yardline=36.0, new_pos_score_diff_start=-14.0 | 3.1768 | -2.8227 | -5.9995 | model_after_state_sign_flipped |  | Fumble Recovery (Opponent) | -2.0470 | Brad Anderson run for 2 yds to the MTnSt 36 Brad Anderson fumbled, forced by Sam Burton, recovered by Marsh Eli Neal |
| 24 | 401282095 | 401282095101858201 | -3.8003 | TimeSecsRem=1757.0, down=2.0, distance=12.0, yards_to_goal=77.0, pos_score_diff_start=0.0 | new_TimeSecsRem=1751.0, new_down=1.0, new_distance=10.0, new_yardline=25.0, new_pos_score_diff_start=-0.0 | -0.4190 | -4.2563 | -3.8373 | model_after_state_sign_flipped |  | Pass Interception Return | -0.0370 | Zach Calzada pass intercepted Fred Peters return for 12 yds to the TexAM 25 |
| 25 | 401282729 | 401282729104947103 | -3.7909 | TimeSecsRem=328.0, down=1.0, distance=10.0, yards_to_goal=32.0, pos_score_diff_start=-24.0 | new_TimeSecsRem=315.0, new_down=1.0, new_distance=10.0, new_yardline=5.0, new_pos_score_diff_start=-24.0 | 2.9803 | -4.9392 | -7.9194 | model_after_state_sign_flipped |  | Pass Interception Return | -4.1285 | Jack Tuttle pass intercepted for a 1ST down Ji'Ayir Brown return for 4 yds to the PnSt 28 for a 1ST down PENN ST Penalty, Personal Foul (Jonathan Sutherland) to the PnSt 5 for a 1ST down |

PPA source: `output/ratings-lab/v1/runs/epa-byplay-v2-2021-dee7d8891103/byplay_v2.parquet` (SHA-256 `3a6944d04d907e44c307265a68569d171bc420debf80ed3097073a5c83a5a62d`).

## Coverage by situation (eligible plays; full team and game tables in JSON)

| down | Plays | EPA rate | PPA rate |
|---|---|---|---|
| 1 | 3394 | 0.9971 | 0.9979 |
| 2 | 2490 | 0.9988 | 0.9984 |
| 3 | 1551 | 0.9981 | 0.9968 |
| 4 | 198 | 1.0000 | 1.0000 |

| field_position | Plays | EPA rate | PPA rate |
|---|---|---|---|
| unknown | 7633 | 0.9979 | 0.9979 |

| quarter | Plays | EPA rate | PPA rate |
|---|---|---|---|
| 1 | 2056 | 0.9966 | 0.9990 |
| 2 | 2188 | 0.9977 | 0.9995 |
| 3 | 1792 | 0.9994 | 0.9950 |
| 4 | 1597 | 0.9981 | 0.9975 |

Lowest EPA coverage, team (15 of 122)

| team | Plays | EPA rate | PPA rate |
|---|---|---|---|
| UTEP | 66 | 0.9394 | 0.9848 |
| Old Dominion | 71 | 0.9437 | 1.0000 |
| Ohio | 73 | 0.9452 | 1.0000 |
| Akron | 60 | 0.9500 | 1.0000 |
| Liberty | 59 | 0.9831 | 1.0000 |
| Air Force | 61 | 1.0000 | 1.0000 |
| Alabama | 59 | 1.0000 | 1.0000 |
| App State | 59 | 1.0000 | 1.0000 |
| Arizona State | 49 | 1.0000 | 1.0000 |
| Arkansas | 34 | 1.0000 | 1.0000 |
| Arkansas State | 79 | 1.0000 | 1.0000 |
| Army | 75 | 1.0000 | 1.0000 |
| Auburn | 77 | 1.0000 | 1.0000 |
| BYU | 63 | 1.0000 | 1.0000 |
| Ball State | 54 | 1.0000 | 1.0000 |

Lowest EPA coverage, game (15 of 61)

| game | Plays | EPA rate | PPA rate |
|---|---|---|---|
| 401282217 | 137 | 0.9416 | 0.9927 |
| 401309560 | 133 | 0.9474 | 1.0000 |
| 401282221 | 120 | 0.9917 | 1.0000 |
| 401282089 | 98 | 1.0000 | 1.0000 |
| 401282090 | 87 | 1.0000 | 1.0000 |
| 401282091 | 118 | 1.0000 | 1.0000 |
| 401282092 | 148 | 1.0000 | 0.9932 |
| 401282093 | 91 | 1.0000 | 1.0000 |
| 401282094 | 125 | 1.0000 | 1.0000 |
| 401282095 | 128 | 1.0000 | 1.0000 |
| 401282096 | 150 | 1.0000 | 1.0000 |
| 401282215 | 113 | 1.0000 | 1.0000 |
| 401282216 | 147 | 1.0000 | 1.0000 |
| 401282218 | 122 | 1.0000 | 0.9918 |
| 401282219 | 112 | 1.0000 | 1.0000 |

## Missing eligible EPA

16 of 7,633 eligible plays.

| conference | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| ACC | 863 | 0 | 0.0000 | 0.0000 |
| American Athletic | 738 | 0 | 0.0000 | 0.0000 |
| Big 12 | 611 | 0 | 0.0000 | 0.0000 |
| Big Ten | 756 | 0 | 0.0000 | 0.0000 |
| Conference USA | 858 | 8 | 0.0093 | 0.5000 |
| FBS Independents | 446 | 1 | 0.0022 | 0.0625 |
| Mid-American | 813 | 7 | 0.0086 | 0.4375 |
| Mountain West | 586 | 0 | 0.0000 | 0.0000 |
| Pac-12 | 641 | 0 | 0.0000 | 0.0000 |
| SEC | 804 | 0 | 0.0000 | 0.0000 |
| Sun Belt | 517 | 0 | 0.0000 | 0.0000 |

| field_position | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| unknown | 7633 | 16 | 0.0021 | 1.0000 |

| down | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| 1 | 3394 | 10 | 0.0029 | 0.6250 |
| 2 | 2490 | 3 | 0.0012 | 0.1875 |
| 3 | 1551 | 3 | 0.0019 | 0.1875 |
| 4 | 198 | 0 | 0.0000 | 0.0000 |

| close_game | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| 0 | 6822 | 13 | 0.0019 | 0.8125 |
| 1 | 811 | 3 | 0.0037 | 0.1875 |

| garbage | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| 0 | 7633 | 16 | 0.0021 | 1.0000 |

Teams with the most missing eligible EPA (15; all in JSON)

| team | Eligible | Missing | Rate | Share of missing |
|---|---|---|---|---|
| Ohio | 73 | 4 | 0.0548 | 0.2500 |
| Old Dominion | 71 | 4 | 0.0563 | 0.2500 |
| UTEP | 66 | 4 | 0.0606 | 0.2500 |
| Akron | 60 | 3 | 0.0500 | 0.1875 |
| Liberty | 59 | 1 | 0.0169 | 0.0625 |
| Air Force | 61 | 0 | 0.0000 | 0.0000 |
| Alabama | 59 | 0 | 0.0000 | 0.0000 |
| App State | 59 | 0 | 0.0000 | 0.0000 |
| Arizona State | 49 | 0 | 0.0000 | 0.0000 |
| Arkansas | 34 | 0 | 0.0000 | 0.0000 |
| Arkansas State | 79 | 0 | 0.0000 | 0.0000 |
| Army | 75 | 0 | 0.0000 | 0.0000 |
| Auburn | 77 | 0 | 0.0000 | 0.0000 |
| BYU | 63 | 0 | 0.0000 | 0.0000 |
| Ball State | 54 | 0 | 0.0000 | 0.0000 |

## Completeness

| Unit | With eligible play | Complete | Incomplete | % complete | No eligible play |
|---|---|---|---|---|---|
| possessions | 1353 | 1340 | 13 | 99.0392 | 728 |
| team_games | 122 | 117 | 5 | 95.9016 | 0 |

## Decision summary (small sample: descriptive only)

Hard checks passed: **True**. Complete possessions: 99.0392%. Complete team-games: 95.9016%.

| Policy | Eligible plays retained | EPA-valued plays | Possessions | Team-games | Teams lost | Teams losing >10% |
|---|---|---|---|---|---|---|
| (a) exclude incomplete possessions | 7513 | 7513 | 1340 | 122 | 0 | 5 |
| (b) exclude incomplete team-games | 7304 | 7304 | 1300 | 117 | 5: Akron, Liberty, Ohio, Old Dominion, UTEP | 5 |
| (c) all available eligible plays (reference) | 7633 | 7617 | 1353 | 122 | 0 | 0 |

| Policy | Spearman rho vs (c) | Teams compared | Teams lost |
|---|---|---|---|
| exclude_incomplete_possessions | 0.9894 | 122 | 0 |
| exclude_incomplete_team_games | 1.0000 | 117 | 5 |

## Exclusion policies and team rankings

_small sample: descriptive only_

(a) exclude incomplete possessions vs (c): largest rank moves (10)

| Team | Rank (c) | Rank policy | Move | EPA/play (c) | EPA/play policy |
|---|---|---|---|---|---|
| UTEP | 40.0000 | 84.0000 | 44.0000 | 0.1574 | -0.0437 |
| Old Dominion | 78.0000 | 107.0000 | 29.0000 | -0.0073 | -0.1518 |
| Akron | 89.0000 | 72.0000 | -17.0000 | -0.0516 | 0.0189 |
| Liberty | 21.0000 | 13.0000 | -8.0000 | 0.2510 | 0.3220 |
| Ohio | 15.0000 | 11.0000 | -4.0000 | 0.2634 | 0.3424 |
| Air Force | 12.0000 | 14.0000 | 2.0000 | 0.3216 | 0.3216 |
| Louisville | 13.0000 | 15.0000 | 2.0000 | 0.2870 | 0.2870 |
| Pittsburgh | 14.0000 | 16.0000 | 2.0000 | 0.2687 | 0.2687 |
| App State | 46.0000 | 45.0000 | -1.0000 | 0.1258 | 0.1258 |
| Arkansas State | 95.0000 | 94.0000 | -1.0000 | -0.0643 | -0.0643 |

(b) exclude incomplete team-games vs (c): largest rank moves (10)

| Team | Rank (c) | Rank policy | Move | EPA/play (c) | EPA/play policy |
|---|---|---|---|---|---|
| Arkansas | 118.0000 | 113.0000 | -5.0000 | -0.2700 | -0.2700 |
| Arkansas State | 95.0000 | 90.0000 | -5.0000 | -0.0643 | -0.0643 |
| Baylor | 107.0000 | 102.0000 | -5.0000 | -0.1511 | -0.1511 |
| Boston College | 110.0000 | 105.0000 | -5.0000 | -0.1690 | -0.1690 |
| Bowling Green | 101.0000 | 96.0000 | -5.0000 | -0.0851 | -0.0851 |
| California | 104.0000 | 99.0000 | -5.0000 | -0.1245 | -0.1245 |
| Cincinnati | 93.0000 | 88.0000 | -5.0000 | -0.0634 | -0.0634 |
| Colorado | 102.0000 | 97.0000 | -5.0000 | -0.0936 | -0.0936 |
| Duke | 115.0000 | 110.0000 | -5.0000 | -0.2412 | -0.2412 |
| Florida | 90.0000 | 85.0000 | -5.0000 | -0.0534 | -0.0534 |

Per-team play counts

| Team | eligible_plays | exclude_incomplete_possessions_retained | exclude_incomplete_team_games_retained | all_available_retained | all_available_valued |
|---|---|---|---|---|---|
| Air Force | 61 | 61 | 61 | 61 | 61 |
| Akron | 60 | 46 | 0 | 60 | 57 |
| Alabama | 59 | 59 | 59 | 59 | 59 |
| App State | 59 | 59 | 59 | 59 | 59 |
| Arizona State | 49 | 49 | 49 | 49 | 49 |
| Arkansas | 34 | 34 | 34 | 34 | 34 |
| Arkansas State | 79 | 79 | 79 | 79 | 79 |
| Army | 75 | 75 | 75 | 75 | 75 |
| Auburn | 77 | 77 | 77 | 77 | 77 |
| BYU | 63 | 63 | 63 | 63 | 63 |
| Ball State | 54 | 54 | 54 | 54 | 54 |
| Baylor | 56 | 56 | 56 | 56 | 56 |
| Boise State | 81 | 81 | 81 | 81 | 81 |
| Boston College | 74 | 74 | 74 | 74 | 74 |
| Bowling Green | 71 | 71 | 71 | 71 | 71 |
| Buffalo | 52 | 52 | 52 | 52 | 52 |
| California | 55 | 55 | 55 | 55 | 55 |
| Central Michigan | 78 | 78 | 78 | 78 | 78 |
| Charlotte | 46 | 46 | 46 | 46 | 46 |
| Cincinnati | 62 | 62 | 62 | 62 | 62 |
| Clemson | 68 | 68 | 68 | 68 | 68 |
| Coastal Carolina | 48 | 48 | 48 | 48 | 48 |
| Colorado | 54 | 54 | 54 | 54 | 54 |
| Duke | 60 | 60 | 60 | 60 | 60 |
| East Carolina | 77 | 77 | 77 | 77 | 77 |
| Eastern Michigan | 64 | 64 | 64 | 64 | 64 |
| Florida | 71 | 71 | 71 | 71 | 71 |
| Florida Atlantic | 65 | 65 | 65 | 65 | 65 |
| Florida International | 48 | 48 | 48 | 48 | 48 |
| Florida State | 69 | 69 | 69 | 69 | 69 |
| Fresno State | 82 | 82 | 82 | 82 | 82 |
| Georgia | 53 | 53 | 53 | 53 | 53 |
| Georgia Southern | 61 | 61 | 61 | 61 | 61 |
| Georgia State | 59 | 59 | 59 | 59 | 59 |
| Georgia Tech | 45 | 45 | 45 | 45 | 45 |
| Hawai'i | 71 | 71 | 71 | 71 | 71 |
| Houston | 46 | 46 | 46 | 46 | 46 |
| Illinois | 66 | 66 | 66 | 66 | 66 |
| Indiana | 59 | 59 | 59 | 59 | 59 |
| Iowa | 62 | 62 | 62 | 62 | 62 |
| Iowa State | 40 | 40 | 40 | 40 | 40 |
| Kansas | 35 | 35 | 35 | 35 | 35 |
| Kansas State | 68 | 68 | 68 | 68 | 68 |
| Kent State | 85 | 85 | 85 | 85 | 85 |
| Kentucky | 47 | 47 | 47 | 47 | 47 |
| LSU | 71 | 71 | 71 | 71 | 71 |
| Liberty | 59 | 50 | 0 | 59 | 58 |
| Louisiana | 49 | 49 | 49 | 49 | 49 |
| Louisiana Tech | 78 | 78 | 78 | 78 | 78 |
| Louisville | 69 | 69 | 69 | 69 | 69 |
| Marshall | 81 | 81 | 81 | 81 | 81 |
| Maryland | 30 | 30 | 30 | 30 | 30 |
| Massachusetts | 31 | 31 | 31 | 31 | 31 |
| Memphis | 78 | 78 | 78 | 78 | 78 |
| Miami | 69 | 69 | 69 | 69 | 69 |
| Miami (OH) | 75 | 75 | 75 | 75 | 75 |
| Michigan | 70 | 70 | 70 | 70 | 70 |
| Michigan State | 71 | 71 | 71 | 71 | 71 |
| Middle Tennessee | 66 | 66 | 66 | 66 | 66 |
| Minnesota | 48 | 48 | 48 | 48 | 48 |
| Mississippi State | 76 | 76 | 76 | 76 | 76 |
| Missouri | 45 | 45 | 45 | 45 | 45 |
| NC State | 67 | 67 | 67 | 67 | 67 |
| Navy | 79 | 79 | 79 | 79 | 79 |
| Nebraska | 44 | 44 | 44 | 44 | 44 |
| Nevada | 68 | 68 | 68 | 68 | 68 |
| New Mexico | 24 | 24 | 24 | 24 | 24 |
| New Mexico State | 67 | 67 | 67 | 67 | 67 |
| North Carolina | 63 | 63 | 63 | 63 | 63 |
| Northern Illinois | 75 | 75 | 75 | 75 | 75 |
| Northwestern | 38 | 38 | 38 | 38 | 38 |
| Notre Dame | 74 | 74 | 74 | 74 | 74 |
| Ohio | 73 | 41 | 0 | 73 | 69 |
| Ohio State | 38 | 38 | 38 | 38 | 38 |
| Oklahoma | 60 | 60 | 60 | 60 | 60 |
| Oklahoma State | 82 | 82 | 82 | 82 | 82 |
| Old Dominion | 71 | 32 | 0 | 71 | 67 |
| Ole Miss | 39 | 39 | 39 | 39 | 39 |
| Oregon | 75 | 75 | 75 | 75 | 75 |
| Oregon State | 63 | 63 | 63 | 63 | 63 |
| Penn State | 75 | 75 | 75 | 75 | 75 |
| Pittsburgh | 56 | 56 | 56 | 56 | 56 |
| Purdue | 74 | 74 | 74 | 74 | 74 |
| Rice | 55 | 55 | 55 | 55 | 55 |
| Rutgers | 31 | 31 | 31 | 31 | 31 |
| SMU | 78 | 78 | 78 | 78 | 78 |
| San José State | 49 | 49 | 49 | 49 | 49 |
| South Alabama | 67 | 67 | 67 | 67 | 67 |
| South Carolina | 61 | 61 | 61 | 61 | 61 |
| South Florida | 58 | 58 | 58 | 58 | 58 |
| Southern Miss | 67 | 67 | 67 | 67 | 67 |
| Stanford | 65 | 65 | 65 | 65 | 65 |
| Syracuse | 62 | 62 | 62 | 62 | 62 |
| TCU | 68 | 68 | 68 | 68 | 68 |
| Temple | 82 | 82 | 82 | 82 | 82 |
| Tennessee | 46 | 46 | 46 | 46 | 46 |
| Texas | 75 | 75 | 75 | 75 | 75 |
| Texas A&M | 52 | 52 | 52 | 52 | 52 |
| Texas Tech | 65 | 65 | 65 | 65 | 65 |
| Toledo | 46 | 46 | 46 | 46 | 46 |
| Troy | 64 | 64 | 64 | 64 | 64 |
| Tulane | 69 | 69 | 69 | 69 | 69 |
| Tulsa | 53 | 53 | 53 | 53 | 53 |
| UAB | 61 | 61 | 61 | 61 | 61 |
| UCF | 56 | 56 | 56 | 56 | 56 |
| UCLA | 83 | 83 | 83 | 83 | 83 |
| UConn | 77 | 77 | 77 | 77 | 77 |
| UL Monroe | 31 | 31 | 31 | 31 | 31 |
| UNLV | 67 | 67 | 67 | 67 | 67 |
| USC | 63 | 63 | 63 | 63 | 63 |
| UTEP | 66 | 40 | 0 | 66 | 62 |
| UTSA | 71 | 71 | 71 | 71 | 71 |
| Utah State | 83 | 83 | 83 | 83 | 83 |
| Vanderbilt | 73 | 73 | 73 | 73 | 73 |
| Virginia | 79 | 79 | 79 | 79 | 79 |
| Wake Forest | 82 | 82 | 82 | 82 | 82 |
| Washington | 61 | 61 | 61 | 61 | 61 |
| Washington State | 73 | 73 | 73 | 73 | 73 |
| West Virginia | 62 | 62 | 62 | 62 | 62 |
| Western Kentucky | 83 | 83 | 83 | 83 | 83 |
| Western Michigan | 80 | 80 | 80 | 80 | 80 |
| Wisconsin | 50 | 50 | 50 | 50 | 50 |

## Reconciliation (findings, not failures)

scoring: 5 of 10,415 plays (v2 scoring vs engine scoring_play). Categories: {'engine_scoring_not_v2': 1, 'v2_scoring_not_engine': 4}.

| Game | Play ID | Category | Type | Text |
|---|---|---|---|---|
| 401282093 | 401282093103886702 | v2_scoring_not_engine | Kickoff Return Touchdown | Kris Abrams-Draine 100 Yd Kickoff Return (Harrison Mevis Kick) |
| 401282218 | 401282218103908002 | v2_scoring_not_engine | Kickoff Return Touchdown | Camron Harrell 95 Yd Kickoff Return (Briggs Bourgeois Kick) |
| 401287913 | 401287913104987901 | v2_scoring_not_engine | Kickoff Return Touchdown | Gabe Brkic kickoff for 73 yds , Malik Knowles return for 93 yds for a TD, (Taiten Winkel KICK) |
| 401308835 | -20036 | engine_scoring_not_v2 | Pass Incompletion | D.Richardson pass complete to CMC 23. Catch made by R.Simmons at CMC 23. Gain of yards. R.Simmons for yards, TOUCHDOWN. PENALTY on CMC-J.Wilson, Ineligible Downfield Pass, 5 yards, accepted. No Play. |
| 401309559 | 401309559101855101 | v2_scoring_not_engine | Kickoff Return Touchdown | Cole Talley kickoff for 64 yds , Justin Hall return for 99 yds for a TD, (Jake Chanove KICK) |

turnover: 164 of 10,415 plays (v2 turnover/interception_turnover/fumble_turnover vs engine turnover/turnover_vec). Categories: {'engine_turnover_not_v2': 164}.

| Game | Play ID | Category | Type | Text |
|---|---|---|---|---|
| 401282089 | 401282089101914801 | engine_turnover_not_v2 | Rush | Jerrion Ealy run for no gain to the Alab 6 |
| 401282089 | 401282089101995701 | engine_turnover_not_v2 | Pass Incompletion | Matt Corral pass incomplete to Braylon Sanders |
| 401282089 | 401282089102944001 | engine_turnover_not_v2 | Rush | Jerrion Ealy run for a loss of 4 yards to the Miss 27 |
| 401282089 | 401282089102976001 | engine_turnover_not_v2 | Sack | Matt Corral sacked by Phidarian Mathis for a loss of 9 yards to the Miss 14 Matt Corral fumbled, forced by Phidarian Mathis, recovered by Alab Justin Eboigbe , return for 0 yards |
| 401282089 | 401282089104958201 | engine_turnover_not_v2 | Rush | Brian Robinson Jr. run for no gain to the 50 yard line |
| 401282090 | 401282090101978201 | engine_turnover_not_v2 | Blocked Punt | Reid Bauer punt blocked by Dan Jackson. recovered by Zamir White for a TD, (Jack Podlesny KICK) |
| 401282090 | 401282090102878201 | engine_turnover_not_v2 | Field Goal Missed | Cam Little 37 yd FG MISSED |
| 401282091 | 401282091103936301 | engine_turnover_not_v2 | Blocked Field Goal Touchdown | Trevin Wallace 76 Yd Return of Blocked Field Goal (Matt Ruffolo PAT blocked) |
| 401282091 | 401282091104854301 | engine_turnover_not_v2 | Rush | Chris Rodriguez Jr. run for no gain to the Fla 34 |
| 401282091 | 401282091104998101 | engine_turnover_not_v2 | Pass Incompletion | Emory Jones pass incomplete to Trent Whittemore |
| 401282092 | 401282092101978701 | engine_turnover_not_v2 | Field Goal Missed | Anders Carlson 51 yd FG MISSED |
| 401282092 | 401282092102879501 | engine_turnover_not_v2 | Pass Incompletion | TJ Finley pass incomplete |
| 401282092 | 401282092103909101 | engine_turnover_not_v2 | Blocked Field Goal | Anders Carlson 52 yd FG BLOCKED blocked by Jay Ward |
| 401282093 | 401282093104898101 | engine_turnover_not_v2 | Rush | Tiyon Evans run for no gain to the Misso 1 |
| 401282094 | 401282094101969301 | engine_turnover_not_v2 | Pass Incompletion | Luke Doty pass incomplete to Dakereon Joyner |
| 401282094 | 401282094103938101 | engine_turnover_not_v2 | Blocked Punt | Luke Magliozzi punt blocked by Jahmar Brown, punt out-of-bounds at the Troy 23 blocked by Jahmar Brown |
| 401282094 | 401282094104905601 | engine_turnover_not_v2 | Fumble Recovery (Own) | Luke Doty sacked by Richard Jibunor for a loss of 11 yards to the SCaro 40 Luke Doty fumbled, recovered by Troy Richard Jibunor , return for 0 yards |
| 401282094 | 401282094104918201 | engine_turnover_not_v2 | Fumble Recovery (Own) | Taylor Powell pass complete to Reggie Todd for 8 yds Reggie Todd fumbled, forced by Jaylan Foster, recovered by SCaro Zacch Pickens |
| 401282095 | 401282095102884901 | engine_turnover_not_v2 | Field Goal Missed | Nolan McCord 46 yd FG MISSED |
| 401282095 | 401282095104918801 | engine_turnover_not_v2 | Field Goal Missed | Nolan McCord 49 yd FG MISSED |
| 401282096 | 401282096103899401 | engine_turnover_not_v2 | Field Goal Missed | Joe McFadden 22 yd FG MISSED |
| 401282215 | 401282215101944801 | engine_turnover_not_v2 | Rush | James Charles run for 1 yd to the FlAtl 34 |
| 401282216 | 401282216101927501 | engine_turnover_not_v2 | Blocked Punt | Robert Lefevre punt blocked by Chaton Mobley blocked by Chaton Mobley |
| 401282216 | 401282216101947501 | engine_turnover_not_v2 | Rush | Chase Cunningham run for 2 yds to the Marsh 31 |
| 401282217 | 401282217103957201 | engine_turnover_not_v2 | Punt Return Touchdown | J. Sloan punt for 0 yds,A. White returns for 11 yds for a TD, (N. Rice KICK) |
| 401282217 | 401282217104968401 | engine_turnover_not_v2 | Rush | D.J. Mack Jr. run for 1 yd to the ODU 36 |
| 401282218 | 401282218102999901 | engine_turnover_not_v2 | Field Goal Missed | Briggs Bourgeois 33 yd FG MISSED |
| 401282219 | 401282219102866401 | engine_turnover_not_v2 | Fumble Recovery (Own) | Chris Reynolds pass complete to Grant DuBose for 12 yds Grant DuBose fumbled, forced by Sydney Brown, recovered by Illin Kerby Joseph |
| 401282219 | 401282219103998701 | engine_turnover_not_v2 | Field Goal Missed | Jonathan Cruz 39 yd FG MISSED |
| 401282219 | 401282219104896001 | engine_turnover_not_v2 | Field Goal Missed | James McCourt 50 yd FG MISSED |
| 401282220 | 401282220104859801 | engine_turnover_not_v2 | Rush | Ricky Person Jr. run for 1 yd to the LaTch 32 |
| 401282221 | 401282221101984301 | engine_turnover_not_v2 | Rush | Dylan Hopkins run for 3 yds to the Liber 15 |
| 401282221 | 401282221102999901 | engine_turnover_not_v2 | Field Goal Missed | Matt Quinn 50 yd FG MISSED |
| 401282221 | 401282221104999903 | engine_turnover_not_v2 | Defensive 2pt Conversion | Mac McWilliams Defensive PAT Conversion |
| 401282222 | 401282222103924402 | engine_turnover_not_v2 | Pass Reception | Cameron Friel pass complete to Kyle Williams for no gain to the TexSA 20 |
| 401282222 | 401282222103924905 | engine_turnover_not_v2 | Rush | Sincere McCormick run for no gain to the UNLV 45 |
| 401282222 | 401282222103974405 | engine_turnover_not_v2 | Sack | Cameron Friel sacked by JayVeon Cardwell for a loss of 10 yards to the UNLV 23 Cameron Friel fumbled, recovered by TexSA Lorenzo Dantzler , return for 0 yards |
| 401282222 | 401282222104867001 | engine_turnover_not_v2 | Field Goal Missed | Hunter Duplessis 33 yd FG MISSED |
| 401282222 | 401282222104986501 | engine_turnover_not_v2 | Field Goal Missed | Hunter Duplessis 45 yd FG MISSED |
| 401282222 | 401282222104996003 | engine_turnover_not_v2 | Sack | Cameron Friel sacked by Clarence Hicks and DeQuarius Henry for a loss of 9 yards to the TexSA 45 |
| 401282223 | 401282223101866701 | engine_turnover_not_v2 | Punt | John Haggerty III punt for 61 yds , Jayden Reed returns for 88 yds for a TD, (Matt Coghlin KICK) |
| 401282223 | 401282223103936701 | engine_turnover_not_v2 | Pass Reception | Bailey Zappe pass complete to Jerreth Sterns for 19 yds to the MchSt 1 |
| 401282223 | 401282223104894701 | engine_turnover_not_v2 | Rush | Kenneth Walker III run for 1 yd to the WKent 45 |
| 401282223 | 401282223104969101 | engine_turnover_not_v2 | Pass Incompletion | Bailey Zappe pass incomplete |
| 401282646 | 401282646104999901 | engine_turnover_not_v2 | Field Goal Missed | Andres Borregales 33 yd FG MISSED |
| 401282647 | 401282647101889901 | engine_turnover_not_v2 | Rush | Kobe Pace run for no gain to the BC 45 |
| 401282647 | 401282647103907801 | engine_turnover_not_v2 | Blocked Punt | Will Spiers punt blocked by Neto Okpala blocked by Neto Okpala Neto Okpala return for 9 yds to the Clem 35 |
| 401282647 | 401282647104978501 | engine_turnover_not_v2 | Pass Reception | Dennis Grosel pass complete to Zay Flowers for 8 yds to the Clem 23 |
| 401282647 | 401282647104995001 | engine_turnover_not_v2 | Rush | TEAM run for a loss of 11 yards to the Clem 22 TEAM fumbled, recovered by Clem |
| 401282648 | 401282648103966501 | engine_turnover_not_v2 | Rush | Garrett Shrader run for no gain to the FlaSt 1 |

First 50 of 164 shown; the JSON lists every one.

possession_change: 1,325 of 10,415 plays (v2 offense differs from next play's within the game (ordered by drive_number, play_number, source_play_id) vs engine change_of_pos_team). Categories: {'engine_change_not_v2_offense': 638, 'v2_offense_change_not_engine': 687}.

| Game | Play ID | Category | Type | Text |
|---|---|---|---|---|
| 401282089 | 401282089101849902 | v2_offense_change_not_engine | Kickoff | Will Reichard kickoff for 64 yds |
| 401282089 | 401282089101977901 | engine_change_not_v2_offense | Passing Touchdown | Bryce Young pass complete to John Metchie III for 16 yds for a TD, (Will Reichard KICK) |
| 401282089 | 401282089101977903 | v2_offense_change_not_engine | Kickoff | Will Reichard kickoff for 65 yds for a touchback |
| 401282089 | 401282089102878501 | engine_change_not_v2_offense | Rushing Touchdown | Brian Robinson Jr. run for 1 yd for a TD, (Will Reichard KICK) |
| 401282089 | 401282089102878503 | v2_offense_change_not_engine | Kickoff | Will Reichard kickoff for 65 yds for a touchback |
| 401282089 | 401282089102974401 | engine_change_not_v2_offense | Passing Touchdown | Bryce Young pass complete to Cameron Latu for 3 yds for a TD, (Will Reichard KICK) |
| 401282089 | 401282089102974403 | v2_offense_change_not_engine | Kickoff Return (Offense) | Will Reichard kickoff for 64 yds , Jerrion Ealy return for 22 yds to the Miss 23 |
| 401282089 | 401282089102994201 | engine_change_not_v2_offense | Rushing Touchdown | Brian Robinson Jr. run for 1 yd for a TD, (Will Reichard KICK) |
| 401282089 | 401282089102994203 | v2_offense_change_not_engine | Kickoff | Will Reichard kickoff for 65 yds for a touchback |
| 401282089 | 401282089102999801 | engine_change_not_v2_offense | Rush | Matt Corral run for a loss of 2 yards to the Miss 14 |
| 401282089 | 401282089102999802 | engine_change_not_v2_offense | End of Half | End of 2nd Quarter |
| 401282089 | 401282089103849901 | v2_offense_change_not_engine | Kickoff Return (Offense) | Caden Costa kickoff for 64 yds , Jameson Williams return for 22 yds to the Alab 23 |
| 401282089 | 401282089103876701 | engine_change_not_v2_offense | Rushing Touchdown | Brian Robinson Jr. run for 1 yd for a TD, (Will Reichard KICK) |
| 401282089 | 401282089103876703 | v2_offense_change_not_engine | Kickoff | Will Reichard kickoff for 65 yds for a touchback |
| 401282089 | 401282089103917401 | engine_change_not_v2_offense | Rushing Touchdown | Matt Corral run for 10 yds for a TD, (Caden Costa KICK) |
| 401282089 | 401282089103917403 | v2_offense_change_not_engine | Kickoff Return (Offense) | Caden Costa kickoff for 62 yds , Slade Bolden return for 18 yds to the Alab 21 |
| 401282089 | 401282089104895201 | engine_change_not_v2_offense | Rushing Touchdown | Brian Robinson Jr. run for 2 yds for a TD, (Will Reichard KICK) |
| 401282089 | 401282089104895203 | v2_offense_change_not_engine | Kickoff Return (Offense) | Will Reichard kickoff for 65 yds , Jerrion Ealy return for 15 yds to the Miss 15 ALABAMA Penalty, Personal Foul (Kendrick Blackshire) to the Miss 30 |
| 401282089 | 401282089104915601 | engine_change_not_v2_offense | Rushing Touchdown | Snoop Conner run for 1 yd for a TD, (Caden Costa KICK) |
| 401282089 | 401282089104915603 | v2_offense_change_not_engine | Kickoff Return (Offense) | Caden Costa kickoff for 60 yds , Slade Bolden return for no gain to the Alab 5 |
| 401282089 | 401282089104977601 | engine_change_not_v2_offense | Passing Touchdown | Matt Corral pass complete to Chase Rogers for 2 yds for a TD, (Caden Costa KICK) |
| 401282089 | 401282089104977603 | v2_offense_change_not_engine | Kickoff | Caden Costa kickoff for 30 yds |
| 401282090 | 401282090101849902 | v2_offense_change_not_engine | Kickoff | Vito Calvaruso kickoff for 65 yds for a touchback |
| 401282090 | 401282090101895301 | engine_change_not_v2_offense | Rushing Touchdown | Zamir White run for 3 yds for a TD, (Jack Podlesny KICK) |
| 401282090 | 401282090101895303 | v2_offense_change_not_engine | Kickoff Return (Offense) | Jake Camarda kickoff for 64 yds , AJ Green return for 16 yds to the Ark 17 |
| 401282090 | 401282090101956501 | engine_change_not_v2_offense | Rushing Touchdown | Kendall Milton run for 1 yd for a TD, (Jack Podlesny KICK) |
| 401282090 | 401282090101956503 | v2_offense_change_not_engine | Kickoff Return (Offense) | Jake Camarda kickoff for 57 yds , AJ Green return for a loss of 1 yard to the Ark 7 AJ Green fumbled, recovered by Ark Nathan Parodi |
| 401282090 | 401282090101978201 | v2_offense_change_not_engine | Blocked Punt | Reid Bauer punt blocked by Dan Jackson. recovered by Zamir White for a TD, (Jack Podlesny KICK) |
| 401282090 | 401282090101978203 | v2_offense_change_not_engine | Kickoff | Jake Camarda kickoff for 65 yds for a touchback |
| 401282090 | 401282090102926101 | engine_change_not_v2_offense | Field Goal Good | Jack Podlesny 46 yd FG GOOD |
| 401282090 | 401282090102926102 | v2_offense_change_not_engine | Kickoff | Jake Camarda kickoff for 65 yds for a touchback |
| 401282090 | 401282090102996101 | engine_change_not_v2_offense | Rush | Zamir White run for no gain to the Geo 31 |
| 401282090 | 401282090102996102 | engine_change_not_v2_offense | End of Half | End of 2nd Quarter |
| 401282090 | 401282090103849901 | v2_offense_change_not_engine | Kickoff | Jake Camarda kickoff for 65 yds for a touchback |
| 401282090 | 401282090103899401 | engine_change_not_v2_offense | Field Goal Good | Jack Podlesny 30 yd FG GOOD |
| 401282090 | 401282090103899402 | v2_offense_change_not_engine | Kickoff | Jake Camarda kickoff for 65 yds for a touchback |
| 401282090 | 401282090104878701 | engine_change_not_v2_offense | Rushing Touchdown | Zamir White run for 15 yds for a TD, (Jack Podlesny KICK) |
| 401282090 | 401282090104878703 | v2_offense_change_not_engine | Kickoff | Jake Camarda kickoff for 65 yds for a touchback |
| 401282090 | 401282090104965301 | engine_change_not_v2_offense | Field Goal Good | Jack Podlesny 37 yd FG GOOD |
| 401282090 | 401282090104965302 | v2_offense_change_not_engine | Kickoff | Jake Camarda kickoff for 65 yds for a touchback |
| 401282091 | 401282091101849902 | v2_offense_change_not_engine | Kickoff | Chance Poore kickoff for 65 yds for a touchback |
| 401282091 | 401282091101924201 | engine_change_not_v2_offense | Passing Touchdown | Emory Jones pass complete to Ja'Quavion Fraziars for 7 yds for a TD, (Jace Christmann KICK) |
| 401282091 | 401282091101924203 | v2_offense_change_not_engine | Kickoff | Jace Christmann kickoff for 65 yds for a touchback |
| 401282091 | 401282091101948001 | engine_change_not_v2_offense | Passing Touchdown | Will Levis pass complete to Wan'Dale Robinson for 41 yds for a TD, (Matt Ruffolo KICK) |
| 401282091 | 401282091101948003 | v2_offense_change_not_engine | Kickoff | Chance Poore kickoff for 65 yds for a touchback |
| 401282091 | 401282091102946702 | engine_change_not_v2_offense | Penalty | FLORIDA Penalty, Offensive Offside (-5 Yards) to the Fla 30 |
| 401282091 | 401282091102947801 | v2_offense_change_not_engine | Kickoff Return (Offense) | Jace Christmann kickoff for 69 yds , Zach Johnson return for 25 yds to the Kent 26 |
| 401282091 | 401282091102999401 | engine_change_not_v2_offense | Rush | Malik Davis run for 3 yds to the Fla 34 for a 1ST down |
| 401282091 | 401282091102999402 | engine_change_not_v2_offense | End of Half | End of 2nd Quarter |
| 401282091 | 401282091103849901 | v2_offense_change_not_engine | Kickoff | Jace Christmann kickoff for 65 yds for a touchback |

First 50 of 1,325 shown; the JSON lists every one.
