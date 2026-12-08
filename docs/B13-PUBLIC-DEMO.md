# B13 — static public demo

The public demo is the same FinAgentOS front end, built as a static bundle and
driven by one precomputed fixture instead of a local API. It exists so a
reviewer can explore the financial product without installing Python, running a
server, holding a credential or contacting a model.

It is **not** deployed by this repository, and nothing in this document claims
it is online.

## 1. One application, two modes

| | Local application | Static public demo |
|---|---|---|
| Data source | FastAPI + SQLite workspaces | `data/demo-fixture.json` |
| Computation | Python kernel at request time | precomputed at build time |
| Imports | CSV/XLSX upload | disabled, explained in the UI |
| Recompute | `verify recompute` | disabled |
| Human review | append-only ledger writes | recorded reviews only |
| AI | scripted or owner-approved provider | scripted traces only |
| Credentials | none for the demo company | none |
| Build flag | none | `VITE_FAOS_DEMO=1` |

The separation is a transport swap (`web/src/api.ts` exports `setTransport`),
not a second application. Pages, types, formatting and components are shared,
so the demo cannot drift into a different financial implementation. In a
`VITE_FAOS_DEMO=1` build the HTTP transport and its `/api/v1` paths are removed
from the bundle by dead-code elimination; the only transport installed is
`web/src/demo/staticTransport.ts`, which serves the fixture and refuses every
operation that needs the backend.

## 2. Generating the fixture

```
finagentos public-demo --out demo_site/dist
```

The generator (`src/finagentos/demo/public_demo.py`) does, in one process with
no network access:

1. initialises an isolated synthetic workspace in a temporary directory;
2. imports the seeded actual and budget datasets;
3. computes and persists the November 2026 snapshot;
4. reads the real HTTP payloads through the real FastAPI app (in-process
   `TestClient`, no socket): overview, P&L, variance, margins, drivers,
   decomposition, data quality, source evidence, contribution evidence;
5. runs the seven scripted agent scenarios and pairs one verified and one
   refused claim for the verification demonstration;
6. copies the generated HTML/Markdown/CSV reports;
7. writes `data/demo-fixture.json` with provenance and explicit limitations.

Determinism: two builds from two isolated workspaces produce byte-identical
`demo-fixture.json` and byte-identical report files
(`tests/integration/api/test_public_demo_fixture.py`). No wall clock, user name
or absolute path enters the document; strings are passed through a path
sanitiser and the test asserts the absence of `http://`, `https://`, `users/`,
`api_key` and `workspace.db`.

## 3. Building and viewing

```
cd web
npm ci
npm run build:demo          # tsc --noEmit && vite build --config vite.demo.config.ts --mode demo
cd ..
finagentos public-demo     # writes the fixture into demo_site/dist/data
python -m http.server 4173 --directory demo_site/dist
```

Open `http://127.0.0.1:4173/`. For a repository subpath (GitHub Pages project
URL), build with `FAOS_DEMO_BASE=/<repo>/` and re-generate the fixture; the
fixture and report URLs are resolved from Vite's `BASE_URL`.

`demo_site/dist` and `demo_site/data` are generated artefacts and are ignored
by Git.

## 4. What the demo shows

* **Landing page** — what the product does, who it is for, why deterministic
  calculation and independent verification matter, and an explicit statement
  that the bundle is precomputed, static and model-free.
* **Executive overview** — revenue 48,100, gross profit 37,535, operating
  result −22,085 with a favourable +915 variance, margins and percentage-point
  changes, all from the fixture.
* **Financial statements and variance** — the P&L hierarchy with actual,
  budget, variance, percentage, favourability and evidence.
* **Cost drivers** — signed contributions, ranking, reconciled other row and
  the explicit warning that a contribution is not a proven cause.
* **Source evidence** — the imported rows, batch ids and source digests behind
  a selected cell or contribution.
* **AI assistant** — the seven documented scripted questions replay their
  precomputed traces with tool calls, verified facts, unsupported claims,
  budget consumption and audit references. An unmatched question is refused
  with an explanation instead of an invented answer.
* **Verification centre** — the full claim ledger including the deliberately
  false claim (`agent-q7-wrong`, `value_mismatch`) next to a verified claim
  from the same context.
* **Reports** — the precomputed HTML report, Markdown report, variance CSV,
  claim ledger CSV and data-quality CSV, downloaded from static files.
* **Audit trail** — the scripted run records, labelled precomputed.

Two reporting periods (2026-10 and 2026-11) are exposed because the seeded
company has them; no trend series is invented.

## 5. Honesty rules enforced by the build

* No fake streaming, typing animation or "thinking" delay: the assistant view
  says the trace is precomputed and shows `precomputed scripted trace` instead
  of an execution duration.
* No invented token cost: charged tokens are the values the scripted runs
  actually recorded.
* Verification statuses were computed by the Python verifier at build time;
  the browser does not re-verify, and the fixture says so.
* Unsupported operations (import, compute, recompute, new review) are disabled
  with a visible explanation.

## 6. Validation performed

* `tests/integration/api/test_public_demo_fixture.py` — authoritative values,
  provenance, two-build byte identity, leak scan.
* `tests/integration/api/test_static_bundle_isolation.py` — the built bundle
  has no `/api/v1` path, no provider endpoint, no credential marker, and the
  reports are self-contained.
* Browser walkthrough of all eleven routes at 1440×1000 and 390×844 with the
  screenshots in `artifacts/b13-review/screenshots/`.
* Network trace of a loaded demo session: the only requests are same-origin
  assets under `/assets/`, `/data/`; no `/api/v1` call, no foreign origin.

## 7. Known limitations

* The demo answers only the listed questions; arbitrary questions need the
  local application.
* Only the seeded company and the two generated periods exist.
* Independent recomputation, imports and durable reviews are unavailable in
  this mode by design.
* The bundle is not published by this repository; deployment, the repository
  name and licensing remain owner decisions.
