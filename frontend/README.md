# Cloud research frontend

React + TypeScript + Vite portal for operator-owned experiment history, published models and evaluation results. The interface adapts to desktop, tablet and mobile widths. All UI text is English.

The cloud UI uses official `@carbon/react` components and `@carbon/icons-react`, with Carbon's White theme throughout. `src/styles.scss` uses Carbon spacing/type tokens for layout; forms, shell/navigation, buttons, tables, pagination, notifications and structured details use Carbon components. IBM Plex fonts are bundled locally by Vite. `src/local-preview/styles.css` is retained with the earlier local preview styling and is not loaded by the cloud entry point.

## Start

Configure `IDENTITY_DB_PASSWORD` and `CLOUD_INTERNAL_KEY` in addition to the existing Compose variables. Create an operator as described in [gateway setup](../gateway/README.md), then run:

```powershell
docker compose --profile ui up -d --build
```

Open http://127.0.0.1:3000 and sign in with the operator email/password. This account is separate from the development gateway Basic credentials. The browser receives an HttpOnly SameSite=Strict cookie valid for eight hours; JavaScript keeps only the operator summary. Refresh restores the account through `GET /auth/v1/me` before protected routes render. A temporary server outage offers retry without discarding the cookie. Sign out revokes the server session and clears the cookie. Neither passwords nor tokens are written to localStorage/sessionStorage. Set `WEB_SESSION_SECURE=true` for HTTPS deployments; HTTP localhost development uses a non-Secure cookie.

For local development, run `npm ci` and `npm run dev` in this directory. Vite forwards `/api` to http://127.0.0.1:8000. The production nginx container provides the same proxy. `npm run preview` has no API proxy.

## Implemented

- Desktop download selector in the navigation footer: Windows x64 and macOS Apple Silicon/Intel installers from the latest public GitHub release, with a releases-page fallback when lookup fails. Linux is not advertised without a build.
- Public `/how-it-works` quick guide, available without an operator session. Login uses a short system description and a locally served EMG photograph.

Login photo: courtesy of the researchers / MIT, [Muscle signals can pilot a robot](https://news.mit.edu/2020/conduct-a-bot-muscle-signals-can-pilot-robot-mit-csail-0427). MIT News makes downloadable images available for noncommercial use under CC BY-NC-ND and explicitly permits cropping to size; see [image reuse terms](https://news.mit.edu/terms-of-use). The locally served `public/images/emg-login.jpg` is unchanged; responsive CSS crops the display. Source: `https://news.mit.edu/sites/default/files/styles/news_article__image_gallery/public/images/202004/02%2520-%2520controlling%2520drone%2520option%25201.jpg?itok=2aIgfEiF`. This illustrates external EMG research, not a MyoControl trial or an MIT endorsement.

- Recordings: owner-scoped original recordings assembled from uploaded parts, real channel mapping/sample rate/length, source labels, pagination and complete JSON export. Visualization shows bounded signal previews and actual labelled intervals. Upload completeness and original capture status are separate; stopped/unknown captures never become calibration recordings through export. Older deployments expose explicitly identified transport parts as a fallback.

- Experiments: owner-filtered run history, execution location, status and reproducibility details. The **Experiment status** filter matches the entire owned registry on the server before pagination. Queued/running/succeeded/failed/interrupted are supported; **All statuses** or **Clear filters** restores the full list. Changing a filter resets the page; filtering survives refresh, detail/back navigation, shared URLs and retry after temporary failures. The shared `RegistryFilters` panel is configured through `config/collections.ts`, allowing other registries to declare supported filters without duplicating page/table UI.
- Workstation jobs: queue source fitting for LDA/SVM/MLP from explicitly selected uploaded recordings, view actual worker phases, retry failed/interrupted work as a new job and open the published model. Lost submission responses retain the same idempotency key.
- Models: published versions, family/condition, source/parent provenance and safe JSON package download.
- Results: executor-computed accuracy, balanced accuracy, macro F1, per-class metrics, confusion counts and rest false activation (N/A remains N/A). Compare two to six saved results only when target participant and frozen dataset digest match. Model, run and dataset links preserve provenance.
- Frozen datasets: immutable membership, participant, calibration/test role, repetitions and snapshot digest.
- Protected routes and direct record links, browser history, URL-based pagination, manual refresh, loading/error/empty states, centralized expired-session handling and cancellation of outdated requests.
- Field-level sign-in validation, disabled duplicate submissions, cleared rejected passwords and global render recovery through ErrorBoundary.

These screens read the new generic registry. Old synthetic `source_lda_runs` are not automatically migrated into it. An empty account has empty lists; the portal does not invent models or scientific results. Desktop publication stores reports and model artifacts atomically; the browser does not recalculate metrics. General training executes on an authenticated local workstation worker; the web queues and tracks jobs. Source packages preserve the original provenance identities for import in Desktop. New endpoints require deployment of the matching gateway and services.

## Local desktop scope

Live recognition, acquisition, calibration/adaptation, hand control and replay belong to Electron. `src/local-preview/SignalChart.tsx`, `src/local-preview/HandScene.tsx`, their dependencies and shared types remain in source for reuse. The cloud entry point does not import them, generate demo signals or execute recognition. The packaged Electron application is documented in [desktop](../desktop/README.md).

## Frontend assessment requirements

| Requirement                                        | Evidence                                                                                              |
| -------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| Modern SPA and bundler                             | React + TypeScript + Vite; `npm run build`.                                                           |
| Architecture, user flows and stack justification   | [Frontend architecture](ARCHITECTURE.md), including diagrams, route mapping and technology decisions. |
| Components, pages and API services                 | `src/components/`, `src/pages/`, `src/services/`; orchestration in hooks/context.                     |
| Form validation, global error handling and loading | `LoginForm`, `services/http`, `ErrorBoundary`, `AuthContext` and `useRegistry`.                       |
| Unit tests for at least three key components       | `LoginForm`, `RegistryTable`, `RegistryDetails` and `ErrorBoundary`; additional HTTP-client tests.    |
| Browser scenarios                                  | Nine Playwright scenarios, each run on desktop, tablet and mobile.                                    |

## Review the status filter

Open **Experiments** (`/experiments`), click **Filter experiments** in the table
toolbar and use **Experiment status** in the disclosed filter panel.
Choose a status whose experiments occur beyond the first unfiltered page: matching
records are retrieved across the whole registry. Pagination then traverses matching
records only. Open a row and return, reload, or share `/experiments?status=failed`;
the filter is retained. An empty match keeps the filters visible and offers reset.
The gateway and ML service both accept the validated `status` query parameter;
models/results reject this experiment-only filter. Owner isolation is unchanged.

Registry and recording tables use the same vertical cell padding, secondary-text
spacing, table-header inset and pagination boundary, including multiline rows.
The composition uses native Carbon `TableContainer`, `TableToolbar`,
`TableToolbarContent`, `IconButton`, `Select`, `Tag` and `Pagination`. Registry rows
use the XL two-line size (64 px) with matching header rows; supplementary values
are available via tooltips and details. Refresh and comparison actions live in
the toolbar. Filters remain operable during loading, empty and error states.
See [Carbon Data Table guidelines](https://www.carbondesignsystem.com/building-blocks/core/components/data-table/guidelines#formatting)
and [React Storybook](https://react.carbondesignsystem.com/?path=/docs/components-datatable-basic--overview).

## Verification

`npm run build` checks TypeScript and produces assets; CI builds and audits the frontend. Gateway integration tests exercise actual PostgreSQL registry queries and account isolation. IBM Plex is served from the same application, with system fallbacks. Data/protocol management, experiment submission and further metric visualizations remain separate work.

Run from `frontend/` using Node.js 24:

```powershell
npm ci
npm run format:check
npm run test:unit
npm run build
npx playwright install chromium
npm run test:e2e
```

There are 21 unit tests across components, browser session restoration and the HTTP client. Nine e2e scenarios run at 1440 px, 768 px and 390 px (27 executions):

1. Invalid/valid login, paginated experiments, details and browser Back, page-reload session restoration, model/results navigation, synced recordings and JSON download, N/A metrics and logout.
2. Protected deep-link restoration, API-error retry, empty registry, expired session and reauthentication.
3. Login introduction, compact platform download selector and public quick guide.
4. Release lookup failure retains a working releases-page link.
5. Original recording visualization, labels, channel selection and complete JSON export.
6. Saved-result comparison and incompatible-target/dataset rejection.
7. Workstation submission, lost-response idempotency, worker wait/failure/new retry and model links.
8. Portable source-package export preserves original provenance identities.
9. Server-wide experiment status filtering, filtered pagination, detail/back navigation, reload, outage recovery, empty/reset states and consistent multiline cell padding.

Playwright starts the production preview server on port 4173 and intercepts `/api` with isolated synthetic fixtures; it does not require Docker or real credentials and does not write to the database. These are frontend browser tests with a controlled API boundary. Backend/database integration is verified separately by gateway tests. The normal Docker app uses the actual API; no fixture data are bundled into production.

`npm run format` applies the shared formatting rules. CI checks formatting, runs unit tests, builds, installs Chromium, runs all e2e viewport projects and audits dependencies. Failure reports/traces are uploaded as an Actions artifact. Local generated reports are ignored by Git.
