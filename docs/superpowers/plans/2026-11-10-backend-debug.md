# Backend Debug Implementation Plan

> Execute inline using superpowers:executing-plans. No commits without explicit user request.

**Goal:** Reproduce and fix fallback evidence leakage, deliver a desktop login/question debug entry and correlated backend diagnostics without changing the product frontend or APK.
**Architecture:** Existing production HTTPS API and school PKCE authentication; separate Electron debug window with main-process token custody. Allowlisted final-run metadata is persisted with owned SSE events and logged as structured facts. Original product source and phone remain unchanged.
**Tech Stack:** Python/FastAPI/pytest; installed Electron, Node built-ins.
**Spec:** docs/backend-debug-2026-11-10/design.md

## Global Constraints
- No APK rebuild or frontend source edits. No unrelated dirty-tree changes or git commits.
- No raw questions, answers, cookies, tokens, profiles or thought text in diagnostic logs.
- Preserve tool cards and verified useful facts when generation fails.
- Use existing server backup/rollback and hash validation; no environment/database replacement.

## Review Focus
- Missed candidates must never reach model-failure prose: regression across circuit, empty, exception, streaming.
- Verified FAQ still readable: keep source attribution without internal scores.
- Diagnostics must exclude nested injected sensitive values: exact allowlist tests.
- Diagnostic access stays owner-scoped through SSE; old clients ignore optional fields.
- Desktop IPC origin and payload validation, school-domain allowlist, cancellation and logout cleanup.

### Task 1: fallback repair
- [ ] Add compose regressions with unrelated candidates; watch fail.
- [ ] Gate candidate fallback on candidates_found and render excerpts with source, never model-only summary.
- [ ] Preserve no-card tool output and official statistics; run related tests.

### Task 2: diagnostics
- [ ] Add tests for bounded allowlisted snapshot: route, known tool names/outcomes, timings, counts, fallback and rewrite flags; omit arbitrary strings.
- [ ] Add xiaowo_web/chat/diagnostics.py; attach diagnostics to final answer.completed payload and log correlated summary.
- [ ] Record compose fallback boolean in local runner retrieval. Run manager regression and full tests/web.

### Task 3: desktop debug entry
- [ ] Add tools/desktop-debug standalone Electron main/preload/HTML/JS, launched with existing installed runtime. No changes to old desktop or frontend.
- [ ] Main owns PKCE token, bootstrap/authorize/exchange, fixed API paths, school window, SSE stream, cancel/logout. Preload exposes narrow IPC only.
- [ ] Debug view renders text safely, shows run ID/events/diagnostics, keeps conversational context, reset conversation.
- [ ] Unit-test pure authentication/SSE helpers and input validation; anonymous live smoke; launch user-facing desktop entry for user school login.

### Task 4: release and review
- [ ] Fresh review of limited file list, resolve significant issues.
- [ ] Server baseline check, encrypted backup, scoped atomic deployment of backend files with rollback, live/readiness checks.
- [ ] Verify authenticated anonymous SSE diagnostics, revoke temporary token, write delivery record and launcher instructions.
