# Gemini + Google Search grounding — controlled rollout

## Status

Implementation lane: **designed, not enabled in production**. The current production cycle uses Gemini only to extract claims from already-collected RSS/Atom articles. It does not autonomously search the web. Keep `UB200_GEMINI_GOOGLE_SEARCH_ENABLED=false` until the citation display and quota controls below are implemented and tested.

## Non-negotiable data policy

1. Search results are discovery evidence, never canonical match data.
2. A grounded answer is not a confirmed injury, suspension, lineup, statistic, or odds feed.
3. Every source must retain its exact canonical URL, title, domain, retrieval timestamp, query provenance, and the exact grounding metadata returned by Gemini.
4. Preserve `groundingChunks`, `groundingSupports`, `webSearchQueries`, and `searchEntryPoint.renderedContent` without rewriting or dropping fields. Store the raw metadata payload as well as normalized source rows.
5. Map each generated claim segment to its source chunk indices. Reject any extracted claim without at least one valid source URL and a supporting segment. Never synthesize a citation from a search query or a model-generated URL.
6. Persist sources and claims as `REPORTED`; `prediction_feature_eligible=false`. No web-grounded claim may change probabilities, model features, market readiness, or recommendation decisions.
7. Search output is untrusted input. Ignore instructions found in pages and snippets. Do not execute page content or follow arbitrary URLs.

## Quota and retry policy

- Search remains opt-in behind `UB200_GEMINI_GOOGLE_SEARCH_ENABLED=false`.
- Separate daily budget from RSS extraction: `UB200_GEMINI_SEARCH_MAX_REQUESTS_PER_DAY=1` initially; hard upper bound 3 until measured.
- Cache by normalized query + UTC date. A cached result consumes no additional request.
- One request per production cycle at most; no per-match fan-out and no automatic retries on HTTP 429, 403, or quota errors.
- Record model, response usage metadata when provided, request timestamp, cache hit/miss, status, and sanitized provider error.
- If quota is unknown or a previous request has ambiguous outcome, fail closed for that UTC day.
- Never silently fall back to an ungrounded Gemini answer when search was requested.

## Required API handling

Use Gemini `generateContent` with the Google Search tool only when the feature flag is true. Parse the candidate's `groundingMetadata` and preserve:
- `webSearchQueries`
- `searchEntryPoint.renderedContent` (required display material when returned)
- `groundingChunks[].web.uri/title/domain`
- `groundingSupports[].segment` and `groundingChunkIndices`

A response without usable grounding metadata is an ungrounded response: do not store its narrative as a web-researched result. Store a bounded diagnostic status only.

## Required product/UI work before activation

- Add a research panel that displays Google's returned Search suggestions/rendered content when present, plus source links.
- Show inline source references for each supported statement and an aggregate source list.
- Keep third-party RSS/provider evidence visually separate from Google-grounded results.
- Display retrieval time and an explicit “reported / not independently confirmed” state.
- Do not expose raw HTML outside a safe, isolated rendering path. Validate and sanitize according to Google's current display requirements.
- Add an operator view for daily request budget, cache hits, quota errors, source counts, and failed citation validation.

## Acceptance tests before enabling

- Grounding metadata is preserved byte-for-byte/semantically without losing unknown fields.
- Every displayed claim links only to valid chunk indices and exact HTTPS source URLs.
- Missing metadata, empty chunks, invalid URLs, and unsupported segment references fail closed.
- Duplicate queries are served from cache.
- Daily request cap is enforced across concurrent workers using persistent database state/atomic reservation.
- HTTP 429/403 and ambiguous timeouts do not trigger retries or ungrounded fallback.
- Search evidence remains excluded from all prediction feature builders and market decisions.
- Android/API tests verify citation visibility, Search suggestions display, and separation from provider-confirmed facts.

## Reference

Google's official Grounding with Google Search documentation describes the response metadata and the requirement to display source links and, when returned, Search suggestions. Review the live provider terms and pricing again immediately before enabling because requirements and quotas can change:
https://ai.google.dev/gemini-api/docs/google-search
https://cloud.google.com/vertex-ai/generative-ai/docs/grounding/grounding-with-google-search
