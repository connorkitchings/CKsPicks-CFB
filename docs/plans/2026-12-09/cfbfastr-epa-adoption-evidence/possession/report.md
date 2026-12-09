# EPA possession components, 2021

- Identity: `epa-possession-2021-2337324d6b32`
- Pilot receipt: `epa-pilot-2021-regular-season-e85d3252d4b0` (`735e28feb0c04a705ec4244688343a6302a6eaf2dce820cafec79202255d327e`), 849 games
- Passed: True; final-score cap exercised: False

## Reproduction of the pilot figures

| figure | stage | pilot definitions | receipt | contract | ok |
|---|---|---|---|---|---|
| complete_possessions | 18943 | 18943 | 18943 | None | True |
| incomplete_possessions | 100 | 100 | 100 | 100 | True |
| zero_eligible_possessions | 10189 | 10189 | 10189 | None | True |
| retained_plays | 105148 | 105148 | 105148 | 105148 | True |
| team_games | 1698 | 1698 | 1698 | 1698 | True |
| teams | 227 | 227 | 227 | 227 | True |

## Play status

| count | value |
|---|---|
| companion plays | 144296 |
| eligible plays | 105970 |
| valued_eligible plays | 105858 |
| retained plays | 105148 |
| complete possessions | 18943 |
| incomplete possessions | 100 |
| zero_eligible possessions | 10189 |

Distinct offense team-games retained: 1698; teams: 227.

## Offense and defense mirror sums

| count | offense | defense |
|---|---|---|
| eligible_plays | 105970.0 | 105970.0 |
| valued_plays | 105858.0 | 105858.0 |
| retained_plays | 105148.0 | 105148.0 |
| epa_sum | 7504.16409445915 | 7504.16409445915 |
| complete_possessions | 18943.0 | 18943.0 |
| incomplete_possessions | 100.0 | 100.0 |
| zero_eligible_possessions | 10189.0 | 10189.0 |

## Coverage by Silver field-position bin (eligible plays)

`invalid` and `unknown` are separate bins and are never imputed.

| bin | plays | EPA | PPA | both | ppa_only | epa_only | neither |
|---|---|---|---|---|---|---|---|
| opponent_red_zone | 15336 | 15313 | 15207 | 15187 | 20 | 126 | 3 |
| opponent_territory | 30649 | 30615 | 30628 | 30594 | 34 | 21 | 0 |
| own_territory | 49220 | 49183 | 49212 | 49177 | 35 | 6 | 2 |
| own_deep | 10683 | 10666 | 10658 | 10643 | 15 | 23 | 2 |
| invalid | 82 | 81 | 0 | 0 | 0 | 81 | 1 |
| unknown | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

## Red-zone concordance

Rule: on valid-bin rows, v2 red_zone == 1 iff bin == opponent_red_zone.
Valid rows 144096, disagreements 0.

| bin not compared | rows | v2 red_zone flagged |
|---|---|---|
| invalid | 200 | 142 |
| unknown | 0 | 0 |

## Mean ep_before by bin (diagnostic only)

| bin | n | mean ep_before |
|---|---|---|
| opponent_red_zone | 15313 | 4.6447567050368335 |
| opponent_territory | 30616 | 2.8162120740141487 |
| own_territory | 49183 | 0.9173368444480996 |
| own_deep | 10668 | -0.25998776227665865 |
| invalid | 81 | 1.2352984333784538 |
| unknown | 0 | None |
