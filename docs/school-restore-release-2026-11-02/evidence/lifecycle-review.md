# Independent lifecycle review

Scope: approved plan §3A; `mobile/src/login/controller.ts`, `frontend/src/lib/mobile.ts`, `frontend/src/session/SessionProvider.tsx`, the related tests, and the small `beforeChatSend` caller boundary. Reviewed `client-review.patch` and the newer workspace source, including the config-failure request suppression added after the patch. No business source or tests were edited by this review, no server was contacted, and no complete frontend suite was rerun.

## Final finding recheck

**Approved for the reviewed scope: both P2 findings are resolved; no open P1/P2 finding.** The final review was restricted to the two reported findings and their fixes. The initial observations below are retained as review history.

- **Config-error lifetime — resolved.** `SessionProvider.tsx:78`, `:132-135`, `:198`, and `:289` keep config failures in independent state, preserve them through successful school notifications, and clear them on config success or login invalidation. Existing singleflight and failed-request suppression remain in place. The regression at `SessionProvider.mobile.test.tsx:154-164` verifies the error before and after delayed school success, one initial config request, one explicit recovery request, and error removal after recovery.
- **School-check access 401 — resolved.** `controller.ts:113-127` shares one renewal budget across metadata and school checking, reuses a concurrently rotated access token where available, and replays the failed request once. Existing owner/epoch checks guard the continuation. Near-expiry renewal still occurs before the cooldown at `:130-135`. A transient refresh failure retains the device credentials; a rejected refresh or a still-unauthorized bounded replay reaches the existing invalidation path. Regressions at `mobileSessionV2.test.ts:55-95` cover successful renewal, concurrent rotation, refresh 503 versus 401, repeated check 401, and a shared metadata/check renewal budget.

Independent focused verification after the author froze the fixes:

```text
cd frontend
npm exec vitest -- run src/lib/mobileSessionV2.test.ts src/session/SessionProvider.mobile.test.tsx -t 'check401|single device-renewal budget|a failed public config'
Test Files  2 passed (2)
Tests       7 passed | 27 skipped (34)
Exit code   0
```

The author additionally reports 74 targeted tests and TypeScript checks passing. Those broader checks were not rerun by this reviewer.

## Initial quality verdict

**Changes required: two P2 findings, no P1 finding.** Both have been sent to the lifecycle implementer with concrete reproduction steps. The access-401 behavior predates this patch but remains a gap against the approved plan's explicit renewal/identity rule; it is not described as a newly introduced regression.

### P2 — A later successful school notification clears an unresolved config failure

Initial reviewed locations: `SessionProvider.tsx:131-133`, `:183`, and `:123`.

For a v2 cold start, keep `/connections/check` pending and let `/config/public` return 503 first. The config catch sets a visible error. Then resolve the check successfully: the ready subscriber executes `setError(snapshot.error ?? null)` and removes the config error. The new same-owner failure suppression prevents another config attempt, and no successful config value has been cached. The UI is left with the temporary `1.0` config and no indication that an explicit reload is needed. The existing new config-failure test models this ordering but initially asserted only request count/reload success.

Keep config failure state independent from the school snapshot and preserve its visible error until config succeeds or the identity/lifecycle invalidates that result. Continue coalescing requests; do not reintroduce a request on every ready notification. Regression should assert that the config error is still visible after school success and clears only after successful explicit reload.

### P2 — A 401 from the school-check endpoint clears renewable device credentials

Initial reviewed locations: `controller.ts:128` and `:137`.

The session request has a renewal retry, but the subsequent `/auth/mobile/connections/check` request does not. Its 401 reaches the outer catch and calls `expired()` immediately. Access credentials can expire or become stale while the refresh credential remains valid; the endpoint's access-401 alone does not prove that the remembered device was revoked or that renewal failed.

Confirmed without network using the real controller/token store loaded through in-memory Sucrase transpilation: a valid remembered record, `/auth/mobile/session` returning 200, `/connections/check` rejecting `{status:401, code:'AUTH_REQUIRED'}`, and a successful refresh bundle available. Observed calls were only `['/auth/mobile/session', '/auth/mobile/connections/check']`; final phase was `login` and credentials were cleared. No refresh was attempted.

Use one bounded auth-recovery budget across session/check: reuse a concurrently rotated token where available, otherwise perform the existing refresh once and replay the rejected request. Keep owner/epoch guards. A refresh 503/timeout must retain the protected identity; confirmed refresh rejection or the bounded replay remaining unauthorized may invalidate it. Do not introduce an unbounded check/refresh loop.

## Specification and quality checks

- **Cold startup/cache-first identity:** valid protected identity is published with `verifying:true` before network completion. School restoration remains one session/check sequence in the normal path, and APK cache activation disables whole-resource prefetch.
- **Bounded checks:** success uses five minutes; failures use thirty seconds. The result is in memory, keyed by owner/API source, and recorded at completion. Manual force bypasses the cooldown while sharing any existing check Promise. There is no timer-driven polling.
- **Necessary credential renewal:** pending/near-expiry credentials are renewed before the cooldown test. This ordering meets the plan; the separate endpoint-401 gap is described above.
- **Account and late-result safety:** check continuations verify both controller epoch and credential owner. Rotation checks epoch and the original refresh credential. Next lifecycle actions clear cooldown/check references and abort the existing controller signal. Token writes retain their existing serialized/revision protection. No new late-success/late-failure resurrection path was found in the reviewed changes.
- **Network events:** only disconnected→connected changes trigger a network restoration check, and disposed listeners do not schedule checks. Foreground events share the controller flight/cooldown.
- **School 503:** a school-check failure keeps the protected account, sets `schoolSyncUnavailable`, and does not mark OS/app network offline unless the error is a network/offline code. Young receives its independent online allowance. No new whole-device logout on school 503 was found.
- **Public config:** pending same-owner requests join one Promise; only a successful response enters `saved.value`; successful config is reused and explicit reload can replace it. Owner/revision/ready checks discard old-account or invalidated outcomes. The newer failure-request suppression prevents repeated ready notifications from refetching; its error-display interaction is the first finding above.
- **WebView cleanup:** a delayed cleanup failure now emits the existing snapshot with `schoolLoginError`; it remains visible without dropping the protected account. Both success and failure honor epoch.
- **Chat wait/cancel:** `beforeChatSend` joins only the existing check. Its AbortSignal can cancel the wait without aborting a shared school check or starting another check. The caller checks auth epoch, request generation and abort status before `/chat/runs`. A handled school failure permits ordinary chat; there is no JW-connected requirement.

## Validation boundary

Reviewed tests cover cooldown/counts, renewal within cooldown, force joining, wait cancellation, delayed WebView errors, old-account config responses, successful config reuse, and school-503 identity/Young behavior. Existing suite results are supplied by the implementation/root agents; this review did not rerun a full suite. The local controller reproduction above establishes the second finding directly; the first has a deterministic ordering already represented by the existing provider test fixture and is being extended by the author.
