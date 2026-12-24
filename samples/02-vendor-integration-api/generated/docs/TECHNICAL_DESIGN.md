# Technical Design Document: Beneficiary Verification API & Vendor Integration (`channel-app` & `mock-vendor-api`)

---

## 0. Topology & Mock Vendor Scope
- **Mock Vendor API Required:** YES (Separate Repository: `mock-vendor-api` on dynamically assigned port)
- **Mock Vendor Framework:** DOTNET_CSHARP
- **STRICT DUAL-REPO ISOLATION:** The Channel App (`channel-app/`) and Mock Vendor API (`mock-vendor-api/`) are designed as two completely independent, runnable services communicating strictly over HTTP using a configurable base URL (`VendorApi:BaseUrl` / `VENDOR_API_BASE_URL`). Under no circumstances is the Mock Vendor API controller permitted to reside inside the Channel Application codebase.

### Deterministic Synthetic Test Records Specification
To ensure robust integration testing, data isolation, and zero collision across unit, integration, and contract test suites, the `mock-vendor-api` and associated test fixture generators must natively support the following distinct synthetic records:

| Record Type | Account Number | Bank Code | Expected HTTP Status | Expected Response Payload / Reason |
| :--- | :--- | :--- | :--- | :--- |
| **Positive 1** | `PK36SCBL0000001123456701` | `SCBL` | `200 OK` | `{"verified":true,"accountTitle":"Alice Smith","bankCode":"SCBL","status":"ACTIVE"}` |
| **Positive 2** | `PK36SCBL0000001123456702` | `SCBL` | `200 OK` | `{"verified":true,"accountTitle":"Bob Jones","bankCode":"SCBL","status":"ACTIVE"}` |
| **Positive 3** | `PK12HBL0000002234567801` | `HBL` | `200 OK` | `{"verified":true,"accountTitle":"Acme Corp Ltd","bankCode":"HBL","status":"ACTIVE"}` |
| **Positive 4** | `PK99MEZN0000003345679001` | `MEZN` | `200 OK` | `{"verified":true,"accountTitle":"Global Logistics Inc","bankCode":"MEZN","status":"ACTIVE"}` |
| **Negative (Not Found)** | `INVALID0001` | `SCBL` | `404 Not Found` | `{"verified":false,"reason":"Account not found"}` |
| **Negative (Short / Malformed)** | `12345` | `SCBL` | `404 Not Found` | `{"verified":false,"reason":"Account not found"}` |
| **Negative (Inactive / Suspended)** | `PK36SCBL9999999999999999` | `SCBL` | `422 Unprocessable` | `{"verified":false,"reason":"Account is inactive or restricted"}` |

---

## 0.1 Requirements Gaps, Loopholes & Assumptions

1. **Authentication Scope & Sandbox Security:**
   - *Gap:* The requirements specify an internal service-to-service sandbox with strict input validation and no external Identity Provider (IdP).
   - *Assumption:* The endpoints for both `channel-app` and `mock-vendor-api` are public/unauthenticated within the container network boundary. Security enforcement relies strictly on request payload validation, HTTP strict transport policies, and forwarded header filtering.
2. **Beneficiary Deletion / Update Lifecycle:**
   - *Gap:* The SRS specifies creation (`POST`), listing (`GET`), and lookup by ID (`GET /api/v1/beneficiaries/{id}`), but omits update (`PUT`/`PATCH`) and deletion (`DELETE`) endpoints.
   - *Assumption:* The resource lifecycle is strictly append-only post-verification. Updates or deletions are out of scope for this release. Any future modification requirements will require an explicit specification update.
3. **Vendor Timeout and Circuit Breaker Thresholds:**
   - *Gap:* The SRS mandates propagating HTTP timeouts as `504 Gateway Timeout` and upstream failures as `502 Bad Gateway`, but does not define explicit timeout window thresholds.
   - *Assumption:* A default HTTP client timeout of 5,000 milliseconds (5 seconds) will be enforced on the typed `HttpClient` calling `mock-vendor-api`.
4. **Duplicate Account Number Constraint Across Banks:**
   - *Gap:* The SRS notes unique constraints on `AccountNumber`.
   - *Assumption:* The `AccountNumber` uniquely identifies a beneficiary record globally across the database. Attempting to add an existing `AccountNumber` regardless of `BankCode` triggers a `409 Conflict`.

---

## 1. System Architecture & Component Design

### 1.1 Architectural Pattern & Layering
Both `channel-app` and `mock-vendor-api` adhere to a clean Layered Architecture pattern in C# ASP.NET Core 8.0 (`net8.0`):
- **Presentation Layer (Controllers):** Handle HTTP routing, request binding, input validation (via DataAnnotations / FluentValidation), and action execution. All responses adhere to RFC 9457 Problem Details for errors.
- **Application / Service Layer:** Contains business logic orchestration, vendor client integration, mapping logic, and transaction boundary management.
- **Infrastructure Layer:** Implements Entity Framework Core contexts, SQLite persistence adapters, database interceptors, and typed `HttpClient` wrappers for external vendor communication.

### 1.2 Dependency Injection & Service Lifetimes
- **DbContext & Interceptors:** Registered as `Scoped` (`AddDbContext<T>`). The `SqlitePragmaInterceptor` is registered as a singleton or scoped database connection interceptor.
- **Typed HttpClient:** Registered via `services.AddHttpClient<IVendorApiClient, VendorApiClient>()` with transient fault handling policies (retry / timeout).
- **Domain Services:** Registered as `Scoped`.

### 1.3 Asynchronous Execution Flow
1. Client submits `POST /api/v1/beneficiaries` with beneficiary payload.
2. `ChannelApp` validates payload syntax and length boundaries.
3. Controller delegates to `BeneficiaryService`.
4. `BeneficiaryService` invokes `IVendorApiClient.VerifyAccountAsync(accountNumber, bankCode)`.
5. `VendorApiClient` makes HTTP POST to `mock-vendor-api`.
6. `mock-vendor-api` evaluates account rules and returns verification result (`200 OK`, `404 Not Found`, or `422 Unprocessable Entity`).
7. `ChannelApp` catches upstream response:
   - If vendor returns `200 OK` with `verified: true`, `ChannelApp` extracts `accountTitle`, saves the beneficiary entity to SQLite, and returns `201 Created`.
   - If vendor returns `404 Not Found`, `ChannelApp` returns `404 Not Found`.
   - If vendor returns `422 Unprocessable` or rejects verification, `ChannelApp` returns `422 Unprocessable Entity`.
   - If vendor times out, `ChannelApp` maps to `504 Gateway Timeout`.
   - If vendor returns network/transport errors, `ChannelApp` maps to `502 Bad Gateway`.

---

## 2. Database Design & Domain Model (`channel-app`)

### 2.1 Entity: `Beneficiary`
- **Table Name:** `Beneficiaries`
- **Fields:**
  - `Id`: `Guid` (Primary Key, generated via sequential GUID / UUIDv7 equivalent)
  - `Nickname`: `string` (Required, length: 2–80 characters, Unicode-safe scalar count)
  - `AccountNumber`: `string` (Required, unique index, max length 50 characters)
  - `BankCode`: `string` (Required, length: 2–20 characters)
  - `AccountTitle`: `string` (Required, populated from vendor verification response, max length 150 characters)
  - `CreatedAtUtc`: `DateTime` (Required, UTC normalized via EF Core value converter)

### 2.2 Database Constraints & Indexes
- Primary Key on `Id`.
- Unique Index (`IX_Beneficiaries_AccountNumber`) on `AccountNumber`.
- Non-clustered index on `BankCode` for analytical query optimization.

### 2.3 EF Core Configuration & SQLite Pragmas
- **SQLite PRAGMA Interceptor (`SqlitePragmaInterceptor`):**
  - Implements `DbConnectionInterceptor`.
  - Intercepts `ConnectionOpened` / `ConnectionOpening` events.
  - Executes raw SQLite PRAGMA commands:
    ```sql
    PRAGMA foreign_keys = ON;
    PRAGMA journal_mode = WAL;
    PRAGMA synchronous = NORMAL;
    ```
- **DateTime Value Converter:**
  - Enforces explicit UTC roundtrip conversion (`ValueConverter<DateTime, DateTime>`) ensuring all `DateTime` instances are stored as UTC strings/integers and retrieved with `DateTimeKind.Utc`.

---

## 3. API Specifications

### 3.1 External Core Banking Vendor API (`mock-vendor-api`)

#### Base URL: `Configurable via VendorApi:BaseUrl`

#### 1. Health Check
- **Endpoint:** `GET /health`
- **Response Status:** `200 OK`
- **Response Body:**
  ```json
  {
    "status": "healthy"
  }
  ```

#### 2. Account Verification
- **Endpoint:** `POST /vendor/v1/accounts/verify`
- **Request Body:**
  ```json
  {
    "accountNumber": "PK36SCBL0000001123456702",
    "bankCode": "SCBL"
  }
  ```
- **Validation Rules:**
  - `accountNumber`: Required, string, min length 1.
  - `bankCode`: Required, string, min length 2.
- **Responses:**
  - `200 OK`:
    ```json
    {
      "verified": true,
      "accountTitle": "Verified Account Holder",
      "bankCode": "SCBL",
      "status": "ACTIVE"
    }
    ```
  - `404 Not Found` (Accounts starting with `INVALID` or shorter than 8 chars, or unknown records):
    ```json
    {
      "verified": false,
      "reason": "Account not found"
    }
    ```
  - `422 Unprocessable Entity` (Inactive or restricted accounts):
    ```json
    {
      "verified": false,
      "reason": "Account is inactive or restricted"
    }
    ```

---

### 3.2 Channel Application API (`channel-app`)

#### Base URL: `/api/v1`

#### 1. Health Check
- **Endpoint:** `GET /health`
- **Response Status:** `200 OK`
- **Response Body:**
  ```json
  {
    "status": "healthy"
  }
  ```

#### 2. Create Beneficiary
- **Endpoint:** `POST /api/v1/beneficiaries`
- **Request Body:**
  ```json
  {
    "nickname": "Primary Savings",
    "accountNumber": "PK36SCBL0000001123456702",
    "bankCode": "SCBL"
  }
  ```
- **Responses:**
  - `201 Created`: Returns created beneficiary DTO with `Location` header pointing to `/api/v1/beneficiaries/{id}`.
    ```json
    {
      "id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
      "nickname": "Primary Savings",
      "accountNumber": "PK36SCBL0000001123456702",
      "bankCode": "SCBL",
      "accountTitle": "Verified Account Holder",
      "createdAtUtc": "2025-02-26T12:00:00Z"
    }
    ```
  - `400 Bad Request`: Validation failure (nickname length out of bounds, missing fields, or duplicate JSON keys).
  - `404 Not Found`: Vendor returned account not found.
  - `409 Conflict`: `AccountNumber` already exists in database.
  - `422 Unprocessable Entity`: Vendor rejected account verification.
  - `502 Bad Gateway`: Upstream network failure communicating with vendor.
  - `504 Gateway Timeout`: Upstream vendor request timed out.

#### 3. List Beneficiaries
- **Endpoint:** `GET /api/v1/beneficiaries`
- **Response Status:** `200 OK`
- **Response Body:** Array of Beneficiary DTOs.
  ```json
  [
    {
      "id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
      "nickname": "Primary Savings",
      "accountNumber": "PK36SCBL0000001123456702",
      "bankCode": "SCBL",
      "accountTitle": "Verified Account Holder",
      "createdAtUtc": "2025-02-26T12:00:00Z"
    }
  ]
  ```

#### 4. Get Beneficiary By ID
- **Endpoint:** `GET /api/v1/beneficiaries/{id}`
- **Responses:**
  - `200 OK`: Returns single Beneficiary DTO.
  - `404 Not Found`: Beneficiary with specified GUID does not exist.

---

### 3.3 RFC 9457 Problem Details Standard
All error responses across both services (`400`, `401`, `403`, `404`, `409`, `422`, `500`, `502`, `503`, `504`) must return `application/problem+json` formatted payloads:
```json
{
  "type": "https://datatracker.ietf.org/doc/html/rfc9457#section-3.1",
  "title": "Unprocessable Entity",
  "status": 422,
  "detail": "Vendor verification failed: Account is inactive or restricted",
  "instance": "/api/v1/beneficiaries"
}
```

---

## 4. Security, Authentication & Authorization

- **Authentication:** Public / Unauthenticated API (Bypassed per specification; no JWT or external IdP required).
- **Forwarded Headers Middleware:** `app.UseForwardedHeaders()` is mandated at the very top of `Program.cs` middleware pipeline to correctly process reverse proxy headers (`X-Forwarded-For`, `X-Forwarded-Proto`).
- **Strict JSON Parsing:** `System.Text.Json` configured with `JsonUnmappedMemberHandling.Disallow` and `JsonNumberHandling.Strict` to reject duplicate JSON keys and malformed numeric formats with HTTP `400 Bad Request`.
- **Secret Management:** Zero hardcoded credentials or secrets. Vendor base URLs and connection strings are injected entirely via environment variables (`VENDOR_API_BASE_URL`, `ConnectionStrings__DefaultConnection`).

---

## 5. Audit & Validation Rules

### 5.1 Field Lifecycle & Validation
- **Nickname:**
  - Required string.
  - Length validated using Unicode scalar counting (`EnumerateRunes().Count()`).
  - Min length: 2 characters; Max length: 80 characters.
- **AccountNumber:**
  - Required string.
  - Min length: 1 character; Max length: 50 characters.
  - Alphanumeric validation regex pattern to prevent injection attacks.
- **BankCode:**
  - Required string.
  - Min length: 2 characters; Max length: 20 characters.

### 5.2 Normalization
- All incoming string inputs are trimmed of leading and trailing whitespace prior to validation and persistence.
- Bank codes are normalized to uppercase upon ingestion.

---

## 6. Production Readiness

- **Rate Limiting:** ASP.NET Core built-in rate limiting (`FixedWindow` policy) applied to public mutation endpoints to prevent denial of service.
- **Structured Logging:** Serilog structured JSON logging configured with correlation IDs injected via middleware.
- **Correlation IDs:** Every inbound HTTP request is assigned a unique `X-Correlation-ID` header (generated or propagated) flowing through all downstream logs and vendor HTTP requests.
- **Health Checks:** ASP.NET Core Health Checks (`/health`) verifying database connectivity (SQLite file accessibility) and upstream vendor reachability.

---

## 7. Git Workflow & Branching Strategy

- **Branching Model:** Trunk-Based Development with short-lived feature branches (`feature/`, `bugfix/`).
- **Commit Conventions:** Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`).
- **CI/CD Quality Gates:** Automated build, xUnit test execution, and deterministic SAST scanning required on every Pull Request before merge.

---

## 8. Requirement Traceability Matrix (RTM)

| Requirement ID | Requirement Description | Target Component | Design / Specification Section |
| :--- | :--- | :--- | :--- |
| **FR-01** | `GET /health` endpoint returning healthy status | `channel-app` & `mock-vendor-api` | Section 3.1 & 3.2 |
| **FR-02** | Beneficiary entity data model (`Id`, `Nickname`, `AccountNumber`, `BankCode`, `AccountTitle`, `CreatedAtUtc`) | `channel-app` | Section 2.1 |
| **FR-03** | `POST /api/v1/beneficiaries` verifying account with vendor and creating record (`201 Created`) | `channel-app` | Section 1.3 & 3.2 |
| **FR-04** | Handle duplicate `AccountNumber` with `409 Conflict` | `channel-app` | Section 2.2 & 3.2 |
| **FR-05** | `GET /api/v1/beneficiaries` listing all beneficiaries (`200 OK`) | `channel-app` | Section 3.2 |
| **FR-06** | `GET /api/v1/beneficiaries/{id}` lookup (`200 OK` or `404 Not Found`) | `channel-app` | Section 3.2 |
| **FR-07** | `POST /vendor/v1/accounts/verify` rule engine (`200`, `404`, `422`) | `mock-vendor-api` | Section 0 & 3.1 |
| **NFR-01** | Propagate vendor timeouts as `504 Gateway Timeout` | `channel-app` | Section 1.3 & 3.2 |
| **NFR-02** | Propagate upstream failures as `502 Bad Gateway` | `channel-app` | Section 1.3 & 3.2 |
| **NFR-03** | Zero hardcoded credentials; config-driven vendor base URL | Both Services | Section 4 |
| **NFR-04** | SQLite PRAGMA enforcement (`foreign_keys = ON`, `WAL`) via interceptor | `channel-app` | Section 2.3 |
| **NFR-05** | Strict JSON duplicate key validation & RFC 9457 Problem Details | Both Services | Section 3.3 & 4 |
| **NFR-06** | Unicode scalar counting for string length validation | `channel-app` | Section 5.1 |