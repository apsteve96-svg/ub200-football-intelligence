# 11footy advanced-statistics source

UB200's private, non-commercial research branch can optionally enrich its historical
match archive from the 11footy dataset:

- Repository: https://github.com/fm-devlab/11footy-dataset
- Release used by the manual workflow: `11footy-2026-11-10`
- Licence: Creative Commons Attribution-NonCommercial 4.0 International (CC BY-NC 4.0)
- Required attribution: **11footy**
- Source files are downloaded at workflow runtime; the upstream database files are not
  committed to this repository.
- The source release's SHA-256 values are pinned in
  `.github/workflows/11footy-advanced-backtest.yml`.

This is suitable only while UB200 remains non-commercial and the licence conditions are
followed. Do not reuse this source in a commercial product without obtaining separate
permission or a suitable licence. The dataset's own xG values are attributed to 11footy's
model; they are not independently verified by UB200.

## Imported fields

The importer reads completed matches, match-level team statistics, shot xG totals,
player-event big-chance counts, and goal-event minutes where present. It preserves
unknown values as missing. Dangerous attacks are not present in the source schema and
are not fabricated.

The importer's team matching is deliberately conservative: it canonicalizes known generic
club wrappers (such as FC/CF/SC), common spelling variants, and a small audited alias list,
then requires exactly one existing UB200 team ID for the resulting key. If two UB200 IDs
share that key, the importer abstains and reports the ambiguity. No fuzzy similarity matching
or automatic team merges are performed.

Advanced-only source match rows are stored under competition IDs such as
`11footy:PL`, so they can enrich pre-match profiles without being counted again in the
main score-history training set. When a source match can be uniquely reconciled with an
existing UB200 match, the existing match ID is reused.

When both 11footy and another provider have data for a match, the importer merges the
previous stored statistic payload into the 11footy record so that fields available only
from another provider are not discarded by the storage loader's latest-provider choice.

## Running the import and backtest

Use the manual-only GitHub Actions workflow **11footy advanced statistics backtest** on
`feat/multifactor-prediction-v2` only for explicitly non-commercial research. It is no longer
triggered by code pushes, and its results are not eligible for UB200 production or commercial
model training. It downloads and checksum-verifies the five top-league
SQLite archives, imports the existing UB200 CSV score archive, imports advanced data,
and runs the strict chronological backtest. It stores only reports as workflow artifacts;
the large upstream databases are temporary runner files.

The upstream dataset reports approximately 115,000 matches overall. Actual UB200 coverage
will be lower because only five league files are selected and team identities that cannot
be reconciled exactly are intentionally skipped. Read the per-league import reports and
feature coverage before interpreting any model comparison.

## Data interpretation

- Team statistics use the official `report` layer where present, otherwise `feed`.
- Feed rows whose corners and fouls are zero for both sides are treated as unknown for
  those two metrics.
- xG is the sum of the source's shot-level xG values. It is not imputed when absent.
- Goal times use one event layer only, preferring `correction`, then `summary`, then
  `play_by_play`; own goals are assigned to the credited team.
- The source's `big_chances` values are summed from player match-event counts.
- No ROI is claimed unless timestamped pre-kickoff bookmaker odds are available.

Upstream format and interpretation notes are documented in the 11footy README and
Vesta Data Format documentation.

## Validation safeguards

The rolling-origin report evaluates each target only against matches with an earlier
kickoff. A prediction is counted as advanced-xG-covered only when at least five prior
matches for **both** teams contain xG for both sides. Partial xG values remain usable
for descriptive averages but do not count as complete paired coverage.

The metric named `advanced_coverage_predictions` specifically means that **both teams**
have at least five prior matches with paired xG observations. It is not a count of all
imported advanced-stat rows. A zero value means the xG challenger did not activate for
any evaluated fixture; in that case the run must not be described as an advanced-xG
model validation. The manual workflow now runs
`scripts/validate_11footy_backtest.py` after the backtest and fails unless imported xG
exists in every league archive and at least one evaluated prediction meets the paired-xG
history gate. This prevents a successful archive download/import from being mistaken for
successful model enrichment.

The report also includes top-label expected calibration error (ECE) for 1X2. ECE compares
the model's highest stated outcome probability with the observed accuracy in fixed
10-percentage-point confidence bins. Read it alongside Brier score and log loss; no
single metric establishes reliability, and ECE can be noisy in sparsely populated bins.

Do not tune weights on the same rolling report and then quote that report as an unbiased
test. Any weight selection or calibration fit must use a chronologically earlier
development window, with a later untouched holdout for the final comparison. No ROI
claim is valid without timestamped pre-kickoff odds and realistic execution assumptions.

The 1X2 production path uses scalar temperature scaling fitted separately for each
competition, matching the per-competition rolling-origin backtest. It uses only the latest
100–250 **previously generated, pre-kickoff predictions whose matches are now finished**.
The fit is refreshed at each production cycle; the current target match and all future
results are excluded. Raw 1X2 probabilities are preserved alongside calibrated values in
the prediction payload so later calibration cycles never train on already-calibrated
probabilities. The calibrated 1X2 values also update the corresponding double-chance
probabilities. Other score-matrix markets (totals, BTTS, handicaps and combinations)
remain uncalibrated and must not be interpreted as empirically calibrated probabilities.
If a competition has fewer than 100 eligible prior predictions, its temperature stays at
1.0 and raw probabilities pass through.

## Additional market backtest metrics

The rolling-origin backtest now reports binary Brier score and log loss for these
score-matrix markets, using the exact same fixture cohort as the 1X2 evaluation:

- Over 2.5 total goals (and its complementary Under 2.5 outcome).
- BTTS Yes.
- Home -1.5 Asian handicap (home win by at least two goals).
- Away -1.5 Asian handicap (away win by at least two goals).

For each market, the report also includes a leakage-safe reference forecast: the
Laplace-smoothed historical frequency in the training prefix before that fixture.
Positive Brier or Log Loss improvement means the score-matrix forecast beats that
prior-frequency baseline; negative means it loses to the baseline. These market baselines
are recomputed chronologically for every fixture and never use its result or later matches.

These are forecast-quality diagnostics, not ROI or settlement simulations. The -1.5
handicap lines avoid push and quarter-line settlement ambiguity. Integer and quarter
handicaps are not included. The current backtest does not yet calibrate these binary
markets; no calibration should be enabled until a separate chronological comparison
shows a repeatable improvement against both the raw score-matrix probabilities and
the leakage-safe prior-frequency baseline.

The JSON backtest output also contains a `weighted_summary` across competitions.
Each metric is weighted by the number of evaluated fixtures in the league report, rather
than taking an unweighted mean of league averages. Per-competition results remain
available in `reports` so a strong league cannot conceal a weak one.

## Verified chronological calibration report

Final integrated verification: GitHub Actions run
[51789682722](https://github.com/apsteve96-svg/ub200-football-intelligence/actions/runs/51789682722),
completed successfully on 25 December 2026.

Across 4,927 evaluated fixtures (826 abstentions), the prequential calibration challenger
produced the following weighted metrics:

| Metric | Raw 1X2 | Calibrated 1X2 |
|---|---:|---:|
| Log Loss | 1.01974 | 1.00869 |
| Multiclass Brier | 0.61073 | 0.60252 |
| Top-label ECE | 7.65% | 3.26% |

The calibrated challenger improved Log Loss, Brier and ECE in each of the five
competitions in this run. Temperature was fitted on prior forecasts only, after at least
100 eligible outcomes, using a rolling window of at most 250 predictions. Mean fitted
temperature was approximately 0.706.

This is evidence of better historical 1X2 probability calibration on this dataset, not a
guarantee of future performance or betting profit. The same historical archive was used
for the raw and calibrated comparison; a separate later live holdout should continue to
be monitored. No ROI is inferred without timestamped pre-kickoff odds.



## Per-metric coverage accounting

Every advanced team profile exposes an independent observation count for xG, shots,
shots on target, big chances, corners, fouls, yellow cards, red cards and dangerous
attacks. These counts represent observed team-match values in the profile window; a
missing provider field is never counted as zero. `corners_coverage` is stricter:
it counts only matches where both the team's corners and the opponent's corners are
present, because an attack-versus-defence comparison needs both sides.

Coverage must be checked separately for each feature before that feature is admitted to
a model. A high shots sample does not imply a high big-chances or cards sample. The
current production probability engine still uses historical goals and its guarded xG
blend; the other advanced statistics are profiled and coverage-accounted but are not yet
inputs to production probabilities. They must first pass a separate chronological
challenger evaluation and an untouched later holdout.


The chronological backtest now reports how many evaluated fixtures had at least five
observed recent matches for **both teams** for each candidate feature family:
shots, shots on target, big chances, corners, fouls and yellow-card coverage. These
are availability diagnostics only; they do not mean those features have influenced
the probabilities. Coverage is counted on the same evaluated fixture cohort and is
kept separate from the xG coverage count. This makes it possible to decide which
features have enough real historical support before fitting any challenger weights.


## Isolated multifactor challenger (experimental)

`src/ub200_intelligence/challenger.py` now contains a separate ridge-regression
expected-goals challenger. It uses recent xG/xGA, shots, shots on target, big chances
and corners. Coefficients are fitted from completed advanced-stat matches in the
requested competition only, including the importer's isolated `11footy:<competition>`
namespace without mixing data from other leagues. Each historical training fixture is featurized using
profiles strictly before that fixture's kickoff; the target fixture and same-time or
future rows are excluded.

The challenger requires at least 30 complete training fixtures and at least five
observations for every required feature on both sides. Incomplete rows are excluded,
not zero-imputed. If training or target coverage is insufficient, it returns no
prediction. Predictions are bounded to a conservative expected-goals range.

This is an experimental component only and is not called by the production engine.
`scripts/backtest_challenger.py` runs a separate chronological ablation. It compares
baseline and challenger expected-goal rates on the exact same eligible fixtures and
reports MAE, RMSE and Poisson negative log-likelihood, plus coverage and abstentions.
The rolling implementation computes historical feature rows once and updates ridge
sufficient statistics incrementally; matches sharing a kickoff timestamp cannot train
one another. The single-fixture fit path also groups equal kickoff timestamps before adding their outcomes to training history. The 11footy advanced-backtest workflow runs this challenger against the same imported SQLite database and uploads its JSON report alongside the baseline and coverage reports. The script reports no ROI because it does not use timestamped pre-match
odds. Results must still be validated on a later untouched holdout before any
probability or production use.

The challenger backtest also checks scoreline consistency against the historical score archive. Advanced rows that match a baseline fixture by kickoff and team IDs but disagree on the final score are excluded and counted as `advanced_score_mismatches`; they cannot contaminate challenger training.


### Duplicate-fixture integrity guard

The challenger backtest also checks fixture identity before training:
- Identity is the UTC kickoff instant plus home and away UB200 team IDs.
- If the baseline score archive contains the same identity more than once, every matching advanced row is excluded because the score reference is ambiguous.
- If the advanced archive contains the same identity more than once, all copies are excluded so repeated provider rows cannot overweight one fixture.
- The JSON report exposes `baseline_duplicate_fixtures` and `advanced_duplicate_fixtures` counts, separately from `advanced_score_mismatches`.
- These exclusions are conservative: ambiguous rows are not guessed, averaged, or counted as independent matches.


### Comparison by competition and season

The challenger backtest now emits one row per competition and European season (`YYYY/YY`) in `by_competition_and_season`, with separate season-wide weighted summaries. The season boundary is 1 August through 31 July because the current UB200 match table stores kickoff timestamps but does not retain a trusted source season identifier. This convention is appropriate for the five European leagues used by the 11footy workflow; do not reuse it unchanged for calendar-year leagues.

Each season is scored independently, but the chronological training prefix is not reset at the season boundary: earlier completed seasons remain eligible training data, and only matches strictly before each target kickoff are used. Thus a 2024/25 evaluation can learn from eligible 2023/24 matches without using later 2024/25 outcomes. The report includes MAE, RMSE and Poisson NLL for both models, the improvement (positive means challenger is better), compared fixtures, challenger predictions and baseline abstentions for each competition-season pair. Season summaries are weighted by paired fixtures rather than averaging league means equally. Small samples must be treated as descriptive, not decisive.


### Probability calibration (1X2)

The chronological backtest records calibration separately from classification accuracy. It reports top-label ECE (confidence of the most likely outcome versus hit rate), classwise ECE (home win/draw/away win probabilities separately), and the maximum classwise calibration error. Reliability bins use ten fixed probability intervals; each bin exposes sample count, mean predicted probability and observed outcome frequency. Both raw probabilities and probabilities after online temperature scaling are reported. The temperature is fitted only from earlier out-of-time predictions (minimum 100 prior outcomes, bounded recent window), never from the target match or later results. Calibration metrics are diagnostics, not evidence of profitability. Interpret bins with small sample counts cautiously and compare log loss/Brier alongside ECE; ECE alone can hide local errors and depends on binning.


### Calibration des marchés binaires

Le backtest mesure séparément les probabilités brutes et recalibrées pour Over 2,5, Under 2,5, BTTS Oui/Non et handicaps de buts -1,5/+1,5 côté domicile et extérieur. Chaque marché dispose d'une température ajustée uniquement sur les résultats antérieurs (minimum 100 observations, fenêtre glissante maximale de 250), de Brier Score, Log Loss, ECE et de dix intervalles de fiabilité avec effectifs, probabilité moyenne et fréquence observée. Les marchés complémentaires (Over/Under, BTTS Oui/Non, handicaps opposés) doivent présenter des scores symétriques; des tests automatisés vérifient ces identités. Les lignes couvertes ici sont précisément 2,5 buts et ±1,5 but, pas toutes les lignes de bookmakers. Les handicaps asiatiques entiers et leurs remboursements ne sont pas évalués par ce rapport.
