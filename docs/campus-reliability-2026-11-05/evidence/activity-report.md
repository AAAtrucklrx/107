# Activity cache implementation — 2026-11-05

## Behavior

- Account-visible enrolment activity lists now share `PersonalCache.activities` across workspace unmounts and the existing Android encrypted snapshot across app restarts. Fresh for 15 minutes, retained for at most 30 days. Account change/logout/clear and late-response protections are inherited and covered by activity-specific tests.
- Resource requests are deduplicated per key: activities and Young start and render while a schedule read is still pending. Different keys do not abort or queue behind each other; multiple forced calls during one automatic read add at most one forced pass. Logout/account change abort every in-flight resource and cancel queued forced reads; the existing epoch/native lease protect late responses.
- Activities use the Young connectivity gate, not JW availability. No eager cold-start preload. Local text/category filtering never overwrites the complete snapshot; schema, owner, complete flag, total count and unique IDs are checked before persistence. Anonymous/demo paths remain in memory and cannot borrow a shared school token.
- First successful list is displayed immediately on subsequent entries; background refresh keeps it visible. Manual refresh sends `refresh=true`. Today uses the same complete snapshot and selects today's activities locally.
- Browser list calls bypass schedule recommendation and four synchronous detail fetches/sleeps. QA `query_activities` retains its ranking/enrichment behavior. Clicking an activity opens its stored summary immediately and requests detail separately; failure leaves the summary visible.
- Server list/detail data reuse the existing account+school-connection encrypted `PersonalResourceCache`, fresh for 15 minutes and hard-expiring at 24 hours. Authentication failures never fall back to another account or shared snapshots. Capture time is retained on fallback; raw upstream objects/tokens are never cached. School data deletion invalidates in-flight writes.

## HTTP contract

`GET /api/v1/campus/activities?limit=0[&refresh=true]` retains the existing route and adds `schema_version`, `scope`, `owner`, `complete`, `total` metadata. Only an unfiltered all-items result has `complete: true`. List descriptions are bounded summaries; item IDs remain stable.

`GET /api/v1/campus/activities/{activity_id}` is a normal authenticated read endpoint. It checks current account visibility against its list and returns `{item, owner, fetched_at, stale}`. Missing membership returns 404; expired school context 409; temporary upstream error 503. Detail fields are explicitly projected and access is checked again before response.

No new service, database, polling worker, token format or Android production code was added. SessionProvider changed only the activity request URL mapping. Native policy already accepts these display fields; one compatibility/security unit test was added.

## Verification

- RED evidence: `activity-backend-red.log` (cross-request cache and cheap-list behavior), `activity-frontend-red.log`, `activity-ui-red.log`, `activity-today-red.log`, `activity-api-red.log` (promoted browser owner / structured auth error), `activity-revocation-red.log` (revocation before returning cached detail), `activity-concurrency-red.log` (independent resources blocked by old batch queue), `activity-concurrency-epoch-red.log` (synchronous account switch during loading notification).
- Final targeted Python: **117 passed**, `activity-backend-scoped.log`.
- Final targeted frontend: **114 passed**, `activity-frontend-scoped.log`.
- Session/full-refresh integration follow-up: **65 passed**, `activity-session-final.log`. Automatic browser prefetch remains five academic resources without activities; the explicit “刷新全部个人数据” action correctly includes activities as the sixth resource. Each individual screen retains its scoped refresh. The older five-call manual-refresh assertion was updated, with exact automatic and forced URL sets verified.
- TypeScript build: exit 0, `activity-typecheck.log`.
- Whitespace diff validation: exit 0.
- Native: root reran successfully after the concurrent school-profile implementation, `native-final.log` (36 tests per root). The historical intermediate compiler failure in `activity-native-test.log` is resolved.
- Additional Python TTL/cache regression run: **21 passed**, `activity-concurrency-backend.log`. The older expiry regression now advances by `_CACHE_TTL + 1`; its 601-second jump was still fresh under the approved 15-minute policy. Its unavailable/no-shared-fallback assertions remain unchanged.
- Whole-project test, browser integration, APK build and deployment remain with root; no real school data was requested in these tests.

Synthetic normal-API counts: first list = one upstream list read; next HTTP list and filtered list = no extra read; explicit refresh = one extra list read; first detail = one detail read; repeated detail = none. Browsing = zero schedule reads and zero detail reads. A prior baseline simulation required four school HTTP requests again for each new request-scoped client.

## Integration boundary

The earlier first-load serial queue bottleneck is resolved in PersonalCache itself, without bypassing persistence or introducing another scheduler. Six targeted concurrency behaviors cover independent startup, same-key deduplication, one forced follow-up, Young gating, cancellation/late persistence, and synchronous account transition protection. Browser checks and the full suite/build/deployment are coordinated by root.

Changed paths and baseline diff: `activity-changed.json`, `activity-review.patch` (18 files). No commits or deployment.
