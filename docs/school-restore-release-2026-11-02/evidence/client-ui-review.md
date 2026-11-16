# Independent cache and UI review

Reviewed the approved plan §3B/C/6, `cache-review.patch`, the non-lifecycle portions of `client-review.patch`, the current cache/UI implementations and their added tests. This review excluded my owned controller, mobile lifecycle and SessionProvider implementation. No implementation was changed and no full suite was rerun; root owns the combined validation currently in progress.

## Findings

### [P2] Ready-state connection retry reinitializes and unmounts chat

- `frontend/src/App.tsx:134`
- `frontend/src/workspaces/ProfileWorkspace.tsx:53`

Both ready-state retry buttons call `retryMobile`, whose existing contract is complete controller initialization. That enters `booting`; the application guard at `App.tsx:99` replaces the main UI with MobileLoginPage and unmounts the persistent ChatWorkspace. A user who has typed a draft and taps the top-level school-503 retry loses that draft. Reinitialization also resets the recovery lifecycle rather than joining the existing check. This conflicts with using the existing forced, single-flight check while leaving the app usable. Use the existing `reload()` for ready-state school retries; retain full initialization for the login/cleanup retry boundary. The callback wiring and unmount path are confirmed statically; no new UI reproduction test was run during this review.

### [P2] Capture authentication ownership before awaiting recovery

- `frontend/src/workspaces/ChatWorkspace.tsx:800`
- `frontend/src/workspaces/ChatWorkspace.tsx:820`

The new wait is followed by a request-generation/abort check, but that generation only changes when the component's identity effect cleanup or an explicit chat action runs. It does not capture authentication ownership before waiting. If the global authentication state changes and the pending recovery resolves before React commits the corresponding identity update/unmount, this continuation can enter `apiMutation` with the old prompt and the then-current device credentials. The API client captures its authentication epoch at send time, which is after this gap. Capture the existing `authEpoch()` before the wait and require it to match after the wait, alongside the current generation and abort checks. A focused test should advance authentication ownership and release the wait in the same batch before rerender cleanup; the two new wait tests currently cover cancellation and normal completion only. This is a static race analysis, not a claimed observed production cross-account send.

No P1 finding was established in this review. Both findings were sent to root while review was underway.

## Finding resolution recheck

Both P2 findings are resolved in the subsequently inspected source:

- `App.tsx:134` and `ProfileWorkspace.tsx:53` now call `reload()` for ready-state school retries. The login-page callback at `App.tsx:100` still uses full initialization, as intended. Root reproduced the draft loss in its synthetic native-bridge browser run, then recorded the passing rerun in `browser-green.log`; that log reports `syntheticOnly: true` and no errors. I reviewed the callback changes and the saved result rather than rerunning the broader browser suite.
- `ChatWorkspace.tsx:802-803` captures `authEpoch()` before waiting and includes it in `current()`, which is checked before sending at line 823. The added test invalidates that epoch and releases recovery in the same act batch, covering the gap described above. I reviewed the test and `chat-owner-green.log` (35 tests passed); root also retained its prior red run.

This recheck was limited to these two findings. No unresolved P1/P2 finding remains from this independent cache/UI review. Lifecycle corrections were handled separately and are recorded in `lifecycle-report.md`.

## Specification review

- Scoped requests: `personalCache.ts:259-310` filters only requested keys; the active and queued maps retain per-key force intent. A new scope during a flight is queued rather than dropped. The opening continuation and JW retry continuation preserve the original scopes and generation.
- APK activation and allowance changes: `personalCache.ts:198-229` honor the opt-out prefetch option. Default Web activation still prefetches; closing a gate does not trigger an unrelated prefetch.
- Recovery completion: Academic (`AcademicWorkspace.tsx:765`), Today (`ChatWorkspace.tsx:153`) and Young (`YoungCard.tsx:12`) depend on the relevant allowance flags. Visible scopes therefore retry after allowance becomes available without relying on whole-cache activation fetches.
- Failed first timetable: `AcademicWorkspace.tsx:783-808` keeps the CAS tab navigation and places loading/unavailable content inside the selected tab. Each tab refresh selects exactly its own key.
- Today and Young: Today requires `active && todayPopupOpen` at `ChatWorkspace.tsx:1027`, and requests schedule only. Young requests only after expansion and uses its independent permission. Young-only refresh does not call the JW retry callback (`personalCache.ts:264-265`).
- Explicit full refresh: the Profile action remains the sole intentional all-resource UI action and is labeled “刷新全部个人数据” (`ProfileWorkspace.tsx:52`). Allowed Young can proceed while a bounded JW retry recovers only blocked JW keys.
- Campus: `CampusWorkspace.tsx:306-312` starts only the selected services/activities loader and reuses results for the mounted page lifecycle. Tools do not cause either loader to run. Existing explicit retry/search/filter actions remain available.
- Connection labels: App, Profile and AccountMenu use recovery/temporary-school-unavailable labels rather than claiming cached JW state is currently verified. School uncertainty does not itself hide personal navigation.
- First question: waiting and user cancellation are wired and tested, but the ownership gap above should be closed before claiming the full plan's post-wait account guard.

## Quality review

The cache changes extend existing state and Promise coordination without introducing a new scheduler, persistent schema, service or background fetch loop. Identity/lease cancellation remains centralized in `cancelRefresh`; queued callbacks recheck generations before touching current state. The reviewed tests exercise automatic/forced duplicate scopes, changed pages during a flight, native-open continuation, account switches, local clear/logout cancellation, independent Young allowance, bounded JW retry and partial-result preservation. UI tests check failed timetable navigation, recovery-gate follow-up, closed/open panels and campus loader counts.

Default cache prefetch and non-CAS demo loading remain compatible with existing Web behavior. This review did not find another cache-specific blocking issue. Real-device cold start/foreground timing and the actual school-503 path remain acceptance work; static review and synthetic tests do not establish those production outcomes.
