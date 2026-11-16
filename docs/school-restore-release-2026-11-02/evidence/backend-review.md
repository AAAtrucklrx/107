# Independent backend review

Reviewed `backend-review.patch`, the current affected source, the approved plan §4, and relevant caller/test context. No business source was edited, no server was accessed, and the backend test suite was not rerun. Local synthetic checks used `.venv-local/bin/python`, temporary SQLite storage, and `requests.Session.prepare_request` without sending HTTP traffic.

**Final finding recheck: approved for the reviewed backend scope; no open P1/P2 finding.** The initial issue and scope-fidelity observation below are retained as review history and are resolved by the final source. The final review ran only the four finding-specific regressions described at the end, not the full backend suite.

## Initial quality verdict

**Changes required: one confirmed P2 correctness issue; no P1 finding.** The implementation author has been informed and is adding a regression/fix. A follow-up review should confirm the corrected source before this verdict is marked approved.

### P2 — A deleted SSO cookie prevents the explicit expired-school state from being saved

- `xiaowo_web/auth/mobile_connections.py:73` submits the changed jar together with an explicit `('jw', 'reconnect_required')` conclusion.
- `xiaowo_web/auth/mobile_sessions.py:233` validates that jar before applying the conclusion; `xiaowo_web/auth/mobile.py:179` requires `SOURCEID_TGC` even for internal persistence of an already verified device.
- When the school removes the TGC, this raises `MISSING_TGC`, the reporter catches it at `mobile_connections.py:77`, and `xiaowo_web/api/routers/mobile_auth.py:163` ignores the false report result. The check returns the previously persisted `connected` state, so the APK receives `jw_session=true` after a definite reconnect-required result.

Reproduced with a real local `MobileAuth` device and reporter: start with JW connected, remove `SOURCEID_TGC` from the request client's jar, then report `connection=('jw', 'reconnect_required')`. Result: reporter `False`, database JW state still `connected`, revision remains `0 → 0`. The fix should preserve the external authorization requirement for TGC while allowing an already verified device to persist actual credential deletion and the explicit failed connection state. This must retain revoke/generation/conflict protection.

## Specification compliance

- **Final rotated cookies during upgrade:** the upgrade route passes the post-probe jar into the transaction; the legacy token is checked for revocation/expiry again inside `BEGIN IMMEDIATE`. The current source also normalizes post-probe aliases before authorization identity reads (`mobile.py:199`), preventing the old alias from being carried into those reads.
- **Domain, path, expiry and secure metadata:** the exporter keeps exact domain/path/expiry/secure/host-only fields, groups aliases by normalized host + path + name, selects only one uniquely changed variant, and rejects ambiguous rotations. Distinct paths remain distinct, broad parent domains are filtered, and no expiry is fabricated. A newer source change rejects empty domains in `apply_cookies`, avoiding Requests' empty-domain supercookie behavior.
- **Bounded rebase:** `update_connection_snapshot` rereads inside one immediate SQLite transaction, verifies live access/device state, and permits a stale revision only when canonical cookies, target connection state including timestamp, principal and connection generation match the original baseline. It retains unrelated fields from the current persisted payload. No distributed coordination or schema additions were introduced.
- **Logout and late workers:** revoked/expired devices are rejected before persistence. Parent/worker clones share the reporter lock but carry their own revision/cookie baseline. A genuine cookie or target-state conflict is rejected rather than replacing the winner.
- **Cookie-only state:** using `status=None` preserves the previous connection conclusion and `checked_at`. A temporary probe/reconnect failure raises the existing 503; middleware cleanup can still save rotated cookies without claiming a new check succeeded. The deleted-TGC exception above remains the confirmed gap in the reviewed revision.
- **Redirect exhaustion:** exhausting the eight-step loop returns unavailable; the existing route maps it to `SCHOOL_UNAVAILABLE`, preserving the previous connected conclusion rather than declaring a new login mandatory.
- **Diagnostics and compatibility:** added logs contain caller-owned stage/result/reason enums, a bounded numeric HTTP status, and elapsed time. They do not interpolate Cookie values, tickets, redirect URLs, upstream exception messages, or identities. Existing endpoint response fields/error codes and access/idle/absolute durations remain. No actual production 503 branch has been proven by this local review; the change adds diagnostic evidence collection, not proof of a production root cause.

## Limited scope-fidelity observation

`services/session_vault.py:119` sets `domain_specified=False` for a host-only cookie, but the default Requests/CookieJar policy still includes it in a prepared request to `https://sub.jw.ustc.edu.cn/`. This was confirmed with the project Python environment and `prepare_request`; no request was sent. The current reconnect loop restricts targets to exact allowlisted hosts, so this review has **not** demonstrated an actual route that sends a school credential to a subdomain. The author has been given the concrete policy finding and is adding a real prepared-header regression. Metadata-only assertions are insufficient to prove host-only transmission semantics.

## Validation status

The parent reported the existing 111 targeted backend checks as passing and the full backend suite as running under the implementation author. Those results were not independently rerun here. The confirmed local P2 reproduction demonstrates a case absent from that initial green set.

## Final finding-specific recheck

- **Deleted TGC / empty jar — resolved.** `mobile.py:148-149` allows an empty jar only for the internal `stored=True` path, and `mobile.py:180` retains the mandatory-TGC condition for external authorization. The existing atomic update can therefore persist the actual school-side deletion together with `reconnect_required`; the same live-device/revision/generation checks remain in place. Both TGC-only deletion and complete school-jar deletion now return the explicit reconnect state while retaining app identity.
- **Actual host-only transmission — resolved.** `cas_client.py:35-45` uses the internal `_SchoolSession` to apply `DomainStrictNonDomain` to Requests' merged outgoing jar, regenerate its Cookie header, and preserve that policy across automatic redirect copies. The reviewed tests exercise real prepared headers and a local fake HTTP adapter rather than inspecting metadata alone. Host, path and secure restrictions are verified; an exact-host cookie is omitted from the subdomain redirect request.
- Independent focused command: `.venv-local/bin/python -m pytest tests/web/test_school_restore_regressions.py -q -k 'school_deleted_credentials or restored_host_only_cookie or host_only_scope_is_preserved'` — **4 passed, 17 deselected in 3.04s**, exit 0.
- The implementation author's final full-suite evidence is **1825 passed** in `backend-report.md` / `backend-pytest-web.log`. This review does not claim to have independently rerun those 1825 cases.

The original production-diagnosis limitation remains: no live 503 root cause or real-device recovery outcome is established by this source review and synthetic validation.
