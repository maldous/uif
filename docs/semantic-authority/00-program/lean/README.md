# Phase 0 Lean qualification toolchain

Proposed initial toolchain pin: Lean 4 v4.36.0 (stable release). No Mathlib dependency is needed for the installation smoke test.

## Installation and verification

From a network-enabled Linux environment, install the official Elan toolchain manager following https://lean-lang.org/install/manual/ (user-local installation; no root required for Lean itself). Then in this directory run:

    elan toolchain install leanprover/lean4:v4.36.0
    lean --version
    lake --version
    lean Smoke.lean

Retain toolchain/version output and the axiom audit. This smoke test is not a proof of the Phase 0 governance framework.

## Installation attempt — 12 December 2026

Current ChatGPT execution container: Debian 13, x86_64. No lean, lake or elan executable found. Direct GitHub release access and the official Elan installer both failed DNS resolution (curl exit 6); direct artifact retrieval was also unavailable. Lean installation and smoke execution are NOT COMPLETED. Native Z3 evidence is unaffected. No alternate host or production environment was modified.

Official stable release: https://github.com/leanprover/lean4/releases/tag/v4.36.0

Phase 0/1 Lean theorem qualification and acceptance remain open.
