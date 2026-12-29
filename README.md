# Open Researcher

A local research workspace for turning a question into an editable brief, gathering web-search evidence, checking coverage, and producing a report whose citations resolve to verbatim retrieved excerpts.

This is an independent project. It is not affiliated with, endorsed by, or based on the code, branding, or assets of any other research application.

## Run locally

Requirements: Python 3.10 or newer. The application uses only the Python standard library and has no package-install step.

Configure a web-search provider and a language model, then start the local server.

**PowerShell**

```powershell
$env:TAVILY_API_KEY = "<your Tavily API key>"
$env:OPENAI_API_KEY = "<your model-provider API key>"
$env:OPENAI_MODEL = "gpt-4.1-mini"
python run.py
```

**macOS / Linux**

```sh
export TAVILY_API_KEY="<your Tavily API key>"
export OPENAI_API_KEY="<your model-provider API key>"
export OPENAI_MODEL="gpt-4.1-mini"
python3 run.py
```

Open the local URL printed at startup (normally <http://127.0.0.1:8765>). If the default port is unavailable, the app selects an available local port and prints its URL. Set `PORT` to a specific port before starting if needed. Do not put keys in source files, browser code, or committed configuration. Use your operating system's environment or secret-management features for persistent credentials.

## Deploy on Render

The repository includes `render.yaml` and `requirements.txt`. In Render, choose **Blueprint**, select this public GitHub repository, and allow it to create the `open-deep-researcher` web service.

Set `TAVILY_API_KEY` and `OPENAI_API_KEY` in Render's environment settings before first use. `OPENAI_MODEL` and `OPENAI_BASE_URL` default in `render.yaml`. `HOST=0.0.0.0` allows the platform to route HTTP traffic to the process; `PORT` is supplied automatically by Render.

For production, keep the service private or require authentication with a reverse proxy. This repository is a local/single-user application and does not implement accounts or run-state persistence. The environment variables and provider pricing/privacy documentation still apply to hosted use.

### Providers and cost

- **Search:** [Tavily's Search API](https://docs.tavily.com/documentation/api-reference/endpoint/search) (`https://api.tavily.com/search`), configured with `TAVILY_API_KEY`.
- **Language model:** an OpenAI-compatible [Chat Completions](https://developers.openai.com/api/reference/resources/chat) endpoint with JSON-object responses enabled. `OPENAI_API_KEY` and `OPENAI_MODEL` select the credential and model; `OPENAI_BASE_URL` optionally changes the API base URL and defaults to `https://api.openai.com/v1`. The model endpoint must use HTTPS, except an HTTP endpoint on localhost for a local model. Local models can omit `OPENAI_API_KEY`.
- Search depth maps to Tavily `fast`, `basic`, or `advanced`. Tavily documents different credit costs for these depths; comprehensive searches may use more credits. Model and search provider charges, quotas, retention, and terms depend on the services and model you select. Check their current terms before sending research.
- A typical run uses one model call to plan, one for gap analysis (when within configured limits), and one to draft the report. There is no silent sample-data or offline-research fallback. Missing or failing providers produce an explicit setup or run error.

## Use the workspace

1. Enter a research question. Optionally choose a scope, depth, publication-date range, and preferred source types.
2. Review and edit the proposed title, subquestions, and search queries; add or remove list items within the displayed bounds.
3. Start the run. Pause or resume at workflow boundaries, or cancel after the current provider request completes.
4. Inspect sources, retrieval metadata, ranking signals, and excerpts while results arrive. After synthesis, select a citation or source to see its exact excerpt and the claims that cite it.
5. Export a completed report as Markdown or JSON, including its bibliography.

Depth sets the initial search-plan size (focused: up to 2 queries; balanced: up to 3; comprehensive: up to 4). A bounded gap review may propose follow-up searches. Source-type choices guide query planning but are not provider-side filters. Date ranges guide queries and exclude results whose supplied publication date falls outside the range; results without a publication date are retained with an explicit warning.

## Workspace features

- **Live run stats**: sources kept, searches (and failures), model calls, duplicates merged and elapsed time, updated while the run proceeds.
- **Source filters**: search sources by title, site or excerpt text, or show only sources cited in the report or sources with caveats.
- **Follow-up research**: each unanswered question in a report has a *Research this* button that starts a new question with it.
- **Recent research**: completed reports are saved in **this browser's local storage only** (up to 12, about 2 MB). Reopen them after a server restart, delete one, or clear all. Nothing is uploaded and the server stores no history.
- **Copy, Print / PDF, Markdown and JSON export**: the print layout shows only the report and its source register, with source URLs.
- **Keyboard**: <kbd>Ctrl</kbd>/<kbd>Cmd</kbd>+<kbd>Enter</kbd> in the question box shapes the brief.

## Architecture

- `researcher/static/`: responsive HTML, CSS, and browser-side workflow, source inspector, report rendering, and exports.
- `researcher/server.py`: standard-library HTTP API, request bounds, loopback binding, and static assets.
- `researcher/providers.py`: Tavily Search and replaceable OpenAI-compatible provider adapters.
- `researcher/workflow.py`: brief validation, source normalization/deduplication, bounded orchestration, ranking, report synthesis, and exact-excerpt citation validation.
- `researcher/models.py`: typed data contracts for briefs, sources, evidence, citations, reports, and run state.

The server listens only on `127.0.0.1`; it is not an authenticated multi-user service and must not be exposed to a network. API keys remain in the server process. Provider requests use timeouts and response-size limits, and redirects are rejected. Source URLs are displayed as external links but are not fetched by this application, avoiding arbitrary URL fetches and server-side request forgery through retrieved links. Browser output is built with text nodes, not interpreted source HTML.

Retrieved excerpts are untrusted data. The model receives them as evidence with explicit instructions to ignore embedded commands, has no tools, and does not receive provider credentials. These measures reduce prompt-injection risk but cannot guarantee model compliance; inspect important findings at their original sources.

## Privacy and data handling

- Questions and brief details are sent to the configured model provider. Search queries are sent to Tavily. Retrieved search excerpts and source metadata are sent to the configured model provider for gap analysis and synthesis.
- The server does not log questions, excerpts, API keys, or provider responses. Its startup log only reports the local address and whether providers are configured.
- Research state is held in server memory only: up to 10 recent runs, with one active run at a time. Nothing is persisted to disk or restored after restart; stopping the server clears its run state. There is no past-run browser history or account system.
- Markdown and JSON exports are generated in the browser and downloaded to the user's device. Manage or delete those downloaded files using the operating system.
- No user documents are uploaded, and no source-page crawler is included. Evidence consists of excerpts returned by the configured search provider.

## Resource bounds

Set these optional environment variables before launching the server. Values outside the stated ranges cause a clear startup error.

| Variable | Default | Allowed range | Effect |
| --- | ---: | ---: | --- |
| `RESEARCH_MAX_SEARCHES` | 6 | 1–6 | Maximum Tavily searches in one run, including follow-ups |
| `RESEARCH_MAX_SOURCES` | 10 | 1–20 | Maximum distinct sources retained per run |
| `RESEARCH_MAX_RUN_SECONDS` | 240 | 30–600 | Active run time limit; time paused by the user is excluded |
| `RESEARCH_MAX_MODEL_CALLS` | 3 | 2–3 | Per-run planning, gap-analysis, and report model-call budget |

Each provider response is limited to 2 MB and each request has a timeout no longer than the remaining run budget. Transient provider failures (HTTP 408/425/429/5xx and network errors) are retried up to 2 times with exponential backoff (1 s, 2 s), but only while the remaining run budget allows; authentication (401/403) and bad-request errors are never retried. A failed search is recorded as a run warning with the provider's reason and counted in the run's usage. The app never substitutes sample data for a failed provider.

Every run exposes a `usage` record (shown under the progress bar): search calls, failed searches, model calls, raw results, duplicates merged and results rejected (unsafe URL, missing text, or outside the requested date range). Cancellation takes effect after an in-flight provider request returns. Completed evidence remains visible if a later step fails or the run is cancelled.

## Ranking and citations

Sources are deduplicated by normalized URL (tracking parameters are removed) and then by normalized title within the same publisher domain (archive or mirror copies on one site). At most 3 sources per publisher domain are kept so one site cannot dominate the evidence; a run warning says when this applied. Publication dates are kept only when the provider returns a parseable date and are never inferred; other sources are flagged **undated**. Excerpts or titles that contain text resembling instructions to an AI system (for example "ignore previous instructions") are flagged **possible_injection**, disclosed in the source list, inspector and Markdown export, and treated only as evidence. The flag is a heuristic and does not guarantee that the model was unaffected. Before synthesis, the visible rank combines provider relevance (60%), publication recency (20%), and a domain signal (20%). Recency uses a neutral score unless a date range or temporal wording in the question/subquestions makes it relevant. A `.gov`, `.edu`, or `.int` suffix receives a stronger domain signal; `.org` and other domains receive lower heuristic scores. These are signals, not a source-quality verdict. After synthesis, the rank also includes a publisher-domain diversity signal derived from co-citations: relevance 45%, recency 15%, domain signal 15%, and publisher-domain diversity 25%. Distinct domains do not prove independent ownership or corroboration.

The report keeps a finding only when its citation resolves to a retrieved source and its quote matches that source's search excerpt after whitespace normalization. Potential disagreements must cite at least two distinct publisher domains. This check verifies citation resolution and quoted text, not source accuracy, quote context beyond the returned excerpt, or the model's interpretation. Findings without a matching quote are omitted; if none remain, the run fails visibly and retains collected evidence.

## Tests

The tests use no network or API keys. Fixture providers in `researcher/testing.py` replay `evals/fixtures/search.json` and build reports mechanically from excerpts. They exist for tests and offline evaluation only, and the server never uses them.

```powershell
python -m unittest discover -s tests -v
python -m compileall -q researcher run.py
node --check researcher\static\app.js
```

## Evaluation

```powershell
python evals\run_eval.py --mode offline           # fixtures: pipeline mechanics only, not research quality
python evals\run_eval.py --mode live --limit 2    # real providers: costs money and sends the questions to them
python evals\score_annotations.py evals\results\<run>-annotations.csv
```

`evals/dataset.jsonl` has offline fixture items (deduplication, conflicting sources, publisher diversity, provider outage, rate limit, no results) and live questions with human-chosen expected domains. Results are written to `evals/results/` (git-ignored), named by mode so fixture and live results never mix.

| Metric | Definition | Limits |
| --- | --- | --- |
| `citation_resolution_rate` | Share of displayed citations whose source id is in the run's source list | Always 1.0 by construction, because unresolved citations are dropped. It is a regression check |
| `omitted_claim_rate` | Claims dropped by the exact-quote check / claims the model proposed | Measures how often the model mis-quotes, not whether kept claims are true |
| `domain_recall` | Share of `expected_domains` among retrieved publishers | Coarse, label-dependent |
| `duplicate_rate` | `duplicate_results / raw_results` | — |
| `failure_behaviour_ok` | Run fails visibly with no report exactly when the item expects a provider failure | — |
| `search_calls`, `failed_searches`, `model_calls`, `runtime_s` | From run usage and wall-clock time | Cost: multiply calls by your providers' current prices |

**Unsupported-claim rate (manual).** Each eval run writes an annotation CSV with one row per kept claim, with its cited URLs and quotes. Open the URLs and label each row `supported`, `partial` or `unsupported`, then run `score_annotations.py`. Rate = unsupported / labelled. Citations being present never establishes that a claim is correct.

Last offline run: 6/6 items behaved as expected (3 completed, 3 failed visibly on simulated outage, rate limit and empty results), no crashes, and the deliberately fabricated quote in each fixture report was removed. No live evaluation has been recorded yet.

## Known limitations

- Search coverage, publication dates, ranking scores, and excerpts depend on the configured providers; the app does not independently crawl or authenticate source pages.
- Domain-suffix scores and publisher-domain diversity are intentionally simple heuristics, not editorial assessments or proof of independent corroboration.
- Citation matching is an exact excerpt check, not semantic entailment verification. A human should review important claims and open primary sources.
- Provider-specific response formats, availability, pricing, and supported models can change. This implementation targets Tavily Search and OpenAI-compatible Chat Completions; it does not require paid services as a software dependency.
