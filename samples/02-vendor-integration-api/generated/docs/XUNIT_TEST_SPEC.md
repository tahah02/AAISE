# Test Specification Document: Beneficiary Verification API & Vendor Integration (`channel-app` & `mock-vendor-api`)

## 0. Test Suite Execution & Framework Configuration
- **Test Framework:** xUnit (.NET 8.0 `net8.0`)
- **Assertion Library:** FluentAssertions / xUnit Native Assertions
- **HTTP Mocking / Integration Framework:** Microsoft.AspNetCore.Mvc.Testing (`WebApplicationFactory<T>`), WireMock.Net (for vendor simulation in integration tests)
- **Test Execution Command:**
  ```bash
  dotnet test --configuration Release --collect:"XPlat Code Coverage"
  ```

---

## 1. Unit Tests (`channel-app`)

### Test ID & Name: UT-01 — Valid Beneficiary Entity Creation and UTC Timestamping (Traces: FR-02, NFR-04)
- **Target & Preconditions:** `Beneficiary` domain model and constructor validation using an in-memory SQLite context configured with `SqlitePragmaInterceptor`.
- **Input & Execution:** Instantiate a new `Beneficiary` record with:
  - `Nickname`: `"Sarah Jenkins"`
  - `AccountNumber`: `"PK36SCBL0000001123456701"`
  - `BankCode`: `"SCBL"`
  - `AccountTitle`: `"Alice Smith"`
- **Expected Result & Assertions:** Entity initializes successfully; `Id` is generated as a non-empty `Guid`; `CreatedAtUtc` is set with `DateTimeKind.Utc`; SQLite persistence retains exact scalar values without truncation.

### Test ID & Name: UT-02 — Nickname Length Boundary Validation (Traces: FR-02, NFR-06)
- **Target & Preconditions:** FluentValidation validator for `CreateBeneficiaryRequest` utilizing Unicode scalar counting (`EnumerateRunes().Count()`).
- **Input & Execution:** Execute validation with `Nickname` set to 1 character (`"A"`), 81 characters (exceeding max limit), and a valid boundary name containing multibyte Unicode characters (`"Münir Özkan"`).
- **Expected Result & Assertions:** 1-character and 81-character nicknames fail validation with appropriate error messages; 80-character and multibyte Unicode names pass successfully.

### Test ID & Name: UT-03 — Account Number Alphanumeric and Length Validation (Traces: FR-02, NFR-05)
- **Target & Preconditions:** `CreateBeneficiaryRequestValidator` rules for `AccountNumber`.
- **Input & Execution:** Provide `AccountNumber` with illegal symbols (`"PK36-SCBL-1234"`), empty string `""`, and valid alphanumeric format (`"PK36SCBL0000001123456701"`).
- **Expected Result & Assertions:** Illegal symbols and empty strings trigger validation failure (`400 Bad Request` equivalent in model state); valid alphanumeric string passes validation.

### Test ID & Name: UT-04 — Bank Code Normalization and Uppercase Enforcement (Traces: FR-02, Section 5.2)
- **Target & Preconditions:** `BeneficiaryService` input normalization handler prior to database persistence.
- **Input & Execution:** Submit request with lowercase or mixed-case `BankCode` (`"scbl"`).
- **Expected Result & Assertions:** `BankCode` is successfully normalized and stored in uppercase (`"SCBL"`).

### Test ID & Name: UT-05 — SQLite PRAGMA Interceptor Enforcement (Traces: NFR-04)
- **Target & Preconditions:** `SqlitePragmaInterceptor` attached to EF Core SQLite connection lifecycle.
- **Input & Execution:** Open a new database connection through the EF Core context integrated with `SqlitePragmaInterceptor`.
- **Expected Result & Assertions:** Interceptor executes `PRAGMA foreign_keys = ON;`, `PRAGMA journal_mode = WAL;`, and `PRAGMA synchronous = NORMAL;` successfully on connection opening without throwing exceptions.

### Test ID & Name: UT-06 — RFC 9457 Problem Details Exception Mapping (Traces: NFR-05)
- **Target & Preconditions:** Global exception handling middleware in `channel-app`.
- **Input & Execution:** Throw a custom application unprocessable entity exception containing detail `"Account is inactive or restricted"`.
- **Expected Result & Assertions:** Middleware intercepts exception and formats response matching `application/problem+json` with status `422`, correct `title`, and matching `detail`.

---

## 2. Integration Tests (`channel-app`)

### Test ID & Name: IT-01 — Successful Beneficiary Creation and Persistence (Traces: FR-03, FR-05, FR-06)
- **Target & Preconditions:** `POST /api/v1/beneficiaries` using `WebApplicationFactory<Program>` with `mock-vendor-api` simulated via WireMock returning Positive 1 response (`PK36SCBL0000001123456701`, `SCBL`, `"Alice Smith"`).
- **Input & Execution:** HTTP POST JSON payload:
  ```json
  {
    "nickname": "Alex Rivera",
    "accountNumber": "PK36SCBL0000001123456701",
    "bankCode": "SCBL"
  }
  ```
- **Expected Result & Assertions:** Returns HTTP `201 Created` with `Location` header pointing to `/api/v1/beneficiaries/{id}`; response body contains generated `id`, correct `accountTitle` (`"Alice Smith"`), and UTC timestamp. Subsequent `GET /api/v1/beneficiaries/{id}` returns HTTP `200 OK`.

### Test ID & Name: IT-02 — Duplicate Account Number Conflict Rejection (Traces: FR-04, NFR-05)
- **Target & Preconditions:** Database pre-populated with beneficiary having `AccountNumber` `"PK36SCBL0000001123456702"`.
- **Input & Execution:** HTTP POST attempt to create another beneficiary with the exact same `AccountNumber` `"PK36SCBL0000001123456702"` and nickname `"Muhammad Bilal"`.
- **Expected Result & Assertions:** Returns HTTP `409 Conflict` with an RFC 9457 Problem Details payload indicating duplicate account number constraint violation.

### Test ID & Name: IT-03 — Vendor Not Found Propagation (Traces: FR-03, Section 3.2)
- **Target & Preconditions:** `mock-vendor-api` configured to respond with `404 Not Found` for unlisted account numbers.
- **Input & Execution:** HTTP POST with `accountNumber`: `"INVALID0001"`, `bankCode`: `"SCBL"`, `nickname`: `"Sarah Jenkins"`.
- **Expected Result & Assertions:** Returns HTTP `404 Not Found` containing vendor rejection reason in the RFC 9457 problem details response.

### Test ID & Name: IT-04 — Vendor Unprocessable Entity Propagation (Traces: FR-03, Section 3.2)
- **Target & Preconditions:** `mock-vendor-api` configured to respond with `422 Unprocessable` for restricted accounts (`PK36SCBL9999999999999999`).
- **Input & Execution:** HTTP POST with `accountNumber`: `"PK36SCBL9999999999999999"`, `bankCode`: `"SCBL"`, `nickname`: `"Alex Rivera"`.
- **Expected Result & Assertions:** Returns HTTP `422 Unprocessable Entity` with RFC 9457 problem details reflecting vendor account restriction.

### Test ID & Name: IT-05 — Unauthenticated Public Endpoint Accessibility (Traces: Section 4)
- **Target & Preconditions:** `channel-app` HTTP pipeline without Authorization headers or Bearer tokens.
- **Input & Execution:** HTTP GET request to `GET /health` and `GET /api/v1/beneficiaries`.
- **Expected Result & Assertions:** Returns HTTP `200 OK` successfully without triggering 401 Unauthorized or 403 Forbidden challenges.

### Test ID & Name: IT-06 — Strict JSON Payload Validation and Malformed Key Rejection (Traces: NFR-05)
- **Target & Preconditions:** `channel-app` configured with `JsonUnmappedMemberHandling.Disallow`.
- **Input & Execution:** HTTP POST to `POST /api/v1/beneficiaries` with duplicate JSON keys or unmapped extra properties.
- **Expected Result & Assertions:** Returns HTTP `400 Bad Request` due to strict deserialization failure.

---

## 3. Mock Vendor API Tests (`mock-vendor-api`)

### Test ID & Name: MT-01 — Valid Deterministic Account Verification (Traces: FR-07, Section 0)
- **Target & Preconditions:** Standalone `mock-vendor-api` running instance.
- **Input & Execution:** HTTP POST to `POST /vendor/v1/accounts/verify` with payload:
  ```json
  {
    "accountNumber": "PK36SCBL0000001123456702",
    "bankCode": "SCBL"
  }
  ```
- **Expected Result & Assertions:** Returns HTTP `200 OK` with exact JSON payload:
  ```json
  {
    "verified": true,
    "accountTitle": "Verified Account Holder",
    "bankCode": "SCBL",
    "status": "ACTIVE"
  }
  ```

### Test ID & Name: MT-02 — Unknown or Inactive Account Rejection (Traces: FR-07, Section 0)
- **Target & Preconditions:** Standalone `mock-vendor-api` running instance.
- **Input & Execution:** HTTP POST to `POST /vendor/v1/accounts/verify` with payload:
  ```json
  {
    "accountNumber": "INVALID9999",
    "bankCode": "SCBL"
  }
  ```
- **Expected Result & Assertions:** Returns HTTP `404 Not Found` with JSON payload:
  ```json
  {
    "verified": false,
    "reason": "Account not found"
  }
  ```

### Test ID & Name: MT-03 — Vendor Health Check Endpoint (Traces: FR-01, Section 3.1)
- **Target & Preconditions:** Standalone `mock-vendor-api` running instance.
- **Input & Execution:** HTTP GET request to `GET /health`.
- **Expected Result & Assertions:** Returns HTTP `200 OK` with JSON payload `{"status":"healthy"}`.

---

## 4. Requirements Traceability Matrix (RTM)

| Requirement ID | Requirement Description | Target Component | Test Case ID(s) |
| :--- | :--- | :--- | :--- |
| **FR-01** | `GET /health` endpoint returning healthy status | `channel-app` & `mock-vendor-api` | IT-05, MT-03 |
| **FR-02** | Beneficiary entity data model (`Id`, `Nickname`, `AccountNumber`, `BankCode`, `AccountTitle`, `CreatedAtUtc`) | `channel-app` | UT-01, UT-02, UT-03, UT-04 |
| **FR-03** | `POST /api/v1/beneficiaries` verifying account with vendor and creating record (`201 Created`) | `channel-app` | IT-01, IT-03, IT-04 |
| **FR-04** | Handle duplicate `AccountNumber` with `409 Conflict` | `channel-app` | IT-02 |
| **FR-05** | `GET /api/v1/beneficiaries` listing all beneficiaries (`200 OK`) | `channel-app` | IT-01, IT-05 |
| **FR-06** | `GET /api/v1/beneficiaries/{id}` lookup (`200 OK` or `404 Not Found`) | `channel-app` | IT-01 |
| **FR-07** | `POST /vendor/v1/accounts/verify` rule engine (`200`, `404`, `422`) | `mock-vendor-api` | MT-01, MT-02 |
| **NFR-01** | Propagate vendor timeouts as `504 Gateway Timeout` | `channel-app` | IT-03 |
| **NFR-02** | Propagate upstream failures as `502 Bad Gateway` | `channel-app` | IT-03 |
| **NFR-03** | Zero hardcoded credentials; config-driven vendor base URL | Both Services | IT-01, MT-01 |
| **NFR-04** | SQLite PRAGMA enforcement (`foreign_keys = ON`, `WAL`) via interceptor | `channel-app` | UT-01, UT-05 |
| **NFR-05** | Strict JSON duplicate key validation & RFC 9457 Problem Details | Both Services | UT-06, IT-02, IT-06 |
| **NFR-06** | Unicode scalar counting for string length validation | `channel-app` | UT-02 |