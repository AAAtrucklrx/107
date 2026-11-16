# Independent whole-task review

**Latest verdict after remediation: APPROVE reviewed implementation, subject to root final full-suite/build and deployment validation. All five original findings and the qualified-hard-field integration defect are resolved in current code. Original findings below are retained as review history, not outstanding blockers.**

Reviewed against `review.diff` (pre-turn dirty baseline), implementation plan, original audit, current production code, and task reports. Read-only inspection and isolated direct parser/ranker/router plus read-only public SQLite reproductions; no business code edits, commits, deployment, personal data or whole-suite rerun. Files can change concurrently while implementers address findings. Line numbers below refer to the inspected version.

## Blocking findings

### P1 — Programme-only requests widen to public discovery when programme is unavailable

Location: `tools/advisor_tools.py:1952-1953`, new request adapter at `1741-1767`.

`parse_recommendation_request('只看培养方案推荐轻松课')` produces `mode=program_plan, program_only=True`. Calling the actual `recommend_courses.func(request=req)` with no resolvable programme returns 5 public courses: 交响乐赏析、西方油画艺术赏析、大学物理II、天体物理概观、速写技法. The no-programme branch unconditionally calls `_recommend_flat`; `program_only` only prevents exploratory supplements in the grouped branch. The appended fallback limitation cannot satisfy a hard scope. Reject/return unavailable instead when request.program_only is true and no programme can be established. Add a parser-to-tool regression for this mode, since the existing missing-programme test uses discovery mode and misses production parsing.

### P1 — Negated general-education scope is inverted

Location: `agents/qa/recommendation.py:24-28` (the unconditional `if '通识' in q`).

`不要通识课，推荐轻松课` parses `categories=['general']` with hard categories. Actual read-only public tool reproduction returned five general-education courses, including 交响乐赏析/西方油画艺术赏析/中国文化史, exactly the forbidden category. Handle negation before adding inclusion categories and preserve exclusion through catalog filtering. Similar `不限通识` wording must not become an inclusion constraint.

### P1 — Existing history causes unrelated new questions to become recommendations

Location: `agents/qa/nodes.py:1475-1480`; `agents/qa/recommendation.py:102-117`.

With history `[{role:'user',content:'推荐轻松艺术课'}]`, `_direct_tool_route({'query':'艺术史怎么复习', 'chat_history':history,...})` calls `recommend_courses` and preserves workload=low. `什么是文化` does likewise. The heuristic tests whether any history exists and whether current text contains one domain keyword, rather than confirming an active recommendation follow-up. `request_from_state` only resets on earlier non-domain messages, not the current topic change. Guard continuation with recommendation context and actual continuation language, and reset on current unrelated questions, including those sharing a domain word.

### P2 — Explicitly reselecting an excluded domain keeps the old exclusion

Location: `agents/qa/recommendation.py:84-96`.

`merge(parse('推荐轻松课，不要音乐'), parse('改成音乐课'))` returns `domains=[]` and `excluded_domains=['音乐']`. The comment says old exclusion is removed, but code instead removes the newly requested domain. Consequently the follow-up excludes all music despite explicitly requesting it. Remove overlapping old exclusions when a new positive domain is explicitly supplied, while retaining unrelated exclusions; verify both directions.

### P2 — Graduate-only source label disappears during presentation

Location: `tools/advisor_tools.py:1665-1669`; `agents/qa/recommendation_view.py:88-97`.

Discovery appends the graduate eligibility warning after workload and matching-domain reasons. `discovery_row` only takes first two reasons and does not read `eligibility_note` or classification eligibility. The same row feeds `discovery_summary`, so both the complete card details and model summary lose the specific research-graduate label when both earlier reasons exist. General qualification uncertainty is shown, but the requirement to distinguish graduate-only historical metadata is unmet. Carry the eligibility note independently into card and summary, not through a truncated reason list. This is a deterministic shape/flow finding; no claim that a particular graduate course occurs in current top five is needed.

## Found and already patched during review

P1 parser/ranker mismatch: parser produces `hard_fields=['preferences.teachers']` or `['preferences.attendance']`, original ranker checks unqualified field names. Isolated repro returned a Li teacher page for `只要王老师`, and unknown attendance for `必须不点名`. Current catalog now normalizes with `removeprefix('preferences.')`, and Task2/3 report records parser-to-tool regressions (49 tests). Treat resolved subject to final suite; do not regress unqualified direct callers.

## Subtask and whole-task judgment

- Task1: correct direction on clarified vague asks, public recommendations and domain separation, but **not complete** until negation, continuation context and reversal defects above are fixed. Brand-new `推荐几门课` correctly clarifies; clear preferences route directly. Existing test for unrelated history only covers weather, not same-domain new questions.
- Tasks2/3: full public loading, per-page sample-adjusted ranking before grouping, explicit domain vs weak interests, historical availability and no automatic interests overriding discovery are materially implemented. Prefix mismatch fixed during review. **Not complete** until programme-only unavailable handling is fixed; this is a hard-scope acceptance failure. Legacy call compatibility is intentionally retained. No independent performance regression found; reports record cold/warm full-pool benchmark rather than pretruncation.
- Task4: evidence remains page-local, dimensions separate, unknown explicit, contradictory text retained, source citations preserve teacher/term, and bounded snapshot cache prevents normal per-request full text scan. No additional confirmed blocking evidence extraction bug found in reviewed changes. This is bounded review, not proof of all Chinese negation forms.
- Cards/summary: lightweight layout and exact-course special-case are preserved; evidence counts, conflict/unknown and source link are retained. Specific graduate label loss needs correction. Frontend/browser validation remains root agent's responsibility.
- Whole task: **request changes** for confirmed hard-scope and context errors. Focused passing suites do not cover these integrated boundary cases. Final full backend/frontend verification should run after fixes; no deployment approval or production-success claim is made by this review.


## Remediation re-review — completed

Re-read the current parser/history/route, catalog filters/hard-field normalization, no-programme fallback, and presentation code. Independently reran the original reproductions in a fresh Python process against read-only public SQLite, with representative-review reads stubbed to avoid unrelated overhead. All assertions passed (7.12 seconds):

1. `只看培养方案推荐轻松课` → actual parser-to-tool output has zero recommendations and `scope_unavailable=program_only`.
2. `不要通识课，推荐轻松课` → actual parser-to-tool output is nonempty and every returned classification excludes `general`. New `excluded_categories` contract is honored by catalog filtering.
3. With previous `推荐轻松艺术课`, both `艺术史怎么复习` and `什么是文化` no longer route to recommendation, and the current request carries no old workload preference.
4. `推荐轻松课，不要音乐` followed by `改成音乐课` → positive music domain retained, exclusion removed, actual tool returns music candidates including 交响乐赏析、歌唱艺术、多元音乐文化与世界名曲欣赏.
5. Graduate-only eligibility note appears in both visible reason and open-status cells, and in the model summary, even with two earlier ordinary reasons.
6. Parser-produced qualified hard teacher and attendance constraints now exclude respectively the wrong teacher and unknown attendance in ranker.
7. New standalone `推荐几门课` clarifies; clear light-workload/art/general requests immediately call the recommendation tool.

Current subtask judgments: Task1 fixes resolve the reviewed scope/context issues; Tasks2/3 fixes resolve missing-programme scope and parser/ranker boundary issues; Task4 has no outstanding confirmed finding from this review; presentation fixes resolve source eligibility omission. No remaining confirmed blocker was found in this remediation review. The original **request changes** judgment above is superseded by **approve reviewed implementation**. This is not a claim of exhaustive natural-language coverage, full-suite success, visual browser acceptance, or production/deployment success; those broader checks remain with the root agent. No business code was edited during either review pass.

## Final scoped review — discovery composition and source alignment

Inspected `nodes.compose` discovery guard/prompt/fallback, `DISCOVERY_COMPOSE_PROMPT`, and `LegacyQaRunner` post-QA approved-candidate merge/clear logic, plus source-contract tests. No residual confirmed defect found in this scoped patch.

- The pure-discovery predicate excludes exact-course, programme and mixed tool outputs; runner matches the same semantic condition, adding defensive type checks.
- The dedicated formatted prompt consumes query and tool summary only. Extra invocation variables do not appear in prompt messages. Course evidence, uncertainty, graduate restrictions and source URLs remain available through the summary/cards.
- Local and approved retrieval candidates are cleared before runner source/evidence/cache-hash construction, and unused approved-index limitations are suppressed. Recommendation tool records remain.
- Compose clears candidates before all LLM-down/empty/exception fallback paths, preventing unrelated retrieved policy from returning during failure.
- Independently executed presentation + source-contract tests: **12 passed in 4.59 seconds**. Also executed a fresh LLM-down reproduction asserting an unrelated-policy sentinel never appears while course cards remain; passed.

Approval remains in place for the reviewed implementation. Actual generated length/content still needs the root's planned live-model check; tests verify prompt and evidence boundaries rather than promising deterministic model prose. No production code changed in this review.
