# Personal cache implementation report

Implemented the approved plan's personal-resource scope and allowance changes. No commits, dependencies, storage format changes, or additional timers were introduced. The four owned files were already untracked feature work and were edited in place without resetting other changes.

## Files

- `frontend/src/data/personalCache.ts`
- `frontend/src/data/PersonalDataProvider.tsx`
- `frontend/src/data/personalCache.test.ts`
- `frontend/src/data/PersonalDataProvider.test.tsx`

## Integration API

```ts
prefetchOnActivate?: boolean; // default true; APK passes false
activate(apiBase, studentId, revision, allowRefresh = true, allowYoungRefresh = allowRefresh)
refresh(force = true, keys: readonly ResourceKey[] = RESOURCE_KEYS): Promise<void>
```

`CacheState.refreshAllowed` and `CacheState.youngRefreshAllowed` are required booleans, false without an active account. Both change notifications reach the existing Provider subscription so visible-page effects can retry their own scope after connection recovery. The SessionProvider implementer confirmed these exact APIs and has wired them in.

## Behavior

- APK activation restores native data without requesting resources. Permission changes also respect the disabled prefetch option. Default Web behavior retains activation and newly permitted prefetch; closing a gate does not prefetch unrelated failed resources.
- Existing refresh flight tracks each requested key's force flag. A small pending map preserves new scopes, upgrades forced keys, and coalesces repeated requests. Pending work rechecks freshness and allowance before starting.
- Native-open continuations, pending scopes, and connection-retry continuations retain their requested keys and cancel when the owner generation changes.
- Young uses its own allowance and never invokes the JW retry callback for a Young-only request. A full manual refresh runs currently allowed Young work and shares one JW connection check, then refreshes only the originally blocked JW scope when allowed.
- `epoch` now represents account/lease cancellation across sequential resource batches. It advances on activation changes, suspension, clearing, and disposal; a Young batch no longer invalidates the concurrent JW check continuation. The existing single active resource batch, abort signal, owner checks, native lease, and serialized writes remain.
- Same-account reactivation resets canceled loading flags while retaining successful data. Snapshot serialization still writes only its previous DTO fields; allowance flags are not persisted.

## Verification

- First new-test run: `npm exec vitest -- run src/data/personalCache.test.ts` — 10 expected failures / 25 passed, demonstrating missing scoped behavior, disabled-prefetch support, separate gates, and opening/retry scope preservation.
- Additional gate-closing regression: 1 expected failure / 38 passed before restricting automatic prefetch to newly opened allowances.
- Final targeted integration run: `npm exec vitest -- run src/data/personalCache.test.ts src/data/PersonalDataProvider.test.tsx src/workspaces/PersonalPages.sync.test.tsx` — **46 passed, 3 files**, exit 0.
- `npm exec tsc -- -b` — exit 0.
- `git diff --check` on owned files — exit 0 (files are untracked, so this does not substitute for source/test review).

The cache file now has 39 tests. Added cases cover scope-only loading and freshness; mixed automatic/forced scopes during a flight; a new scope during a forced flight; account switching; native opening; independent Young and offline gates; all-resource manual refresh; shared/bounded JW retry; queued cancellation on logout/local clear; and allowance rechecking before draining.

Provider tests now use APK settings and verify collapsed Young/Today panels make no personal requests, opening selects only the expected resource, Young manual refresh stays scoped, and partial failure keeps the last successful section visible.

## Remaining validation

The root implementer owns the full frontend suite/build and end-to-end review after parallel edits settle; it explicitly requested avoiding an overlapping full-suite run. No real-device, deployed-server, or APK performance claims are made by this report. No known cache-specific failing tests remain.
