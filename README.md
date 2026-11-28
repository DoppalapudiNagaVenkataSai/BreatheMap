# BreatheMap — Breathe Less Pollution on Every Trip

**An Urban Air Quality & Exposure-Aware Travel Assistant** built with **FastAPI**, **Leaflet**, **Open-Meteo**, **OpenStreetMap services**, **Google Gemini**, and **Cloud Firestore**.

> **Core philosophy:** *Python decides deterministically; Gemini explains in plain English.*  
> Every AQI calculation, inhaled PM2.5 dose, departure-time recommendation, and community safety rule is computed deterministically in pure Python—never guessed by an LLM.

---

## Table of Contents
- [The Problem BreatheMap Solves](#the-problem-breathemap-solves)
- [What the Website Does (4 Core Views)](#what-the-website-does-4-core-views)
- [System Architecture (What, How & Why)](#system-architecture-what-how--why)
- [How Exposure & AQI Are Calculated](#how-exposure--aqi-are-calculated)
- [AI Assistant Pipeline (Python Decides, Gemini Explains)](#ai-assistant-pipeline-python-decides-gemini-explains)
- [Data Providers, Fallbacks & Caching](#data-providers-fallbacks--caching)
- [Security, Privacy & Accessibility](#security-privacy--accessibility)
- [Repository Structure](#repository-structure)
- [Run Locally & Quality Gates](#run-locally--quality-gates)
- [Deployment (Vercel + Firestore)](#deployment-vercel--firestore)

---

## The Problem BreatheMap Solves

A single city-wide AQI number does **not** tell you what to do:
- **Timing matters:** Going out at 8 AM vs. 2 PM in winter smog can mean **2x–3x** higher PM2.5 concentration.
- **How you travel matters:** Walking beside a highway vs. taking an enclosed metro changes both **microenvironment filtering** ($F_{\text{mode}}$) and **roadside exhaust proximity** ($F_{\text{road}}$).
- **Exertion matters:** Cycling or jogging increases your **breathing rate** ($V_{\text{mode}}$), multiplying the actual micrograms ($\mu\text{g}$) of PM2.5 you inhale.
- **Local hazards & safety:** Official stations miss hyperlocal garbage burning or construction dust, and a "clean" park path at night is unsafe if it is unlit.

BreatheMap turns raw pollutant forecasts, street geometry, and community reports into **actionable, dose-based decisions**.

---

## What the Website Does (4 Core Views)

```mermaid
flowchart LR
    U["User Opens BreatheMap"] --> LOC["Location & Scale Bar<br/>(GPS / Search / Delhi Demo · NAQI or US AQI)"]
    LOC --> AV["Air View ( / )<br/>Live AQI, 6 Pollutants,<br/>Cleanest & Peak 3h Windows,<br/>24h Chart + Data Table"]
    LOC --> BR["BreatheRoute ( /route )<br/>Walk · Cycle · Car · Auto · Bus · Metro<br/>Ranked by Lowest Inhaled PM2.5 Dose<br/>+ Night Street-Lighting & 200m Reports"]
    LOC --> AI["AI Air Assistant ( /assistant )<br/>Natural-Language Q&A<br/>Deterministic Tools + Grounded Gemini<br/>+ Offline Quick-Answer Fallback"]
    LOC --> BW["BreatheWatch ( /watch )<br/>Anonymous Local Smoke/Dust Reports<br/>300m/2h Deduplication, Confirmations<br/>& 3-Flag Auto-Moderation"]
```

| View | Route | What It Solves | Key Features |
| :--- | :--- | :--- | :--- |
| **Air View** | `/` | *"How bad is the air right now, and when should I go out?"* | Indicative CPCB NAQI & US EPA AQI, 6-pollutant breakdown, cleanest & worst 3-hour windows, 24-hour chart with accessible table toggle. |
| **BreatheRoute** | `/route` | *"Which route and transport mode lets me inhale the least pollution?"* | Compares walk, cycle, car, auto, bus, and metro by **inhaled PM2.5 dose ($\mu\text{g}$)**, shows night OSM street-lighting (`lit=*`), departure-time shift savings, and nearby BreatheWatch reports within 200 m. |
| **AI Assistant** | `/assistant` | *"Can I jog for 30 mins at 5 PM, or how do I protect my family?"* | Rule-based intent/slot parser, deterministic tool execution, single grounded Gemini call (with numeric validation), and instant Quick-answer fallback. |
| **BreatheWatch** | `/watch` | *"There's burning garbage on my street—how do I warn neighbours?"* | Anonymous expiring reports (privacy-filtered against URLs/emails/phones), 300 m / 2 h duplicate detection, *"I see this too"* confirmations, and 3-flag auto-hide. |

---

## System Architecture (What, How & Why)

BreatheMap uses a **strictly layered monolith** deployed as a serverless FastAPI app on Vercel.

```mermaid
flowchart TB
    subgraph Client["Browser (No Build Step)"]
        HTML["Jinja2 Templates<br/>app/templates/"]
        JS["Vanilla ES Modules<br/>public/static/js/"]
        MAP["Leaflet 1.9.4 (Vendored)<br/>public/static/vendor/leaflet/"]
    end

    subgraph Serverless["Vercel Python Function (api/index.py -> app/main.py)"]
        SEC["Security & Middleware<br/>CSP, CORS/Origin, 16KB Limit, Rate Limit"]
        API["API Layer (app/api/)<br/>Thin FastAPI Routers + Pydantic extra='forbid'"]
        SVC["Service Layer (app/services/)<br/>Air · Route · Assistant · Report Orchestration"]
        DOM["Pure Domain Layer (app/domain/)<br/>Zero I/O: AQI, Dose, Windows, Ranking, Advice"]
        AST["Assistant Engine (app/assistant/)<br/>Parser · Safety · Tools · Quota · Gemini · Validator"]
    end

    subgraph Infra["Providers & Storage"]
        PROV["Provider Adapters (app/providers/)<br/>Open-Meteo · ORS · OSRM · Photon · Nominatim · Overpass · Demo"]
        STORE["Storage Protocol (app/storage/)<br/>MemoryStore (dev/test) | FirestoreStore (prod)"]
        LLM["Google Gemini API<br/>(gemini-3.8-flash / 2.5-flash fallback)"]
    end

    Client <-->|HTTPS / JSON| SEC
    SEC --> API --> SVC
    SVC --> DOM
    SVC --> AST
    AST --> DOM
    AST --> LLM
    SVC --> PROV
    SVC --> STORE
```

### Why We Made These Architectural Choices

| Component | What Was Chosen | Why It Was Chosen |
| :--- | :--- | :--- |
| **Backend Framework** | **FastAPI** + **Pydantic v2** | Async-native for concurrent external API calls (`httpx`), automatic strict schema validation (`extra="forbid"`), and clean dependency injection (`app/dependencies.py`). |
| **Frontend Stack** | **Jinja2** + **Vanilla JS** + **Vendored Leaflet** | Zero Node/npm build pipeline, tiny repository footprint (`< 1 MB` tracked), fast cold starts, and strict Content Security Policy (`script-src 'self'`, no inline scripts). |
| **Pure Domain Layer** | **`app/domain/`** (zero network/framework imports) | Isolates all math (NAQI, inhaled dose, windows, ranking) from HTTP and databases. Enforced by `test_domain_purity_no_framework_or_network_imports`, keeping core logic 94–100% test-covered. |
| **Storage Abstraction** | **`StorageBackend` Protocol** (`MemoryStore` / `FirestoreStore`) | Runs completely offline in dev/CI with `MemoryStore` and switches to Google Cloud Firestore in production via `STORE_BACKEND=firestore` with zero service-layer changes. |
| **Serverless Runtime** | **Vercel Python** (`api/index.py` + `vercel.json`) | Zero-ops scaling, bundled templates & knowledge data via `includeFiles`, and 30 s max function duration for multi-provider route requests. |

---

## How Exposure & AQI Are Calculated

Full mathematical details are in [docs/methodology.md](docs/methodology.md).

### 1. Segment-by-Segment Inhaled PM2.5 Dose ($\mu\text{g}$)
For any route split into $n$ segments:

$$\text{Dose } (\mu\text{g}) = \sum_{i=1}^{n} C_i(t_i) \times F_{\text{mode}} \times F_{\text{road},i} \times V_{\text{mode}} \times \Delta t_i$$

- **$C_i(t_i)$**: Ambient PM2.5 ($\mu\text{g/m}^3$) interpolated in space (Inverse Distance Weighting) and time.
- **$F_{\text{mode}}$**: Microenvironment enclosure factor (e.g., `metro`: `0.6`, `car`: `0.9`, `auto`: `1.3`).
- **$F_{\text{road},i}$**: Road-proximity factor from OpenRouteService `waytype` tags (e.g., `state_road`/`road`: `1.25`, `street`: `1.10`, `path`/`cycleway`/`footway`: `0.95`).
- **$V_{\text{mode}}$**: Ventilation / breathing rate in $\text{m}^3/\text{h}$ (e.g., `cycle`: `1.9`, `walk`: `1.3`, `drive`: `0.6`).
- **$\Delta t_i$**: Duration spent on segment $i$ (hours).

### 2. Indicative CPCB NAQI
Sub-indices use piecewise linear interpolation against official Central Pollution Control Board (India) breakpoints in [app/domain/aqi.py](file:///home/saizo/Projects/BreatheMap/app/domain/aqi.py):

$$I = \frac{I_{\text{hi}} - I_{\text{lo}}}{\text{BP}_{\text{hi}} - \text{BP}_{\text{lo}}} \times (C - \text{BP}_{\text{lo}}) + I_{\text{lo}}$$

---

## AI Assistant Pipeline (Python Decides, Gemini Explains)

Instead of letting an LLM invent air quality numbers or routes, BreatheMap uses a **deterministic-first, single-call grounded pipeline**:

```mermaid
flowchart TD
    Q["POST /api/v1/assistant/chat<br/>(Origin + Rate Limit + 1-500 char check)"] --> SAFE["safety.py & parser.py<br/>Classify Intent + Extract Slots<br/>(Time, Duration, Mode, Activity, Place)"]
    SAFE -->|"Static Intent / Missing Slot<br/>(0 Gemini Calls)"| STATIC["Clarification or Quick Card"]
    SAFE -->|"Actionable Intent"| TOOLS["tools.py runs Deterministic Services<br/>(AirService, RouteService, ReportService, Advice)<br/>Builds Cards + Compact FACTS JSON"]
    TOOLS --> QUOTA{"QuotaManager<br/>Daily / RPM / Per-IP<br/>& Cache Hit?"}
    QUOTA -->|"Cache Hit"| RET["Return Cached Grounded Answer"]
    QUOTA -->|"Quota Exhausted / Demo"| FB["fallback.py<br/>Deterministic Quick Answer + Same Cards"]
    QUOTA -->|"Budget OK"| GEM["RealGeminiClient (1 Call Max)<br/>Structured JSON Output (AssistantDraft)<br/>gemini-3.8-flash -> 2.5-flash fallback"]
    GEM --> VAL{"validator.py<br/>All Numbers in FACTS?<br/>Valid Fact IDs? No Banned Words/URLs?"}
    VAL -->|"Valid"| RET2["Return AI Explanation + Same Cards"]
    VAL -->|"Timeout / Error / Hallucinated Number"| FB
```

**Why this matters:**
- **Zero hallucinated numbers:** `validator.py` extracts every number from the LLM's response and rejects the draft if any number is absent from `FACTS` JSON.
- **Cost & quota protection:** Static intents and missing-slot clarifications use **0 Gemini calls**; `QuotaManager` enforces global daily, RPM, and per-IP daily budgets.
- **Graceful degradation:** If Gemini times out (`20 s`), hits `429`, or fails validation, the user still receives the exact same data cards with a deterministic Quick answer.

---

## Data Providers, Fallbacks & Caching

Every external dependency sits behind a typed adapter in `app/providers/` with automatic fallbacks and L1 (in-memory) / L2 (store-backed) caching:

```mermaid
flowchart LR
    GEO["Geocode Request"] --> PH["Photon (Primary)"] -->|Fail / Empty| NOM["Nominatim (1 req/s)"] -->|429 / Error| OM_G["Open-Meteo Geocode"]
    RT["Route Request"] --> ORS["openrouteservice<br/>(Waytypes + 3 Alternatives)"] -->|Quota / Error| OSRM["FOSSGIS OSRM<br/>(Walk / Cycle / Car)"]
    AIR["Air & Weather"] --> OM_A["Open-Meteo Air Quality (CAMS)"] & OM_W["Open-Meteo Forecast"]
    LIT["Night Walk/Cycle"] --> OVP["Overpass API<br/>(Downsampled <= 60 pts, lit=*)"]
    DEMO["DEMO_MODE=true"] --> FIX["data/demo/*.json<br/>(Offline Delhi Fixtures)"]
```

| Capability | Primary Provider | Fallback / Offline | Why & Caching |
| :--- | :--- | :--- | :--- |
| **Air Quality** | Open-Meteo Air (CAMS) | `DemoProvider` (`data/demo/`) | Free, global hourly PM2.5/PM10/NO2/SO2/O3/CO; cached to avoid redundant calls. |
| **Weather & Solar** | Open-Meteo Forecast | `DemoProvider` | Supplies temperature, humidity, wind, precipitation, and sunrise/sunset for night-lighting checks. |
| **Routing** | openrouteservice (ORS) | FOSSGIS OSRM | ORS provides road `waytype` tags for $F_{\text{road}}$ and up to 3 alternatives; OSRM ensures uptime if ORS quota is hit. |
| **Geocoding** | Photon | Nominatim -> Open-Meteo Geocode | Fast autocomplete/search with strict 1 req/s Nominatim rate-limiting and 7-day geocode caching. |
| **Street Lighting** | Overpass API (`lit=*`) | Graceful unknown state | Polylines are downsampled to `<= 60` points before querying OSM so queries stay fast and polite. |
| **Persistence** | Cloud Firestore (prod) | `MemoryStore` (dev/CI) | Geohash5 (`in` up to 9 cells) avoids composite index lock-in; atomic `Increment` for votes & counters. |

---

## Security, Privacy & Accessibility

Full details in [docs/security.md](docs/security.md) and [docs/accessibility.md](docs/accessibility.md).

- **Strict Headers & CSP:** `script-src 'self'`, `style-src 'self'`, `frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `COOP`, and HSTS in production.
- **No Raw IP Storage:** Client IPs are hashed daily using `HMAC-SHA256(APP_SECRET, ip + UTC_date)` for rate limiting and duplicate voting.
- **Input & Privacy Filtering:** All POST endpoints enforce `verify_same_origin`, a `16 KB` body limit, and Pydantic `extra="forbid"`. BreatheWatch rejects URLs, emails, phone numbers, and blocked words.
- **Prompt Injection Defense:** User messages and community reports are isolated in delimited blocks (`USER_MESSAGE`, `USER_REPORTS`) and checked by `validator.py`.
- **Server-Only Firestore:** [firestore.rules](file:///home/saizo/Projects/BreatheMap/firestore.rules) denies all client reads/writes; only the backend service account can access Firestore.
- **Accessibility (WCAG 2.1 AA):** Semantic landmarks, keyboard-navigable chips, and text/table alternatives for charts and maps (verified in `tests/accessibility/test_pages.py`).

---

## Repository Structure

```text
BreatheMap/
├── api/index.py               # Vercel serverless ASGI entrypoint
├── app/
│   ├── main.py                # FastAPI app factory, middleware, exception handlers
│   ├── config.py              # Pydantic Settings (env-driven)
│   ├── constants.py           # Breakpoints, limits, timeouts, factors
│   ├── dependencies.py        # FastAPI dependency wiring (store, providers, services)
│   ├── api/                   # Thin HTTP routers (air, geo, routes, assistant, reports, admin, pages, health)
│   ├── assistant/             # Intent parser, safety, tools, facts, quota, Gemini client, validator, fallback
│   ├── core/                  # L1/L2 cache, HTTP retries, JSON logging, rate limiter, HMAC security
│   ├── domain/                # Pure business logic (AQI, exposure dose, geo, lighting, modes, ranking, windows)
│   ├── providers/             # External API adapters (Open-Meteo, ORS, OSRM, Photon, Nominatim, Overpass, Demo)
│   ├── services/              # Orchestration (AirService, RouteService, AssistantService, ReportService)
│   ├── storage/               # StorageBackend protocol + MemoryStore & FirestoreStore
│   └── templates/             # Jinja2 HTML pages (index, route, assistant, watch, about, 404)
├── public/static/             # Vanilla JS modules, CSS, and vendored Leaflet 1.9.4
├── data/
│   ├── demo/                  # Offline Delhi air, weather, places, routes, lighting, reports fixtures
│   └── knowledge/             # Glossary, home tips, and blocked-words list
├── tests/                     # Unit, API, integration, security, and accessibility tests (138 tests)
├── scripts/
│   ├── check.py               # Master quality gate (ruff format/lint, mypy --strict, pytest >=85% cov, repo size)
│   ├── record_demo_fixtures.py
│   └── repo_size.py           # Enforces < 9.5 MB repository size
├── docs/                      # Architecture, methodology, providers, security, accessibility, testing, assumptions
├── .github/workflows/ci.yml   # GitHub Actions CI (runs scripts/check.py + pip-audit)
├── firestore.rules            # Deny-all client Firestore security rules
├── pyproject.toml             # Ruff, Mypy (strict), Pytest, and Coverage configuration
├── requirements.txt           # Production dependencies
├── requirements-dev.txt       # Development & test dependencies
└── vercel.json                # Vercel function config (maxDuration=30, includeFiles)
```

---

## Run Locally & Quality Gates

### 1. Local Setup
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
uvicorn app.main:app --reload
```
Open `http://127.0.0.1:8000` in your browser. By default, `.env.example` works out of the box with `MemoryStore` (no database setup required).

### 2. Run All Quality Checks
```bash
python scripts/check.py
```
This runs:
1. `ruff format --check .`
2. `ruff check .` (strict lint + Bandit security `S` + McCabe complexity `C90 <= 10`)
3. `mypy app` (`strict = true`)
4. `pytest --cov=app --cov-fail-under=85` (138 tests across unit, API, integration, security, and accessibility)
5. `python scripts/repo_size.py` (verifies repo stays under `9.5 MB`)

---

## Deployment (Vercel + Firestore)

Configured via [vercel.json](file:///home/saizo/Projects/BreatheMap/vercel.json) and [api/index.py](file:///home/saizo/Projects/BreatheMap/api/index.py) with `STORE_BACKEND=firestore`.

Set these environment variables in your Vercel project (never commit `.env`):
- **Core:** `APP_ENV`, `APP_SECRET`, `STORE_BACKEND`, `DEMO_MODE`, `ADMIN_TOKEN`
- **Providers:** `NOMINATIM_CONTACT_EMAIL`, `ORS_API_KEY`
- **Gemini AI:** `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_ENABLED`, `GEMINI_DAILY_LIMIT`, `GEMINI_RPM_LIMIT`, `ASSISTANT_AI_PER_IP_PER_DAY`
- **Firestore:** `FIREBASE_PROJECT_ID`, `FIRESTORE_CREDENTIALS_B64`

---

## Data Sources & Attribution
- **Air quality & weather:** *Open-Meteo / CAMS (CC BY 4.0)*
- **Routing:** *© openrouteservice.org / OpenStreetMap contributors* and *FOSSGIS OSRM / OpenStreetMap contributors*
- **Geocoding & street lighting:** *Photon, Nominatim & Overpass API / OpenStreetMap contributors*
- **Map tiles:** *© OpenStreetMap contributors*
- **AI explanations:** *Google Gemini*
