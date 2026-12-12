# UDE5014CM Coursework 2 — Data Science Project Report

**DRAFT FOR STUDENT REVIEW — NOT READY FOR FINAL SUBMISSION UNTIL THE FLAGGED COVER DETAILS AND APPROVAL RECORD ARE VERIFIED**

University: University of Digital Economics and Agriculture (UDEA)
Module: Data Science for Developers (UDE5014CM)
Coursework: CW2 — Data Science Project
Project title: Carbon Intensity Forecasting and Flexible Load Scheduling (working title; verify against approved title)
Student: Firdavsbek (surname not present in the project records)
Student ID: UNKNOWN — student must complete
Module leader: Sanjar Bekov
Academic year / semester: UNKNOWN — student must complete
Project approval reference / route: Project files cite “Protocol v4 Approved, 18 November 2026 04:48 UTC” and commit 604c45a; the approval artifact and commit are not present in this repository. Verify and attach the actual approval evidence.
Submission date: 12 December 2026 (late submission; actual upload time is controlled by the receiving service)
Repository: https://github.com/endless-sudo/ude5014cm-cw2
Code snapshot to assess: 1e79c4cac9f91301bea30fd3434b59be70ed2de6 (implementation and evidence checkpoint; report files follow in a separate commit)
Report word count: 3430 words (sections 1–6 only; references and appendices excluded)

## Contents

1. Project background and requirements
2. Data, methods and validation
3. Results
4. Discussion and stakeholder value
5. Implementation, reproducibility and evidence
6. Conclusion and reflection
References
Appendix A. AI development record

## 1. Project background and requirements

Electricity carbon intensity varies over time as the generation mix and system conditions change. A facility manager who can shift a flexible electrical load may be able to schedule some consumption when forecast intensity is lower. This project builds a small data pipeline and decision-support prototype around Great Britain’s half-hourly Carbon Intensity API. The intended user is a hypothetical facilities or energy manager responsible for a flexible 3 kWh load. No interview, user test or operational deployment with a named stakeholder is evidenced in the repository, so stakeholder needs in this report are treated as a reasoned use case rather than findings from consultation.

The project has three analytical questions. Q1 asks whether mean carbon intensity during 09:00–12:00 UTC is higher than during 00:00–06:00 UTC across eligible observed days. Q2 asks how saved forecasts perform against actual intensity on the held-out test period and whether candidate forecasting methods improve on the official API forecast. Q3 explores the emissions consequence of scheduling one 3 kWh flexible load in the overnight or morning period. These questions connect descriptive analysis, forecasting and a simple operational interpretation.

The software is designed to collect API responses, retain poll metadata and outcomes in Oracle, create point-in-time forecasts, and provide status, audit, analysis and dashboard functions. The collection design allocates 1,104 time slots across training, validation, buffer and test periods: 624 training slots, 144 validation slots, 48 buffer slots and 288 test slots. The buffer separates model selection from the final test window. The overall design intends to prevent future information from entering training: validation and final-freeze fits have manifests, test forecasts should be generated from information available before the target period, and a SQL leakage audit is included.

The scope is a research prototype rather than an automated control system. It does not control equipment, guarantee a reduction in emissions, or account for tariff, comfort, process, network or equipment constraints. Carbon intensity is an average system signal, not a complete measure of marginal emissions or the lifecycle impact of a specific intervention. A production decision would need to integrate those constraints and human approval.

The assessment brief awards marks for operational implementation, testing and validation, stakeholder value, substantive versioned progress and traceability, and a clean-checkout demonstration with clear ownership and explanation. The evidence in the current repository is a late, consolidated GitHub snapshot rather than four contemporaneous checkpoint versions. The project files also refer to a Protocol v4 approval receipt, but the approval artifact itself is absent. These are evidence limitations relevant to the checkpoint and reproducibility criteria; they are not repaired by this report.

## 2. Data, methods and validation

### 2.1 Data source and collection

The data source is the National Energy System Operator’s Carbon Intensity API for Great Britain. The API provides regional/national intensity values and forecasts, including half-hourly periods. The public API definitions describe endpoints used for intensity and forecast retrieval; the service is available without an API key. The API’s published material identifies the data licence as Creative Commons Attribution 4.0. The collector records outcomes and poll metadata, including status and response hashes. Exported CSV snapshots in `data/` were generated from the project’s own Oracle database on 12 December 2026. The exporter excludes raw quarantine payload bodies and secrets. These are evidence exports, not an independent source or a substitute for the underlying service.

The fixed experiment uses UTC timestamps and half-hour slots. The three-hour morning window is slots 18–23 (09:00–12:00 UTC); the six-hour overnight window is slots 0–11 (00:00–06:00 UTC). Q1 requires at least five of six morning observations and ten of twelve overnight observations on a day. This coverage rule avoids treating a mostly missing day as a complete comparison. Results are therefore conditional on the 21 days that met the stated rule and should not be generalized beyond the captured period without further data.

### 2.2 Capture quality and partitioning

At the status check on 12 December 2026, the database contained 1,104 scheduled slots. Of these, 1,055 were captured, 48 were marked `STARTUP_LOSS`, one buffer slot was marked `API_ERROR`, and none remained pending. Capture counts by partition were: training 576 captured and 48 startup losses; validation 144 captured; buffer 47 captured and one API error; test 288 captured. There were 1,009 forecast-bearing outcomes. The collector also recorded 645 day-seven checks, 1,020 snapshot polls, 1,056 outcome sweeps, and 2,721 poll records in the exported poll metadata snapshot. Two payloads were quarantined. The report does not infer their contents; raw quarantine bodies are not included in the public repository export.

The model-fit manifest table has records for validation day 1, day 2, day 3 and the final freeze. The active frozen candidate is M0, selected with validation MAE 34.3899 and RMSE 40.9024. The partition and fit metadata support traceability of the stored experiment, while the exact historical progress of four checkpoint submissions is not reproduced by the current Git history.

### 2.3 Statistical analysis for Q1

For each eligible day, the project computes the morning mean minus the overnight mean, in gCO2/kWh. The null hypothesis is that the population mean paired daily difference is zero or lower; the one-sided alternative is that morning intensity is higher. The point estimate is the arithmetic mean across eligible days. The implementation calculates moving-block bootstrap confidence intervals using block lengths of three and five days, 9,999 resamples and random seed 42. Blocks preserve some short-range serial dependence that an independent-day bootstrap would discard. Newey–West heteroskedasticity-and-autocorrelation-consistent inference uses a maximum lag of three. A paired Wilcoxon signed-rank test is reported as a robustness check.

The selected estimand is a paired daily contrast: each eligible day contributes one morning average and one overnight average, and the daily difference is the unit of analysis. Using paired differences controls for some day-level conditions shared by both windows, but it does not remove all temporal confounding. The point estimate is reported in gCO2/kWh and is not multiplied by the load size; the latter is considered separately in Q3. MAE summarizes the average absolute forecast error, whereas RMSE gives greater weight to large misses. Neither metric alone indicates whether a forecast is well calibrated, whether an action is feasible, or whether a user would save money or emissions.

The uncertainty procedures do not create more independent observations than the 21 eligible days. Bootstrap block size is a modeling choice, the sample is short, and the standard errors should not be read as a guarantee about future seasons. The project also reports a 10% trimmed mean, an analysis excluding the first two calendar days, weekday/weekend summaries, lag-one autocorrelation, and a first-half/second-half variance comparison. These checks are descriptive diagnostics, not a substitute for a larger out-of-period replication.

### 2.4 Forecast models and leakage controls for Q2

The planned candidate set consists of M0, the official API forecast; M1, a weekly-lag forecast; M2, a historical mean by half-hour-of-week; M3, a Ridge regression using cyclical time features, lagged intensity and the API forecast; and M4, a gradient-boosting regressor using the corresponding feature family. Candidate configurations are fitted and recorded in the validation manifests. The final frozen configuration is M0. The test metric query restricts M0 forecast selection to forecasts available by the prior-day 16:00 UTC cutoff. This is an appropriate point-in-time constraint for the declared operational horizon.

The included SQL leakage audit was reported as returning zero rows in the project’s earlier audit record. The present report does not independently claim that a clean-room reproduction of the entire database was completed. The exported manifest and query code permit inspection, but the database setup depends on an Oracle service and local `.env` configuration. Moreover, no saved decision records exist for the test period. Consequently, the measured test result is an M0 baseline only; a comparison of alternative models on saved test decisions cannot be reported. This missing record is a substantive analytical gap, not a value to impute.

### 2.5 Scenario calculation for Q3

For each of six observed days with available window summaries, the project computes an exploratory difference between overnight and morning average intensity and multiplies it by 3 kWh, then divides by 1,000 to express kg CO2 equivalent. Savings are calculated as (morning intensity minus overnight intensity) times 3 kWh / 1,000; positive values indicate a lower overnight average under this simplified scenario, while negative values indicate a higher overnight average. This is a simplified arithmetic scenario based on observed averages. It assumes the full 3 kWh load can move between the two windows and ignores actual dispatch, losses, marginal emissions, tariffs, operational feasibility and rebound effects. It is not measured or causal emissions reduction.

### 2.6 Software verification

The test suite now contains 21 passing tests, including API integration coverage for dashboard rendering without a live database, rejection of GET on the poll trigger, and successful dispatch through POST. The poll endpoint is POST-only and should remain bound to localhost because it does not implement authentication. The leakage audit, status command and analysis command are documented in the README. A clean-checkout reproduction of Oracle initialization, API collection, analysis and dashboard operation has not been demonstrated in this report; it requires a compatible local Oracle database and local credentials.

## 3. Results

### 3.1 Q1: morning versus overnight intensity

Across 21 eligible days, the mean morning-minus-overnight difference was 27.0238 gCO2/kWh, with a sample standard deviation of 32.0426. The three-day moving-block bootstrap 95% interval was 11.6861 to 38.8901 gCO2/kWh. The five-day interval was 14.7540 to 36.7540. The Newey–West HAC 95% interval was 14.4855 to 39.5621, with a one-sided p-value of 0.00002397. Under this sample and analysis plan, the evidence supports rejecting the null at the 5% level: morning intensity was higher on average than overnight intensity.

The robustness checks are directionally consistent overall. Excluding the first two calendar days gives a mean difference of 26.1623 (n=19). The 10% trimmed mean is 24.0539. The paired Wilcoxon signed-rank p-value is 0.000929 (n=21). The weekday mean difference is 36.5278 (n=15), while the weekend mean is 3.2639 (n=6). The lag-one autocorrelation of daily differences is 0.1000. The standard deviation is 24.1847 in the first half and 38.8968 in the second half, which indicates meaningful variation in spread over this short capture. Thus, the broad direction is not driven solely by the first two days or a few extreme values, but the weekday/weekend split and changing variance caution against a universal scheduling rule.

### 3.2 Q2: forecasting performance

On the 288 held-out test slots, the saved baseline result for M0 has MAE 46.50 and RMSE 54.2215 gCO2/kWh. These values describe the official API forecast under the query’s availability cutoff. The analysis results contain no alternative test model records because the saved-decision table contains zero rows. It is therefore not possible to claim that M1–M4 outperform M0, or to quantify an improvement over the baseline. The validation freeze selected M0 at validation MAE 34.3899 and RMSE 40.9024; validation performance is not a substitute for a test comparison.

### 3.3 Q3: 3 kWh exploratory scenario

The six-day scenario output contains both positive and negative daily values. With positive values defined as the morning-minus-overnight intensity difference, its arithmetic mean is approximately +0.0518 kg CO2 per day for this six-day subset. The daily values include both signs, so this small ex-post result does not establish reliable or realized emissions savings. The more defensible interpretation is that the relationship varies by day and the simplified scheduler should rely on current forecasts and constraints rather than a fixed clock-time rule. Because the scenario is ex-post, uses average intensity, and covers only six days, it is illustrative rather than an evaluation of actual savings.

### 3.4 Figures and evidence products

The repository includes five figures and machine-readable analysis results. Figure 4 explicitly states that model-versus-actual test comparisons are unavailable in the absence of saved decision records. The time-series and summary figures should be interpreted with the same limitations as the analyses above. The dated CSV exports provide scheduled outcome rows, poll metadata, and model-fit manifests. No personal data is intentionally included in those exports. The report and figures must be checked against the exact pushed code snapshot before final submission.

## 4. Discussion and stakeholder value

For a facilities manager considering a flexible load, the Q1 result suggests that the captured period had higher average intensity in the morning window than overnight. The effect size, about 27 gCO2/kWh, could inform a forecast-aware scheduling interface. However, the sample is brief, the weekend difference is much smaller than the weekday difference, and the variance differs across the capture. A sensible product implication is to show forecast intensity and uncertainty for candidate windows, with user-defined operational constraints, rather than hard-code “overnight is cleaner.”

The API baseline is useful because it provides an externally supplied forecast against which later saved decisions can be evaluated. The test MAE and RMSE offer a baseline reference, but they do not establish a model improvement or operational benefit. The missing saved-decision rows prevent the project from answering the most important comparative part of Q2. The Q3 scenario reinforces this caution: its six daily values include both signs and average to approximately +0.0518 kg CO2 per day under the stated calculation; this remains a small ex-post scenario, not realized savings. A stakeholder-facing claim of emissions reduction would therefore be premature.

A cautious user journey would present the next feasible operating windows, their forecast intensity and freshness, the underlying evidence coverage, and the constraints that rule out a window. A manager would choose or approve a schedule; the prototype would record the decision and later compare it with the outcome. The current application supplies parts of the data and analysis workflow, but it has not been evaluated with a real user and does not yet record the required test decisions. The described journey is therefore a design implication, not a tested feature claim.

The prototype’s stakeholder value is primarily in data capture, transparent forecast evaluation and auditability. It centralizes planned slots, outcomes, polling metadata, fit manifests, status summaries and analysis products. The dashboard and API can make project state inspectable. The post trigger’s lack of authentication is acceptable only for local demonstration; it must not be exposed to a network as configured. The prototype does not yet provide a validated workflow for an actual facility, load-specific constraints, carbon-aware control, audit-grade operational savings, or usability evidence from a stakeholder.

The most important next improvement is to complete a prospective test run that creates a saved decision record for every eligible test slot before the outcome is known. The record should preserve decision timestamp, model/configuration, feature cutoff, forecast value, chosen action and the reason for that action. After outcomes mature, a versioned evaluation should compare M0–M4 on identical timestamps, report coverage and uncertainty, and test a simple feasible scheduling policy against a clearly defined baseline. A second priority is a clean, reproducible database setup that does not depend on an undocumented local Oracle installation. A third is a short stakeholder interview or usability test, with consent and anonymized notes, to validate whether the proposed 3 kWh scenario and presentation match a real load-management task.

## 5. Implementation, reproducibility and evidence

The repository contains the Python application, Oracle schema and queries, tests, scripts, output figures, analysis JSON and dated CSV exports. The README gives installation and operation commands. The live collection is supported by documented counts and database-derived snapshots. Tests pass 21/21 in the project environment. Secrets have been removed from tracked project code, and `.env` is excluded. The API does not require an API key. The `POST`-only collector trigger and localhost binding reduce accidental exposure in the demonstration configuration.

Reproducing the full workflow still requires Python dependencies, Oracle Database Free 23ai (the observed database reported Oracle AI Database 26ai Free), a configured local `FREEPDB1` service, and operator-supplied credentials in `.env`. This is a material portability limitation against a strict clean-checkout criterion that expects no missing local service or private credential. The exported CSVs and JSON allow analysis of the captured snapshot without access to the original live database, but they do not provide a database-independent way to rerun all application behavior. The work should not be described as a fully self-contained or one-command reproducible submission.

The project is hosted in a private GitHub repository at `https://github.com/endless-sudo/ude5014cm-cw2`. The exact implementation and evidence commit hash is stated on the cover and is pushed to the private GitHub repository. This report should then be committed separately, so the code snapshot hash cited here identifies the implementation assessed and does not create a self-referential report hash. The GitHub history documents the current work but does not contain four dated, contemporaneous checkpoint submissions. Earlier project evidence references a protocol approval at 18 November 2026 04:48 UTC and commit 604c45a; that commit and an approval artifact are not present in the repository reviewed here. These statements need student verification against the original approval and checkpoint systems.

The CSV snapshots make the measured evidence easier to inspect without asking a reviewer to connect to the live database. The outcome export preserves the scheduled slots and statuses, the poll export records request metadata and response hashes, and the fit-manifest export records model fitting events. A hash supports integrity checking of the captured response representation but does not prove that the upstream source was correct. Nor do these exports preserve every implementation detail needed to rerun collection: service configuration, credentials, and the original live Oracle instance remain external. The export is an inspectable evidence layer, while the repository code and environment instructions remain necessary to understand how the rows were produced.

The application’s data handling has a narrow intended scope. The public repository contains aggregate intensity-derived records and poll metadata, not credentials or raw quarantine response bodies. A reviewer should still inspect the final tree for accidental local paths, secrets, cached database extracts and untracked files before sharing. The `.env.example` contains placeholders only. The exact final commit should be built from a clean working tree, with the generated report and this AI record included and with no local credentials committed.

This submission uses AI assistance recorded in Appendix A and `outputs/ai_development_log.md`. The log describes work actually performed on 12 December 2026 and identifies earlier AI use as undocumented in the current repository rather than asserting it did not occur. The student must review all generated prose and code, correct any inaccuracies, and complete the university’s required AI declaration in the prescribed format. This report does not claim authorship or verification by a stakeholder that did not occur.

## 6. Conclusion and reflection

The project has delivered a functioning collection and analysis prototype with a substantial captured dataset, a frozen validation baseline, an explicit leakage audit, analysis outputs, figures, CSV snapshots, API tests and operational documentation. For the captured 21 eligible days, morning average intensity exceeded overnight average by about 27.0 gCO2/kWh, with confidence intervals above zero under the stated methods. The result is promising for a forecast-aware decision-support use case, but it is limited by a short and non-seasonal sample and by differences between weekday and weekend estimates.

The strongest unresolved analytical gap is the absence of saved test-period decision records. The project can report the M0 test baseline but cannot support an alternative-model comparison or a robust claim about realized savings. The 3 kWh scenario is exploratory and its six-day mean is approximately +0.0518 kg CO2 per day under this signed comparison, but this is not realized savings. The operational evidence is stronger than the final comparative evaluation: 1,055 slots were captured, 21 tests pass, and model fitting and collection are documented, but database reproduction depends on a local Oracle setup.

If continuing the work, I would first instrument prospective decisions and preserve immutable point-in-time records, then repeat evaluation over a longer seasonal period and compare all candidates on a predeclared test protocol. I would package a clean database setup, verify it from a fresh checkout, add authentication before any non-local deployment, and test the interface with a real facilities stakeholder. I would also preserve each future milestone as it happens so that version history proves progress rather than reconstructing it after the fact. These are concrete improvements; they do not alter the actual submission dates or retroactively create missing checkpoint evidence.

## References

Carbon Intensity API (n.d.) *API definitions*. Available at: https://carbon-intensity.github.io/api-definitions/ (Accessed 12 December 2026).

Creative Commons (n.d.) *Attribution 4.0 International (CC BY 4.0)*. Available at: https://creativecommons.org/licenses/by/4.0/ (Accessed 12 December 2026).

Künsch, H.R. (1989) ‘The jackknife and the bootstrap for general stationary observations’, *The Annals of Statistics*, 17(3), pp. 1217–1241. doi:10.1214/aos/1176347265.

Newey, W.K. and West, K.D. (1987) ‘A simple, positive semi-definite, heteroskedasticity and autocorrelation consistent covariance matrix’, *Econometrica*, 55(3), pp. 703–708. doi:10.2307/1913610.

National Energy System Operator (n.d.) *National carbon intensity forecast*. Available at: https://www.neso.energy/data-portal/national-carbon-intensity-forecast (Accessed 12 December 2026).

Scikit-learn (n.d.) *Ridge regression* and *Gradient boosting regression*. Available at: https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.Ridge.html and https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.GradientBoostingRegressor.html (Accessed 12 December 2026).

FastAPI (n.d.) *FastAPI documentation*. Available at: https://fastapi.tiangolo.com/ (Accessed 12 December 2026).

## Appendix A. AI development record

A dated record of AI-assisted development is maintained in `outputs/ai_development_log.md`. On 12 December 2026, AI assistance was used to review project status, repair documentation and test coverage, add CSV snapshot export, generate analysis figures and results, and draft this report. The student remains responsible for checking the content, running and understanding the code, and declaring AI use according to the university’s current policy. AI use before the dated entry in this repository has not been independently reconstructed here; consult the original working records and add any missing truthful entries before submission.
