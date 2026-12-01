# Serverless Notes

[![CI](https://github.com/Joun-Mikhail/Serverless-Notes-API/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Joun-Mikhail/Serverless-Notes-API/actions/workflows/ci.yml)
![Python 3.13](https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-strict-3178C6?logo=typescript&logoColor=white)
![AWS SAM](https://img.shields.io/badge/IaC-AWS%20SAM-FF9900?logo=amazonaws&logoColor=white)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

**[Live demo](https://d11c0a7q5fx9qi.cloudfront.net)** · [Architecture](docs/architecture/ARCHITECTURE.md) · [API](docs/api/API.md) · [Security](docs/security/SECURITY.md)

**Secure serverless CRUD API with authentication** — a reference implementation for the bachelor thesis *Serverless CRUD API with Authentication* (Brno University of Technology, FEEC, Department of Telecommunications).

A multi-user private notes application: users register and sign in with Amazon Cognito, and create, read, update and delete notes through a REST API on API Gateway backed by Python Lambda functions and DynamoDB. Each note belongs to one user; nobody else can read or change it.

> **Status.** **Deployed to AWS (eu-north-1) and tested on 2026-11-17**: 38/38 live API checks (authentication, scopes, isolation, errors, CORS, throttling), the React app against real Cognito in a browser, CloudWatch logs and alarms, and a latency benchmark. Public site since 2026-11-17: **https://d11c0a7q5fx9qi.cloudfront.net** (S3 + CloudFront). Locally: 193 backend tests (99 % coverage), 66 frontend tests, 14 browser tests (including an axe accessibility audit), static analysis, template validation. Registration with a real mailbox, the e-mailed code, password reset and CRUD on the public site were checked manually by the project owner on 2026-11-17. Not verified: token expiry, wrong-issuer tokens, alarm notifications.

![Notes page in Local Demo mode](evidence/screenshots/03-notes-1280.png)

## Features

- The five endpoints required by the thesis: `POST /notes`, `GET /notes`, `GET /notes/{id}`, `PUT /notes/{id}`, `DELETE /notes/{id}`, with the specified status codes (201/200/400/401/403/404) plus 409, 413, 415, 429, 503
- JWT authentication at API Gateway (Cognito authorizer, access tokens with OAuth scopes `notes/read` / `notes/write`)
- Per-user ownership enforced atomically with DynamoDB conditional writes; optimistic locking; cursor pagination; strict input validation; uniform error envelope with request ids
- Efficient listing through a global secondary index (no table scans)
- Least-privilege IAM: one DynamoDB action per Lambda function
- Structured JSON logging, CloudWatch alarms, throttling
- Infrastructure as code (AWS SAM), CI on GitHub Actions, manual OIDC-based deploy workflow
- React web client: dashboard, notes, editor, interactive architecture explorer, API explorer, settings; light/dark theme; responsive; keyboard accessible
- **Local Demo mode**: the real backend code against an in-memory database with clearly labelled simulated users — runs without an AWS account

## Technology

| Layer | Technology |
|---|---|
| Compute | AWS Lambda, Python 3.13, arm64, no third-party runtime dependencies |
| API | Amazon API Gateway (REST API), Cognito user-pool authorizer |
| Data | Amazon DynamoDB (on-demand), GSI `byUser` |
| Identity | Amazon Cognito user pool, OAuth 2.0 Authorization Code + PKCE |
| Observability | Amazon CloudWatch Logs, metrics, alarms |
| Infrastructure | AWS SAM / CloudFormation, region `eu-north-1` (deployed) |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS |
| Quality | pytest, moto, ruff, mypy (strict), Vitest, Testing Library, Playwright, ESLint, cfn-lint |
| CI/CD | GitHub Actions |

## Architecture

```mermaid
flowchart LR
    U[Browser · React] -- sign in (PKCE) --> C[Cognito]
    U -- "HTTPS + Bearer access token" --> G[API Gateway<br/>Cognito authorizer]
    G --> L[Lambda × 5<br/>Python]
    L --> D[(DynamoDB<br/>table + byUser index)]
    L -. logs / metrics .-> W[CloudWatch]
```
Backend layering: `handlers` → `http.api_handler` → `operations` → `services` → `repositories` → DynamoDB. Full diagrams: [`docs/architecture/ARCHITECTURE.md`](docs/architecture/ARCHITECTURE.md).

## Quick start (no AWS needed)

Requirements: Python 3.13, Node.js 22, make.

```bash
make setup            # backend virtualenv + frontend npm ci
make demo-backend     # terminal 1: Local Demo backend on http://127.0.0.1:8787
make demo-frontend    # terminal 2: app on http://localhost:5173
```
Choose a demo identity (Alice, Bob or Carol). Data lives in memory and resets when the backend stops.

Talk to the API directly:
```bash
curl -s http://127.0.0.1:8787/notes -H 'Authorization: Demo alice'
```

## Tests and checks

```bash
make test             # backend (pytest + coverage) and frontend (vitest)
make test-e2e         # Playwright browser tests against the Local Demo
make lint typecheck   # ruff, eslint, mypy, tsc
make build            # production build of the frontend
make validate         # cfn-lint + sam validate   (pip install cfn-lint aws-sam-cli)
make audit            # pip-audit + npm audit
```
Latest results and what they do and do not prove: [`docs/testing/TESTING.md`](docs/testing/TESTING.md). Raw outputs: [`evidence/`](evidence).

## Deploying to AWS

```bash
cd infrastructure && cp samconfig.example.toml samconfig.toml && cd ..
make deploy           # sam validate + build + deploy (asks before changing anything)
make frontend-env     # writes frontend/.env.aws from the stack outputs
cd frontend && npm run dev:aws
make live-test        # real acceptance + security tests against the stack
make destroy          # delete everything
```
Step-by-step guide, parameters, costs and cleanup: [`docs/deployment/DEPLOYMENT.md`](docs/deployment/DEPLOYMENT.md). These commands have not yet been executed against a real account.

## Repository layout

```
backend/            Python package notes_api (handlers, operations, services, repositories, validation, security)
  local_demo/       Local Demo HTTP server (real handlers + in-memory DynamoDB)
  tests/            unit · integration · security
frontend/           React application, unit tests, Playwright tests
infrastructure/     SAM template, example config, parameters
scripts/            setup · deployment · cleanup · testing (benchmark, live API tests)
docs/               architecture · api (+ OpenAPI) · database · security · testing · deployment · performance · decisions
evidence/           test outputs, build logs, benchmark, screenshots
.github/workflows/  ci.yml, deploy.yml
```

## Documentation

| Document | Content |
|---|---|
| [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) | thesis requirements; previous approach vs this implementation |
| [docs/architecture/ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md) | components and 11 diagrams |
| [docs/api/API.md](docs/api/API.md) · [openapi.yaml](docs/api/openapi.yaml) | API contract |
| [docs/database/DATABASE.md](docs/database/DATABASE.md) | DynamoDB design |
| [docs/security/SECURITY.md](docs/security/SECURITY.md) | threat model, JWT, IAM, limitations |
| [docs/testing/TESTING.md](docs/testing/TESTING.md) | test strategy and executed results |
| [docs/deployment/DEPLOYMENT.md](docs/deployment/DEPLOYMENT.md) · [TROUBLESHOOTING.md](docs/deployment/TROUBLESHOOTING.md) | deployment and operations |
| [docs/performance/PERFORMANCE.md](docs/performance/PERFORMANCE.md) | performance and scalability evaluation |
| [AWS_COST_ANALYSIS.md](AWS_COST_ANALYSIS.md) · [docs/COSTS.md](docs/COSTS.md) | cost model |
| [docs/decisions/README.md](docs/decisions/README.md) | architecture decision records |
| [docs/CONVENTIONS.md](docs/CONVENTIONS.md) | code conventions, commands and security rules |

## Screenshots

| | |
|---|---|
| ![Sign-in (Local Demo)](evidence/screenshots/01-auth-demo-1280.png) | ![Dashboard](evidence/screenshots/02-dashboard-1280.png) |
| ![Editor](evidence/screenshots/04-editor-1280.png) | ![Architecture explorer](evidence/screenshots/05-architecture-1280.png) |
| ![API explorer](evidence/screenshots/06-api-explorer-1280.png) | ![Dark theme](evidence/screenshots/08-notes-dark-1280.png) |

These screenshots show the Local Demo; screenshots of the deployed system are `evidence/screenshots/aws-*.png`.

## Known limitations

- Development stage only (`Stage=dev`, no backups); the destroy scripts and the GitHub deploy workflow have not been executed (no OIDC role).
- Performance measured with one sequential client only (no concurrent load test); the cost estimate uses list prices, not a real bill.
- Hosted on the default `*.cloudfront.net` domain; there is no account-deletion screen.
- Throttling is per API stage, not per user; no MFA; no WAF. See `docs/security/SECURITY.md`.
- Search and sorting in the UI apply to loaded notes only (stated in the UI); there is no server-side search.
- Tested in Chromium only. The automated axe audit passes; no manual screen-reader review was done.

## License

MIT — see [LICENSE](LICENSE).
