# Postseason clock recovery

Silver `plays` lost every clock in the postseason capture of each mirrored season: the raw CFBD records stored `clock` as dict text (`"{'minutes': 7, 'seconds': 0}"`), which the Silver builder drops. The clocks below were parsed from the raw Preview Bronze captures (read-only, object SHA-256 verified against the lake observation) with `ast.literal_eval`, accepting only a dict with exactly integer `minutes` and `seconds`. They are provider values, not imputations. Tables are pinned in `conf/research/epa/postseason_clock_recovery.json` and load with `cks_picks_cfb.epa.clock.load_recovered_clock(season)`.

Status: **recovered**. Stop gates: none. Code `24a37a07`, tree clean: False.

## Recovery

| Season | Capture | Rows | Recovered | Still null | Raw null | Parse failures | Out of range (min / sec / >900) |
|---|---|---:|---:|---:|---:|---:|---|
| 2015 | `c1890243997b4e2b97dc833b39b10ca0` | 7,771 | 7,771 | 0 | 0 | 0 | 0 (0 / 0 / 0) |
| 2016 | `02b81ffef6964a39a4d9719eb31131f5` | 7,540 | 7,540 | 0 | 0 | 0 | 0 (0 / 0 / 0) |
| 2017 | `1d227f467c4247e883492cc9ac217edd` | 7,427 | 7,427 | 0 | 0 | 0 | 0 (0 / 0 / 0) |
| 2018 | `b99975eef14d4f6fb2ddb5e98319d376` | 6,968 | 6,968 | 0 | 0 | 0 | 0 (0 / 0 / 0) |
| 2019 | `4087144007304cbe96824debb6b1732d` | 7,184 | 7,184 | 0 | 0 | 0 | 0 (0 / 0 / 0) |
| 2021 | `abc0e7a8515344a7a8ed246347faeae8` | 6,865 | 6,865 | 0 | 0 | 0 | 0 (0 / 0 / 0) |

## Join to Silver plays on (season, game_id, play_id)

| Season | Matched | Recovered unmatched | Silver capture rows | Silver capture unmatched | Matched outside capture | Silver null clocks after fill | Sources after fill |
|---|---:|---:|---:|---:|---:|---:|---|
| 2015 | 7,771 | 0 | 7,771 | 0 | 0 | 0 | raw_capture 7,771, silver 152,409 |
| 2016 | 7,540 | 0 | 7,540 | 0 | 0 | 0 | raw_capture 7,540, silver 150,978 |
| 2017 | 7,427 | 0 | 7,427 | 0 | 0 | 0 | raw_capture 7,427, silver 151,147 |
| 2018 | 6,968 | 0 | 6,968 | 0 | 0 | 0 | raw_capture 6,968, silver 153,544 |
| 2019 | 7,184 | 0 | 7,184 | 0 | 0 | 0 | raw_capture 7,184, silver 152,731 |
| 2021 | 6,865 | 0 | 6,865 | 0 | 0 | 0 | raw_capture 6,865, silver 151,633 |

## Regular-season captures

| Season | Captures | Rows | Null-clock rows |
|---|---:|---:|---:|
| 2015 | 15 | 152,409 | 0 |
| 2016 | 15 | 150,978 | 0 |
| 2017 | 15 | 151,147 | 0 |
| 2018 | 15 | 153,544 | 0 |
| 2019 | 15 | 152,731 | 0 |
| 2021 | 15 | 151,633 | 0 |

## Inputs and outputs

| Season | Silver plays version | Raw capture object | Object SHA-256 | Output (under the lab root) | Output SHA-256 |
|---|---|---|---|---|---|
| 2015 | `3f9a66519bdf8432dec92ba2` | `lake/bronze/provider=cfbd/entity=data_first_plays/content_sha=180dd7e2cb2c18232bdc9a5fa8e3247daa75e193b30858ee3b8a0947b6d1d0f3/data.parquet` | `380342f56a37bddfbaefc1bd33649ae7090360001bb317b7728895dd63bf0d16` | `source/clock-recovery/2015-c1890243997b4e2b97dc833b39b10ca0.parquet` | `8aa532557b157ffc0587452fd16da86eacd7d13379a26837faa9aa509d08c13f` |
| 2016 | `4f44169a36791a47ca2ee3f4` | `lake/bronze/provider=cfbd/entity=data_first_plays/content_sha=b2f5a911683986fb865db7f61ea413d3f60ac567212c9f12c90641053f35f161/data.parquet` | `17051c0ea00c8a6977546fb5f6fbb2108ac881eb977a1e830d163ea829765464` | `source/clock-recovery/2016-02b81ffef6964a39a4d9719eb31131f5.parquet` | `788f231b00b74a7ebc6a2429bc3587297cb5bdf2925c7ed6fddcd782e3bb2fdb` |
| 2017 | `cbbb83533432f8637ffc979a` | `lake/bronze/provider=cfbd/entity=data_first_plays/content_sha=98c31b4bdaf4b9f9b768ebfa69db2f0cc2c441bc09e932385bbcbdeb8c1489ee/data.parquet` | `75b4ea48d6c1c655094af73bdbd2114ea95c0252660f04a3b0e16221522b5ce3` | `source/clock-recovery/2017-1d227f467c4247e883492cc9ac217edd.parquet` | `694f1b28afebb5dae38396457d0dca0e68d3e9c341de11a27243342c67dbb838` |
| 2018 | `4709987c41cc3ad53174ba76` | `lake/bronze/provider=cfbd/entity=data_first_plays/content_sha=6a95c84eb909bc8fb676c3f9df0242deef619d74e08c09870b0f8db52628439d/data.parquet` | `d4cdaaf0d65ca911c52286e11b730d41f61f74643f987de0bcdd877239326607` | `source/clock-recovery/2018-b99975eef14d4f6fb2ddb5e98319d376.parquet` | `766dac3b504986ba29d1f4f801debda317cb157720cebaeaced776a36ae49b3e` |
| 2019 | `c012fe1be4f53f03f0beef28` | `lake/bronze/provider=cfbd/entity=data_first_plays/content_sha=d34b53d4e16db8bd81271d197376914c05292826c2e09bca204e0e0d18e9f6a2/data.parquet` | `11ba33f6a4fd7751d2a39d06978a4835e80b181d7f93bd605f7c99e051f5c01d` | `source/clock-recovery/2019-4087144007304cbe96824debb6b1732d.parquet` | `a288a56c20c1ceb1339d5e9ccaf87bcf3313e61a342c44a7ce5c49f9fcfefd75` |
| 2021 | `0a3314a3d48c77c0141077c5` | `lake/bronze/provider=cfbd/entity=data_first_plays/content_sha=dd70a54efe3a4a0e2ed7aead28c91d53ddabd28183c0f7bd531cb432788f3bbf/data.parquet` | `d0e924aae86f797fdd1ab33fed71657fdab3547037ee85a2d24d41cbc056767c` | `source/clock-recovery/2021-abc0e7a8515344a7a8ed246347faeae8.parquet` | `922c33013f8ac6ff8cfd83f5ff18a08f63511cd6d876dc5ce6c4606f519cb9d7` |

Reproduce with `uv run python -m scripts.research.epa.recover_postseason_clock` (needs the five `CFB_R2_PREVIEW_*` variables and `CFB_LAB_LOCAL_ROOT`). Outputs are create-once: a rerun accepts identical bytes and refuses different ones.
