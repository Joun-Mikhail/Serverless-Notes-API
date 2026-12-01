# Serverless Notes — a secure serverless CRUD API with authentication

[![CI](https://github.com/Joun-Mikhail/Serverless-Notes-API/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Joun-Mikhail/Serverless-Notes-API/actions/workflows/ci.yml)
![Python 3.13](https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-strict-3178C6?logo=typescript&logoColor=white)
![AWS SAM](https://img.shields.io/badge/IaC-AWS%20SAM-FF9900?logo=amazonaws&logoColor=white)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

**[Live demo](https://d11c0a7q5fx9qi.cloudfront.net)** · [Architecture](docs/architecture/ARCHITECTURE.md) · [API](docs/api/API.md) · [Security](docs/security/SECURITY.md) · [Performance](docs/performance/PERFORMANCE.md) · [Costs](AWS_COST_ANALYSIS.md)

Bachelor thesis project · Brno University of Technology · Faculty of Electrical Engineering and Communication · Department of Telecommunications
Author: **Joun Mikhail** · Supervisor: doc. Ing. Lukáš Malina, Ph.D.

---

## In one minute

**What it is.** A notes application where every user has their own private notes. Users sign up, sign in, and then **create, read, update and delete** (CRUD) their notes through a REST API.

**What makes it interesting.** There is **no server to manage**. Every part runs on managed AWS services that start when a request arrives and scale on their own:

| Job | AWS service | In plain words |
|---|---|---|
| Who are you? | **Amazon Cognito** | Stores users and passwords, issues signed login tokens (JWT) |
| Front door | **Amazon API Gateway** | Receives HTTPS requests and **rejects anyone without a valid token** before my code runs |
| Business logic | **AWS Lambda** (5 Python functions) | One small function per operation: create, list, get, update, delete |
| Storage | **Amazon DynamoDB** | A managed NoSQL database; each note is stored with its owner's ID |
| Watching it | **Amazon CloudWatch** | Logs every request, collects metrics, raises alarms |
| Website | **S3 + CloudFront** | Hosts the React web app over HTTPS |

**The key promise:** *a user can only ever see and change their own notes* — enforced by the token at the gateway and again inside the database write itself.

![Dashboard of the web app](docs/images/app-dashboard.png)

---

## How a request travels through the system

![Architecture of the system](docs/thesis/figures/fig-architecture.png)

Follow the numbers in the diagram:

1. **The browser loads the web app** from CloudFront (static files from a private S3 bucket).
2. **The user signs in** with Cognito. The app uses the secure *Authorization Code + PKCE* flow.
3. **Cognito returns an access token** — a JWT signed with Cognito's private key (RS256). It says *who the user is* and *what they may do* (`notes/read`, `notes/write`).
4. **The app calls the API** over HTTPS with `Authorization: Bearer <token>`.
5. **API Gateway checks the token** (signature, expiry, issuer, scope). If anything is wrong → `401`/`403` and **Lambda is never called**. If it is valid, Lambda receives the user's verified ID (`sub`).
6. **Lambda reads or writes DynamoDB** using exactly one permitted action. Logs and metrics go to CloudWatch.

> **How to say it:** "The gateway is the bouncer, Cognito issues the ID cards, Lambda does the work, and DynamoDB is the filing cabinet where every drawer has the owner's name on it."

---

## The API

Five endpoints, all requiring a valid token:

| Method | Path | What it does | Success |
|---|---|---|---|
| `POST` | `/notes` | Create a note | `201 Created` |
| `GET` | `/notes` | List **my** notes, newest first (paginated) | `200 OK` |
| `GET` | `/notes/{id}` | Read one note | `200 OK` |
| `PUT` | `/notes/{id}` | Update a note | `200 OK` |
| `DELETE` | `/notes/{id}` | Delete a note | `200 OK` |

Errors always have the same shape, with a request ID that can be found in the logs:

```json
{ "error": { "code": "FORBIDDEN", "message": "You do not have access to this note", "requestId": "bec53b5e-..." } }
```

| Code | Meaning |
|---|---|
| `400` | Invalid input (e.g. empty title, unknown field) |
| `401` | No token, or token invalid/expired |
| `403` | The note exists but **belongs to someone else** |
| `404` | The note does not exist |
| `409` | Someone changed the note in the meantime (optimistic locking) |
| `429` | Too many requests (throttling) |

Full contract: [`docs/api/API.md`](docs/api/API.md) and [`openapi.yaml`](docs/api/openapi.yaml).

---

## Security in four ideas

**1. No token, no entry.** API Gateway verifies every token against Cognito's public keys. Invalid, expired or forged tokens are rejected before any of my code runs. *(Tested on AWS: 10/10 negative token tests, including an expired token.)*

**2. Identity comes only from the token.** The user ID is taken from the verified `sub` claim. The client can never send a `userId` — unknown fields are rejected.

**3. Ownership is checked inside the database write.** Updates and deletes use a DynamoDB *condition*: "change this item **only if** `userId` = the caller". The check and the write happen in one atomic step, so there is no gap to exploit.

![Bob trying to open Alice's note on the deployed system](docs/images/aws-isolation-forbidden.png)
*On the real AWS deployment: a second user opens another user's note and gets `403 FORBIDDEN`.*

**4. Least privilege.** Each Lambda function has permission for exactly one DynamoDB action (e.g. the delete function can only `DeleteItem`). Tokens stay in browser memory, logs never contain note content or tokens, data is encrypted at rest, and everything runs over HTTPS.

> **How to say it:** "Security is layered. Even if one layer had a bug, the next one still stops the attacker — the gateway checks the token, and the database refuses to change a note that isn't yours."

<details>
<summary><b>Sign-in flow in detail (OAuth 2.0 + PKCE)</b></summary>

![Sign-in flow](docs/thesis/figures/fig-auth-flow.png)

PKCE protects the sign-in: the app creates a random secret (`code_verifier`) and sends only its hash to Cognito. When exchanging the code for tokens it must present the original secret — so a stolen code is useless to anyone else.
</details>

<details>
<summary><b>One update request in detail (how 200 / 403 / 404 / 409 are decided)</b></summary>

![Update request sequence](docs/thesis/figures/fig-request-flow.png)

DynamoDB tries the conditional update. If the condition fails it returns the old item (`ALL_OLD`): no item → **404**, item owned by someone else → **403**, wrong version → **409**.
</details>

---

## Data model

![DynamoDB data model](docs/thesis/figures/fig-data-model.png)

- **Table** — partition key `noteId`, so any note can be found directly by its ID (needed to tell **403** apart from **404**).
- **Index `byUser`** — partition key `userId`, sort key `createdAt#noteId`, so "list my notes, newest first" is a fast **query**, never a full-table scan.

> **How to say it:** "The table answers *'give me note X'*, the index answers *'give me all of Alice's notes'*. Both are direct lookups, so the speed doesn't depend on how many notes exist in total."

---

## Results (measured on the real AWS deployment)

| What | Result |
|---|---|
| Live API acceptance tests | **38 / 38 passed** (auth, scopes, isolation, validation, errors, CORS, throttling) |
| Token security tests | **10 / 10 passed** (expired, forged and foreign-issuer tokens) |
| Automated tests | **193** backend (99 % coverage) · **118** frontend · **17** browser end-to-end incl. accessibility audit |
| Response time | Median **≈ 120 ms** end to end; inside Lambda only **≈ 10 ms** |
| Scaling | 1 → 8 parallel clients: median stayed 120–126 ms, throughput grew linearly, Lambda scaled to 8 instances, **0 errors** |
| Cost | Thesis-scale usage: **cents**; about **$0.90 / month** idle (alarm metrics) |

![Latency under concurrency](docs/thesis/figures/fig-latency-concurrency.png)

> **How to say it:** "Most of the 120 ms is network and TLS — my code itself takes about 10 ms. Adding more users didn't slow it down because AWS simply started more Lambda instances."

Details: [`PERFORMANCE.md`](docs/performance/PERFORMANCE.md) · [`SECURITY_EVALUATION.md`](docs/security/SECURITY_EVALUATION.md) · [`AWS_COST_ANALYSIS.md`](AWS_COST_ANALYSIS.md) · raw outputs in [`evidence/`](evidence)

---

## Why serverless instead of a traditional server?

| | Traditional server (e.g. EC2 VM) | This serverless design |
|---|---|---|
| Server maintenance | OS updates, patches, restarts | None — managed by AWS |
| Scaling | Configure load balancers, add machines | Automatic, per request |
| Cost when idle | Pay for the machine 24/7 | Almost zero — pay per request |
| Availability | Must design it yourself | Built into the managed services |
| Trade-offs | Full control, no cold starts | Cold starts (~0.4 s first request), vendor limits, AWS lock-in |

---

## Tour of the web app

**Notes list** — only the signed-in user's notes, newest first.
![Notes list](docs/images/app-notes.png)

**Editor** — validation limits shown live (title ≤ 200, content ≤ 20 000 characters); the version number stops an older copy from overwriting a newer change.
![Note editor](docs/images/app-editor.png)

**Architecture explorer** — an interactive page inside the app that explains each component. Useful for presenting the system.
![Architecture explorer](docs/images/app-architecture-explorer.png)

**Step-by-step walkthrough** of one `POST /notes` request, nine steps from browser to database.
![Request walkthrough](docs/images/app-architecture-walkthrough.png)

**Throttling handled gracefully** — on AWS, when the request limit is exceeded the API answers `429` and the app offers a retry.
![Throttled request on AWS](docs/images/aws-throttled-429.png)

The app also has an **API explorer**, a settings page, dark mode, a mobile layout, and a **Local Demo mode** that runs the real backend code without an AWS account.

---

## Run it locally (no AWS account needed)

Requirements: Python 3.13, Node.js 22, make.

```bash
make setup            # install backend + frontend dependencies
make demo-backend     # terminal 1: real handlers + in-memory database on http://127.0.0.1:8787
make demo-frontend    # terminal 2: web app on http://localhost:5173
```
Pick a demo user (Alice, Bob or Carol). Try opening Alice's note as Bob to see the `403`.

```bash
make test             # backend + frontend tests
make test-e2e         # browser tests
make lint typecheck   # static analysis
```

## Deploy to AWS

```bash
cd infrastructure && cp samconfig.example.toml samconfig.toml && cd ..
make deploy           # validate, build and deploy (shows the change set first)
make frontend-env     # point the web app at the deployed API
make live-test        # acceptance + security tests against the real stack
make destroy          # remove everything
```
Step-by-step guide: [`docs/deployment/DEPLOYMENT.md`](docs/deployment/DEPLOYMENT.md). The whole stack (33 resources) is defined in one file: [`infrastructure/template.yaml`](infrastructure/template.yaml).

---

## Repository layout

```
backend/          Python Lambda code: handlers → operations → services → repositories
  local_demo/     local server running the real handlers on an in-memory DynamoDB
  tests/          unit · integration · security tests
frontend/         React + TypeScript web app, unit and browser tests
infrastructure/   AWS SAM template (everything as code)
scripts/          deploy, cleanup, live tests, benchmarks, evidence collection
docs/             architecture · API · database · security · testing · performance · decisions
evidence/         raw test outputs, benchmarks, AWS evidence, screenshots
```

| Document | Content |
|---|---|
| [ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md) | components and diagrams |
| [API.md](docs/api/API.md) · [openapi.yaml](docs/api/openapi.yaml) | API contract |
| [DATABASE.md](docs/database/DATABASE.md) | DynamoDB design |
| [SECURITY.md](docs/security/SECURITY.md) · [SECURITY_EVALUATION.md](docs/security/SECURITY_EVALUATION.md) | threat model and evaluation |
| [TESTING.md](docs/testing/TESTING.md) | test strategy and results |
| [PERFORMANCE.md](docs/performance/PERFORMANCE.md) | latency, concurrency, throttling |
| [AWS_COST_ANALYSIS.md](AWS_COST_ANALYSIS.md) | cost model and real billing data |
| [decisions/README.md](docs/decisions/README.md) | why each design choice was made |
| [MONITORING_RELIABILITY.md](docs/operations/MONITORING_RELIABILITY.md) | logs, metrics, alarms |

---

## Questions a reviewer might ask

<details><summary><b>Why does another user's note give 403 and not 404?</b></summary>
The assignment asks to distinguish "not yours" from "doesn't exist". Because the table key is <code>noteId</code>, the system can find the note and see that it has a different owner.
</details>

<details><summary><b>Why a separate index (GSI) instead of a composite key?</b></summary>
With <code>userId + noteId</code> as the key, another user's note could not be found by ID, so the API could only ever answer 404. The <code>byUser</code> index keeps both: direct lookup by ID and a fast per-user list.
</details>

<details><summary><b>Why is the ownership check inside the DynamoDB condition?</b></summary>
If the code first read the note, checked the owner and then wrote, something could change between the two steps. A conditional write does the check and the change in one atomic operation.
</details>

<details><summary><b>Why five Lambda functions instead of one?</b></summary>
Each function gets only the one database permission it needs (least privilege) and can be monitored separately. The cost is a few more cold starts.
</details>

<details><summary><b>Why REST API and not the cheaper HTTP API?</b></summary>
The REST API supports the Cognito authorizer with per-route OAuth scopes and custom error responses, so gateway errors have the same JSON format as my own. At thesis scale the price difference is negligible.
</details>

<details><summary><b>Why eu-north-1 (Stockholm)?</b></summary>
The AWS account's organization policy blocks the other EU regions; the policy simulator confirmed this.
</details>

<details><summary><b>What is a cold start?</b></summary>
When Lambda needs a new instance it first loads the runtime and my code (~0.3–0.4 s). Later requests reuse the warm instance (~10 ms). I prepare the database client during start-up so the first request isn't slowed further.
</details>

<details><summary><b>What would you add next?</b></summary>
A mobile client, MFA, per-user rate limiting, a WAF, a custom domain, backups (point-in-time recovery), and a staging environment.
</details>

---

## Known limitations

- Development stage only (`Stage=dev`): no backups, no custom domain, no MFA, no WAF.
- Throttling is 10 requests/s (burst 20) per API method, not per user.
- Load tested up to 8 parallel clients (~60 requests/s) from one machine; higher scale is argued from AWS quotas, not measured.
- Cold starts add ~0.4 s to the first request of a new Lambda instance.
- Search and sorting in the UI apply to loaded notes only.

## License

MIT — see [LICENSE](LICENSE).
