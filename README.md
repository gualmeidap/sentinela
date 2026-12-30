[![English](https://img.shields.io/badge/English-0A66C2?style=for-the-badge)](README.md) [![Português](https://img.shields.io/badge/Portugu%C3%AAs-lightgrey?style=for-the-badge)](README.pt-BR.md)

# Sentinela

[![CI](https://github.com/gualmeidap/sentinela/actions/workflows/ci.yml/badge.svg)](https://github.com/gualmeidap/sentinela/actions/workflows/ci.yml)
![Java](https://img.shields.io/badge/Java-21-b07219)
![Spring Boot](https://img.shields.io/badge/Spring%20Boot-4.1.1-6DB33F)
![AWS](https://img.shields.io/badge/AWS-Always%20Free-FF9900)
![Status](https://img.shields.io/badge/status-in%20development-blue)

A portal that shows, on a single screen, the state of the systems I keep in production
— and what those systems did.

A personal project with two purposes: to have the dashboard for real, and to serve as a
portfolio for Java back-end roles.

**[See the live dashboard](https://ajswegtqzqq75cxnsidkrk4jxy0qqzjt.lambda-url.us-east-1.on.aws/)**
— a demo instance monitoring real public services (GitHub, Wikipedia). It runs entirely
on AWS, inside the Always Free tier.

## The problem

Ordinary monitoring answers one question: *is the system up?* Sentinela answers two.

1. **Availability** — is each system responding, and how fast.
2. **Business events** — what each system did. How many password resets succeeded
   today, how many failed, and why.

The second one is the differentiator. UptimeRobot, Grafana Loki and CloudWatch solve
the first very well, but none of them knows what a "password reset" or a "processed
invoice" is — that meaning only exists inside the monitored systems.

Knowing the system returned `200` in 180 ms doesn't tell you that password resets have
been failing for two hours because a dependency went down. The green dashboard and the
locked-out user coexist without contradicting each other, and that gap is exactly what
Sentinela covers.

## Personal data does not cross

A non-negotiable constraint: **no personal data enters Sentinela.** No name, student ID,
national ID, email or user identifier.

This is not about masking on display — the data never leaves the source system. Whoever
needs to know *who* did something checks the source system's audit log, which already
exists and is the right place for it.

Sentinela answers **what, where, when and with what result**. Never "with whom".

## Architecture

```mermaid
flowchart LR
    S["Monitored systems"]
    C["collector<br/>plain Java · Lambda + EventBridge"]
    A["api<br/>Spring Boot · Lambda"]
    DB[("DynamoDB<br/>30-day TTL")]
    W["web<br/>HTML/JS · Lambda"]

    C -->|"checks every 5 min"| S
    C -->|"writes availability"| DB
    S -->|"POST /eventos"| A
    A -->|"writes event / reads history"| DB
    W -->|"GET (REST)"| A
```

| Piece | What it does | Technology | State |
|---|---|---|---|
| `coletor/` | Every 5 min, calls each system and records whether it responded and how fast | Plain Java, Lambda + EventBridge | **live on AWS** |
| `api/` | Receives events published by the systems, reads history and exposes REST | Spring Boot on Lambda (Function URL) | **live on AWS** |
| `web/` | The dashboard page | Static HTML/JS, Lambda (Function URL) | **live on AWS** |
| — | Persistence | DynamoDB | **live on AWS** |

**The pieces never call each other.** The database is the only meeting point: the
collector writes, the API reads. One piece being down doesn't take the other down, and
each one starts, stops and scales on its own — which also makes it possible to run only
the API on a local machine, with no collector at all, which is how the project started.

### Repository layout

```
sentinela/
├── api/                      Spring Boot — the only piece with code today
│   ├── mvnw, mvnw.cmd        Maven Wrapper: build without installing Maven
│   ├── pom.xml
│   └── src/
│       ├── main/java/com/sentinela/api/
│       │   ├── sistema/          catalog of targets (fixed list, step 1)
│       │   ├── disponibilidade/  calculation rule, persistence and endpoints
│       │   ├── erro/             translating exceptions into HTTP responses
│       │   ├── dev/              synthetic data seeder (local profile)
│       │   └── ping/
│       └── test/java/com/sentinela/api/
├── coletor/                  plain Java, no Spring
│   ├── mvnw, mvnw.cmd
│   ├── pom.xml
│   ├── alvos.exemplo.properties
│   └── src/main/java/com/sentinela/coletor/
│       └── lambda/           entry point when running as a Lambda
├── pagina/                   Lambda that serves web/, no Spring and no adapter
│   ├── mvnw, mvnw.cmd
│   ├── pom.xml
│   └── src/main/java/com/sentinela/pagina/
│       └── ManipuladorDaPagina.java
├── docker-compose.yml        DynamoDB Local for development
├── infra/                    CloudFormation: what goes up to AWS
│   ├── README.md             estimated cost, decisions and how to remove everything (Portuguese)
│   ├── tabelas.yaml
│   ├── coletor.yaml
│   ├── api.yaml               the API Lambda behind a Function URL
│   ├── pagina.yaml            the page Lambda behind another Function URL
│   ├── empacotar_api.py       generates run.sh and zips it with the jar, without changing the build
│   ├── preparar_pagina.py     copies web/ into pagina/, swapping the API address
│   └── implantar.sh
└── web/                      static dashboard, no build — the source of truth for the page
    ├── index.html
    ├── estilo.css
    └── painel.js
```

## Decisions

### Why DynamoDB and not Postgres

The portal only has value if it stays on indefinitely, and RDS is not in the AWS Always
Free tier — a managed instance bills by the hour, idle or not. DynamoDB is, with 25 GB
and enough capacity for this load.

The cost of that choice would be complex queries, but they don't show up here:
everything the dashboard asks is "the records of system X in this time interval", which
is exactly the partition-key plus sort-key access DynamoDB was built for. No joins, no
ad-hoc reports, no long-term aggregation in v1. Choosing relational would mean paying a
fixed cost for flexibility the scope doesn't use.

### Why plain Java on Lambda and Spring Boot on the API

They are opposite execution profiles.

The collector runs every 5 minutes, makes a few HTTP calls and dies. Spring Boot's cold
start — several seconds bringing up the context and scanning classes — would be spent on
every invocation, to initialize infrastructure the function doesn't even use. Plain Java
starts in milliseconds.

The API is long-running: it starts once and stays — at least on the EC2 of the original
plan. In exchange for the more expensive startup you get dependency injection,
serialization, validation and error handling ready-made. Here Spring pays for itself.

### Why the API also became a Lambda instead of staying on EC2

The original plan was EC2, and it changed after a careful review: EC2 is only free for
the **account's first 12 months**, counted from creation — not from use. This account has
existed longer than that. Confirming the exact date would require one more IAM
permission just for that check, and the stated goal is to never pay anything — it wasn't
worth the risk of betting wrong.

The solution: the same Always Free architecture already used for the collector. The
Spring Boot code **didn't change a single line**. What makes it possible is the
[AWS Lambda Web Adapter](https://github.com/awslabs/aws-lambda-web-adapter), maintained
by AWS — an extension that runs next to the application, receives each Lambda invocation
and forwards it as an ordinary HTTP request to `localhost:8080`, the same port as always.
The application doesn't know it's on a Lambda; the only new file is a two-line `run.sh`
that runs `java -jar` on the jar that already existed.

The price of that choice, to be honest: unlike an always-on EC2, the Lambda "cools down"
after sitting idle. Measured for real on AWS, Spring Boot takes **8.2 seconds** to start;
since that goes past the ~9.8 s of initialization with extra CPU that Lambda offers,
`AWS_LWA_ASYNC_INIT` kicked in as expected — without restarting the function, just
pushing the rest of the wait to the first invocation (**10.6 s billed on it**). Later
calls, with the function already warm, answer in a few milliseconds — confirmed with a
real sequence: 15 ms, then 126 ms, then 4 ms. Trading uncertain money for a few seconds
of occasional waiting was the right trade here.

### Why the page also became a Lambda instead of S3 + CloudFront

Same investigation as EC2, similar result. **S3 has no Always Free** — only the account's
12 months, the same as the EC2 already ruled out. The real cost would be tiny (the whole
page is under 30 KB), but it wouldn't be *guaranteed* zero, and that guarantee was
exactly the deal.

CloudFront, on the other hand, **is truly Always Free** (1 TB of egress and 10 million
requests a month, forever) — but it usually needs an origin, and that origin is usually
the very S3 that was just ruled out.

The way out: the same architecture as the API and the collector. This Lambda, however,
doesn't use the AWS Lambda Web Adapter — there is no Spring Boot to adapt. It's a native
Lambda handler (`ManipuladorDaPagina::handleRequest`), with no external process and no
embedded HTTP server: the three files are packaged as resources inside the jar itself,
and the handler only decides which one to return from the request path. Its cold start is
a fraction of the API's, because there is no framework JVM to bring up — just a class and
a `Map`.

`web/` remains the single source of truth for the page, with no build and no framework.
`infra/preparar_pagina.py` copies the three files into the `pagina/` module before
packaging — and it is the only place where the API address, written in `painel.js`, is
swapped from the development `localhost` to the real public address. The copy is never
edited by hand; running the script again always overwrites it.

### Why a closed-code event, and not a running log

`tipo` (type) and `motivo` (reason) are codes from a closed list — never free text, never
a raw exception message.

Sooner or later a raw message carries a username or an internal path along with it, and
then personal data comes in through the back door without anyone having decided that. On
top of the risk, it breaks grouping: `"Connection refused to servidor-a"` and
`"Connection refused to servidor-b"` are two different strings and a single cause. With a
closed code, three failures for the same reason show up as "3 failures, all from the same
unavailable dependency" — which is the useful information. "3 failures" is not.

### Why the list of types and reasons lives in configuration

`tipo` and `motivo` are a closed list, but the list lives in `application.yml`, per
application — not in a Java `enum`. Adding a new code becomes a configuration change
instead of a recompile and deploy, without ceasing to be closed: whatever isn't declared
is refused with `400`.

The same configuration block declares who may publish, with which key, with which codes
and at what volume. Keeping the four together avoids the classic case of someone
registering a new key and forgetting the limit.

### Why context values only accept codes

The model allows extra context fields (`campus`, `fornecedorTipo`) as long as they don't
identify a person. But "doesn't identify a person" can't verify itself — so the rule
became format: the key must be declared in configuration, and the value must match
`^[a-z0-9][a-z0-9_.-]{0,39}$`.

`unidade_2` passes. `Joao da Silva` and `joao@exemplo.com` don't. It is a structural
barrier, not a request for goodwill from the publisher.

### How the DynamoDB tables were modeled

In a relational database you model the data and then write any query. In DynamoDB it's the
other way around: **the table is designed around the queries**, because whatever the key
doesn't serve requires scanning the whole table — which is what gets slow and expensive as
history grows.

Every dashboard question has the shape *"of system X, between such and such time"*, and
the keys come straight from that:

| | Checks | Events |
|---|---|---|
| Partition | `sistemaId` | `sistema` |
| Sort | `momento` | `momento#identificador` |

No query needs a scan. The 24 h strip is a sort-key range; the latest check is the same
partition in reverse order with limit 1.

**Two tables, not one.** There is a technique called *single-table design*, which puts
everything into one table; it pays off when a single query must bring entities of
different types at once. Here availability and events are always queried separately, so
it would charge complexity and deliver nothing.

**The sort keys are different on purpose.** For a check, the key is just the moment: if
the collector runs twice at the same instant, the second write replaces the first, and
writing becomes idempotent without a line of code — which matters once the collector is a
Lambda, which can be invoked twice for the same trigger. For an event, the key carries an
identifier along: two events can happen in the same millisecond, and overwriting there
would mean losing data with no error showing up.

**Provisioned capacity, not on-demand.** Always Free covers 25 provisioned read units and
25 write units; on-demand mode is billed per request. With 5 of each per table there is
ample headroom and the total stays well below the free limit.

**Native TTL:** each item carries the date it should expire, and DynamoDB deletes it on
its own — no cleanup routine to write or maintain.

### How many dependencies the collector carries, and why

Up to step 4 the collector declared **zero** runtime dependencies: HTTP client,
configuration reading and concurrency all ship with JDK 21. The jar was 17 KB.

That doesn't hold up for writing to DynamoDB. The protocol requires SigV4 signing, and
implementing cryptography by hand to save a library would be a bad trade. The SDK came
in, and the jar went to **6.9 MB** — about **700 ms** more at startup, which for a
function invoked every 5 minutes is a permanent cost.

What can be done is cutting the superfluous. By default the SDK brings two HTTP clients
(Netty and Apache), both full network servers; the Lambda makes few synchronous calls, so
both were excluded in favor of the simple JDK client.

The targets are still checked in parallel with Java 21 **virtual threads**. The wait is
network, not processing; in series, ten targets would cost the sum of ten waits — and
Lambda bills by execution time.

### Why the collector duplicates code from the API

The `Verificacao` class and the key format are nearly identical to the ones in `api/`, and
the duplication is deliberate. A jar shared between the two pieces would, over time,
become a coupling path: a change to the API's read format could break the collector
running in production without anyone having touched it.

The price of this choice is real and worth naming: **the only contract between the pieces
is the format of the item in the database**, and it can diverge without anything visibly
breaking — the collector writes, the API doesn't find it, and the dashboard is empty
without a single error line.

That's why the literal key format (`2026-09-01T10:00:00.000Z`) is pinned by a test on
**both** sides, and there is a test in the API that reads an item written in the exact
format of the collector.

That test isn't hypothetical: when the pieces first met, the API answered `500`. The
collector also records the elapsed time on failures — 5000 ms of timeout is different
information from 30 ms of connection refused — and the API's model refuses "didn't respond
with a response time". Both were right in isolation and incompatible together. The
reconciliation lives in the read: the time is only read when the target responded, because
"how long we waited before giving up" is not response time, and showing `5000 ms` next to a
red indicator would make the screen lie.

### Why the page has no framework

The dashboard is plain HTML, CSS and JavaScript. It's not purism: its destination is to be
served as is, without transformation — today by a Lambda, and a framework would add a
build step between writing and publishing, one more thing to break, version and maintain,
in exchange for a convenience that a screen with three cards doesn't need.

The business rule isn't there either. The strip, the percentage and the block state are
computed in the API; the page only draws what it receives. If the calculation lived in
JavaScript, it would have to be rewritten and tested again in any other consumer — and it
would leave the reach of the automated tests.

### Why the database is the only meeting point

The collector and the API never call each other — not even when both became Lambdas. If
the collector had to notify the API on every check, an API that was down (or cold, still
initializing) would become a hole in the history, and the two Lambdas would be coupled by
each other's availability, exactly the problem "they don't call each other" exists to
avoid. By writing straight to DynamoDB, the collector depends on nobody, and no VPC or NAT
Gateway — which bills by the hour just for existing — has to enter the bill.

## Event model

Each system publishes to `POST /eventos`, authenticated by the application's own key.

```json
{
  "sistema": "sistema-publicador",
  "tipo": "senha.redefinida",
  "resultado": "falha",
  "motivo": "dependencia_indisponivel",
  "ocorridoEm": "2026-08-30T14:20:11Z"
}
```

- `tipo` and `motivo` come from a closed list.
- `resultado` is `sucesso` (success) or `falha` (failure). `motivo` only appears on failure.
- Additional context fields are allowed as long as they don't identify a person (e.g.
  `campus`, `fornecedorTipo`).

Full guide, with a Python example and the reason behind each rule (in Portuguese):
[`infra/integracao-publicador.md`](infra/integracao-publicador.md).

## Endpoints

| Method | Route | What it does | State |
|---|---|---|---|
| `GET` | `/` | Starting point: service name and available endpoints | live |
| `GET` | `/ping` | Liveness check of the API itself | live |
| `GET` | `/sistemas` | Lists the monitored systems with each one's current state | live |
| `GET` | `/sistemas/{id}/disponibilidade` | Strip of the last 24 h in 15-minute blocks, with the percentage | live |
| `POST` | `/eventos` | Receives a business event, authenticated by the application key | live |
| `GET` | `/sistemas/{id}/eventos` | Day's count by type and result, failures by reason, and the latest events | live |

Every error comes out in ProblemDetail format (RFC 7807), with a stable `codigo` field so
the client can decide what to do without depending on the text:

| Situation | Status | `codigo` |
|---|---|---|
| Missing or unknown key | `401` | `chave_invalida` |
| Key publishing for another system | `403` | `publicacao_nao_autorizada` |
| Type or reason outside the closed list | `400` | `tipo_desconhecido`, `motivo_desconhecido` |
| Field the API doesn't know in the payload | `400` | `corpo_ilegivel` |
| Volume above the agreed limit | `429` | `limite_excedido` |

**No error response returns content from the request.** In a portal whose rule is that
personal data does not cross, the error message is precisely where it would pass through
unnoticed.

## Version 1 scope

Closed. Alerts, login, historical charts and long-term aggregated metrics are left for
later.

**Availability**
- A monitored system has a name and a URL. The list comes from external configuration,
  never from the repository.
- Check every 5 minutes: time, whether it responded, response time.
- On screen: green/red indicator, current response time and availability over the last
  24 h as a strip of 15-minute blocks.

**Events**
- `POST /eventos` with a key per application.
- A single publisher in v1, chosen because it has enough daily volume to validate the
  screen (dozens of events/day, against ~1 a day for the other candidates).
- On screen, per system: the day's count grouped by type and result ("47 success, 3
  failure") and a list of the latest events with time, type, result and reason. Failures
  are always grouped by reason.

**Volume containment**
- TTL on DynamoDB: records expire on their own, 30 days as a starting point.
- Write limit per application: if a system fires an abnormal volume, the portal stops
  accepting from that key and records the silencing.

## Two instances

Same code, two environments.

The **private** one monitors and receives events from the real systems, behind
authentication. The **public** one is this repository's demo: it monitors fictional
targets and receives synthetic events.

Nothing from the private instance — internal URL, system name, IP or key — appears in
code, versioned configuration, README or images. That is why the identifiers in this
document are generic, and why the list of targets always comes from external
configuration.

## How to run

Requires only **Java 21**. Maven ships with the repository (Maven Wrapper), so there is
no need to install Maven.

```bash
cd api && ./mvnw spring-boot:run
```

On PowerShell, use `.\mvnw.cmd spring-boot:run`. The application starts at
`http://localhost:8080`.

```bash
curl http://localhost:8080/sistemas
```

### The collector

Requires only Java 21. The list of targets **never** comes from the repository: copy
`coletor/alvos.exemplo.properties` to `alvos.properties` (blocked in `.gitignore`) and
edit it.

```bash
cd coletor && ./mvnw -q package && java -jar target/sentinela-coletor-0.0.1-SNAPSHOT.jar alvos.properties
```

Output of one round:

```
verificando 3 alvo(s), tempo limite de 5000 ms
  22:24:32  alvo-fora-do-ar         FORA         91 ms  CONEXAO_RECUSADA
  22:24:32  sentinela-api           no ar       112 ms  HTTP 200
  22:24:32  sentinela-painel        no ar       113 ms  HTTP 200
  3 alvo(s) verificado(s), 1 fora do ar
```

On Lambda there is no disk for a configuration file, so the list comes from the
`SENTINELA_ALVOS` environment variable, in the format `id=url;id=url`. The timeout comes
from `SENTINELA_TIMEOUT_MS` (default 5000).

For now the collector only prints the result: it and the API meet in the database, and the
shared database only exists from step 4.

### With DynamoDB instead of memory

Starts a copy of DynamoDB on your machine — no AWS account and no cost:

```bash
docker compose up -d
```

And the API pointing to it:

```bash
cd api && SPRING_PROFILES_ACTIVE=local,dynamo SENTINELA_DYNAMO_ENDPOINT=http://localhost:8001 SENTINELA_DYNAMO_CRIAR_TABELAS=true ./mvnw spring-boot:run
```

Without the `dynamo` profile, the in-memory repositories apply and the AWS SDK doesn't
even enter the context — you can run the application and the entire suite with no
database around. The integration tests are skipped when DynamoDB Local isn't up; in CI it
comes up from the same `docker-compose.yml`, so there they always run.

### The collector writing to the database

With DynamoDB Local up, the collector stops just printing:

```bash
cd coletor && SENTINELA_DYNAMO_TABELA=sentinela-verificacoes SENTINELA_DYNAMO_ENDPOINT=http://localhost:8001 java -jar target/sentinela-coletor-0.0.1-SNAPSHOT.jar alvos.properties
```

Without the `SENTINELA_DYNAMO_TABELA` variable it only prints, as before. With it, it does
both — and on Lambda what goes to standard output lands in CloudWatch Logs, so printing
is still useful.

Use the same ids as the API catalog in `alvos.properties`, otherwise the dashboard has
nowhere to show what was measured.

### On AWS

The [`infra/`](infra/) folder describes, in CloudFormation, what goes up: the two tables,
the three Lambda functions (collector, API and page), the IAM roles, the 5-minute schedule
and the two public addresses (Function URLs).

**Actual state, `publico` environment: everything is live.** Tables, collector, API and
page run for real in the AWS account —
**[the dashboard](https://ajswegtqzqq75cxnsidkrk4jxy0qqzjt.lambda-url.us-east-1.on.aws/)**
is the single link, served by the Lambda itself, calling the public API, reading from the
real DynamoDB. See [`infra/README.md`](infra/README.md) (in Portuguese) for the reason
behind each decision, the estimated cost and the procedure to remove everything.

**Expected cost: US$ 0/month, forever** — nothing here depends on the account's age. Usage
stays one or two orders of magnitude below each free-tier limit.

The `infra/implantar.sh` script shows each command and asks for confirmation before
running it. The list of targets isn't kept in any versioned file: it is typed in at deploy
time, because on a private instance it carries an internal URL.

### The dashboard

Serve the `web/` folder on any static server. Port 5500 is the one already authorized in
the API's CORS:

```bash
python -m http.server 5500 --directory web --bind 127.0.0.1
```

And open `http://127.0.0.1:5500`.

The API only answers origins declared in `sentinela.origens-permitidas`, in
`application.yml`. If you serve the page on another port, add the origin there —
otherwise the browser refuses the response and the page shows the connection warning.

In the `local` profile, which is the default, the application seeds 24 h of synthetic
checks at startup — the collector that produces real measurements only exists from step 5.
Without that, the endpoints would correctly answer an empty screen, and there would be no
way to check whether the strip and the percentage are right. Outside the `local` profile
nothing is seeded: synthetic data mixed with real measurement would be worse than no data.

To run the tests:

```bash
cd api && ./mvnw test
```

### The page as a Lambda, locally

`pagina/` is not needed to develop the page day to day — the `python -m http.server`
above is enough. It exists to reproduce locally exactly what runs on AWS, or to run the
handler tests:

```bash
python infra/preparar_pagina.py
cd pagina && ./mvnw test
```

Without an argument, the script copies `web/` as it is, without swapping the API address
— which is what CI does too.

## Current state

Each stage working before the next. Nothing goes up to AWS before running locally.

- [x] **1.** Local Spring Boot, local database, fixed list of systems in code,
      availability endpoints responding
- [x] **2.** Simple page reading from the local API
- [x] **3.** `POST /eventos` working locally, events sent by hand via curl
- [x] **4.** Swapping the local database for DynamoDB
- [x] **5.** Plain Java collector, local first, then on Lambda with EventBridge — checks in
      parallel, classifies each failure mode, writes to DynamoDB and **runs for real on
      AWS**, every 5 minutes, on its own
- [x] **6.** Deploy: API and page, both on Lambda with a Function URL — **everything live
      on AWS**: the collector measures and writes to DynamoDB; the API reads and writes;
      the page serves the dashboard and calls the API from the browser. A single link.
- [ ] **7.** Publishing of real events by the source system

As part of the scope and not as an extra, already in place: **118 tests** (79 in the API,
33 in the collector, 6 in the page) covering availability calculation, event aggregation by
reason, per-application write limit, rejection of malformed payloads, the collector's four
failure modes, the CORS rule and real reads/writes against DynamoDB Local; and **CI on
GitHub Actions** running everything on every push, in three parallel jobs with DynamoDB
Local itself coming up on the Linux runner — which is what catches what only breaks outside
Windows.

Explicit error handling covering each mode foreseen in the scope: a target that doesn't
respond (`TEMPO_ESGOTADO`, timeout), a target that is too slow (same code, elapsed time
recorded), a target with a closed port or nonexistent host (`CONEXAO_RECUSADA`, connection
refused), a target responding with an error (`STATUS_DE_ERRO`), and an invalid key, type,
reason or volume on `POST /eventos`, each with its own response code.

## Cost

AWS account on the free plan. An AWS Budgets alert configured before bringing up any
resource — including a "zero-spend budget", which warns at the first cent. No NAT Gateway,
which bills by the hour just for existing; no EC2 or S3, which are only free in the
account's 12 months, not by use. A preference always for what is in Always Free — that was
the criterion that decided DynamoDB, and later Lambda for all three pieces of code, the
page included.

The demo link is public and has no login, and AWS charges, rather than stops, when the free
tier runs out. So there are two brakes: the page stops refreshing when the tab is in the
background or idle for 10 minutes (a single forgotten tab would spend half the month's quota
by itself), and a **circuit breaker** turns off the API and the page if the call volume
spikes, with an email warning. Calculations and details in [`infra/README.md`](infra/README.md).

The events on the demo are made up: a small scheduled Lambda posts them every 30 minutes
through the same `POST /eventos` a real system would use, with its own random key.
