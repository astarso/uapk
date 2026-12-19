# Status: grace7-flex

- Gate 1 — Product: APPROVED 2026-12-19
- Gate 2 — Architecture: APPROVED 2026-12-19
- Gate 3 — Program Design: APPROVED 2026-12-19
- Gate 4 — Slice plan: APPROVED 2026-12-19

## Slices
- [x] Slice 1 — tracer bullet: trusted model loader, module header parser, light graph/check, optional static gate in verify
- [ ] Slice 2 — context projection: rendered managed AGENTS.md blocks, context check/write CLI, stale/missing gates
- [ ] Slice 3 — structured logs: JSONL envelope/classifier validation, semantic assertions, logs CLI and summary
- [ ] Slice 4 — scenario runtime: scenario/contract links and log/contract validation after verify checks
- [ ] Slice 5 — trusted digest and replay/measure integration: effective runner hash, replay semantics, stale evidence
- [ ] Slice 6 — profiles and coverage: light/standard/strict completeness, prototype/anchor checks, graph lint outcomes
- [ ] Slice 7 — trace and distribution: graph/trace CLI, grace-trace.json, docs/examples/ADR/installer/manifest/tests
- [ ] Slice 8 — hardening and acceptance: full violation matrix, security/regression suite, independent review, records/merge

## Notes for a fresh session

- Goal: extend the accepted `poteto-grace` KIT from lightweight policy/evidence
  gates into a flexible, full GRACE-7-class verification mechanism.
- The scope is deliberately broader than the accepted `poteto-grace` feature:
  requirement/semantic traceability, generated agent context, structured
  logs with classifiers, end-to-end scenario proof, prototype-led requirement
  intake, and selectable rigor.
- Work locally only; no remote is configured. Do not change `main` directly.
  Implementation starts only after Gates 1-4 are explicitly approved.
