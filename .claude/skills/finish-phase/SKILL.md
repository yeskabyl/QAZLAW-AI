---
name: finish-phase
description: Close a roadmap phase of QAZLAW AI honestly. Use when the work of a phase is done and its acceptance criteria have to be checked and reported.
---

1. Run every check from `CLAUDE.md`. Fix what fails; do not skip or weaken a test to get there.
2. Take the acceptance criteria of the phase from `docs/roadmap.md` one by one. For each, name the test or the measurement that shows it. No evidence means the box stays empty.
3. Break three rules of the new code on purpose, one at a time, and see a test fail for each. Undo every change.
4. Compare `docs/architecture.md` with the code and correct whichever is wrong.
5. Add a section to `docs/phase-reports.md`: what works, how it was checked, what was not checked and why, numbers with their conditions.
6. Tick only the boxes that step 2 supports.
