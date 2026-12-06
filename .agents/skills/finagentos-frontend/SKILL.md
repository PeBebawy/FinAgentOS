---
name: finagentos-frontend
description: Build accessible, evidence-led finance workspaces.
version: 1.0.0
---

# Finance workspace frontend

## When to use
Use for B12 and later browser UI, dashboards, financial tables, investigation workflows, reports and static demo design. Do not start frontend work during a backend-only milestone.

## Procedure
1. Read AGENTS.md, the PRD workflow/acceptance criteria and architecture UI/API/security sections. Inspect existing API contracts, design tokens and components before adding dependencies. Use React, TypeScript, Vite and Tailwind as approved; keep assets local and installation simple.
2. Design a consistent desktop-first professional finance workspace with responsive layouts. Use clear hierarchy, restrained neutral colours, compact readable tables, right-aligned tabular numbers, explicit currency/scale/period labels and consistent sign/variance conventions. Support keyboard navigation, focus visibility, semantic tables and accessible labels. Never communicate status only through colour.
3. Preserve the planned workflows: Workspace, Import & Validate, Model, Drivers, Investigation, Review & Export. Show loading, empty, missing, genuine zero, warning, blocked and failure states separately. Avoid dashboards that hide material data-quality issues.
4. Render authoritative values and formatted numeric strings from the API; do not recompute financial metrics in JavaScript. Keep large exact integers/decimal values as strings where needed. Display comparison basis and drill-through from metric to snapshot, source rows and provenance. Distinguish verified facts from interpretations, hypotheses and reviewer annotations.
5. Investigation UI shows tool calls, evidence, verification status, budget use and clear stop/error states. Do not imply that draft or unsupported content is verified. Do not silently dispatch a hosted model request; surface destination and consent when applicable.
6. Use safe text rendering, escape untrusted content, no unsafe raw HTML, and honor the local server security contract. No CDN, external fonts, analytics or telemetry by default. Keep the public static demo separate, synthetic and visibly precomputed; no hidden live inference or embedded secrets.
7. Use targeted component and Playwright workflow tests when available: imports, data quality, P&L, variance, evidence drill-through, report export, accessibility and offline/network behavior. Compare exported financial results against CLI/API output. Use dogfood for authorized user-flow review; do not copy proprietary competitor designs.

## Verification
Report implemented screens, API contracts, actual build/test results, screenshots if requested, accessibility checks, remaining UX limitations and demo/live distinctions. No premature features, publication or new infrastructure.
