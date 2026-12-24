# Test Specification: Brownfield Surgical Patch (Sample 03) — xUnit Test Suite

## Test Execution Command
```bash
dotnet test --configuration Release --logger "console;verbosity=normal"
```

---

## 1. Unit Tests (Domain, Validation, & Interceptors)

### UT-01 — Valid Student Entity Creation & UTC Timestamp
- **Test ID & Name:** UT-01 — Valid Student Entity Creation & UTC Timestamp (Traces: FR-03 / AC-01)
- **Target & Preconditions:** Target component `Student` domain model and initialization rules. Precondition: No prior entities required.
- **Input & Execution:** Instantiate `Student` with valid parameters (`FullName` = "Sarah Jenkins", `Email` = "[REDACTED_EMAIL]", `EnrollmentNumber` = "ENR-2023-001").
- **Expected Result & Assertions:** Verify `Id` is a valid non-empty `Guid`, properties are mapped correctly, and `CreatedAt` is populated in UTC with zero offset.

### UT-02 — Unicode Scalar Length Validation
- **Test ID & Name:** UT-02 — Unicode Scalar Length Validation (Traces: NFR-03 / AC-02)
- **Target & Preconditions:** Target validator rules for `StudentCreateDto` using `EnumerateRunes().Count()`. Precondition: Validator middleware active.
- **Input & Execution:** Provide a `StudentCreateDto` where `FullName` exceeds the 150-character boundary using multi-byte Unicode characters (e.g., repeating accented characters).
- **Expected Result & Assertions:** Validator rejects the input, returning a validation failure targeting the `FullName` property with a descriptive boundary error.

### UT-03 — Strict JSON Unmapped Member Rejection
- **Test ID & Name:** UT-03 — Strict JSON Unmapped Member Rejection (Traces: NFR-03 / AC-03)
- **Target & Preconditions:** Target `System.Text.Json` global configuration options (`JsonUnmappedMemberHandling.Disallow`). Precondition: Web API application builder configured.
- **Input & Execution:** Submit a payload containing an unexpected extra field (e.g., `{"fullName": "Alex Rivera", "email": "[REDACTED_EMAIL]", "enrollmentNumber": "ENR-02", "unexpectedField": "malicious"}`).
- **Expected Result & Assertions:** System rejects the payload with an HTTP 400 Bad Request conforming to RFC 9457 Problem Details due to unmapped member deserialization failure.

### UT-04 — SQLite PRAGMA Interceptor Enforcement
- **Test ID & Name:** UT-04 — SQLite PRAGMA Interceptor Enforcement (Traces: NFR-01 / AC-04)
- **Target & Preconditions:** Target `SqlitePragmaInterceptor` and EF Core database connection opening. Precondition: In-memory or file-based SQLite test connection.
- **Input & Execution:** Open a connection through the EF Core DbContext utilizing the registered `SqlitePragmaInterceptor`.
- **Expected Result & Assertions:** Execute PRAGMA verification commands confirming `PRAGMA foreign_keys = ON;` and `PRAGMA journal_mode = WAL;` are successfully invoked upon connection open.

### UT-05 — Case-Insensitive Substring Match LINQ Translation
- **Test ID & Name:** UT-05 — Case-Insensitive Substring Match LINQ Translation (Traces: FR-01 / AC-05)
- **Target & Preconditions:** Target service-layer search filtering query logic. Precondition: SQLite database seeded with a test student named "Muhammad Bilal".
- **Input & Execution:** Invoke the search filter query with a mixed-case substring query parameter (`search` = "MUHAMMAD").
- **Expected Result & Assertions:** EF Core correctly translates the query using case-insensitive comparison, returning the student record matching "Muhammad Bilal".

### UT-06 — Immutable CreatedAt Persistence Check
- **Test ID & Name:** UT-06 — Immutable CreatedAt Persistence Check (Traces: FR-03 / AC-06)
- **Target & Preconditions:** Target `Student` entity mapping and database roundtrip. Precondition: Student record persisted in SQLite database.
- **Input & Execution:** Retrieve an existing student record from the database, update mutable presentation properties, and save changes.
- **Expected Result & Assertions:** Verify that the `CreatedAt` timestamp remains strictly unchanged from its original insertion value.

---

## 2. Integration Tests (Endpoints & Contracts)

### IT-01 — Successful Student Creation (HTTP 201 Created)
- **Test ID & Name:** IT-01 — Successful Student Creation (HTTP 201 Created) (Traces: FR-03 / AC-07)
- **Target & Preconditions:** Target `POST /api/v1/students` endpoint with real SQLite database persistence. Precondition: Clean test database state.
- **Input & Execution:** Send HTTP POST request with valid body (`FullName` = "Alex Rivera", `Email` = "[REDACTED_EMAIL]", `EnrollmentNumber` = "ENR-2023-002").
- **Expected Result & Assertions:** Returns HTTP 201 Created, includes a valid `Location` header pointing to `/api/v1/students/{id}`, and response body matches the created `StudentResponseDto`.

### IT-02 — Enhanced Search Filter with Substring Matching
- **Test ID & Name:** IT-02 — Enhanced Search Filter with Substring Matching (Traces: FR-01 / AC-08)
- **Target & Preconditions:** Target `GET /api/v1/students?search={term}` endpoint. Precondition: Database seeded with students "Sarah Jenkins", "Alex Rivera", and "Muhammad Bilal".
- **Input & Execution:** Send HTTP GET request to `/api/v1/students?search=jenkins`.
- **Expected Result & Assertions:** Returns HTTP 200 OK with a JSON array containing exactly one record matching "Sarah Jenkins". Testing with empty or omitted `search` returns all seeded students.

### IT-03 — Student Count Summary Endpoint
- **Test ID & Name:** IT-03 — Student Count Summary Endpoint (Traces: FR-02 / AC-09)
- **Target & Preconditions:** Target `GET /api/v1/students/count` endpoint. Precondition: Database seeded with exactly 3 student records.
- **Input & Execution:** Send HTTP GET request to `/api/v1/students/count`.
- **Expected Result & Assertions:** Returns HTTP 200 OK with exact JSON payload `{"totalStudents": 3}`.

### IT-04 — Public Unauthenticated Access Verification
- **Test ID & Name:** IT-04 — Public Unauthenticated Access Verification (Traces: FR-03 / AC-10)
- **Target & Preconditions:** Target `GET /api/v1/students` and `GET /health` endpoints. Precondition: Running Web API test host without authorization headers.
- **Input & Execution:** Send HTTP GET requests to `/health` and `/api/v1/students` without supplying any Authorization headers or bearer tokens.
- **Expected Result & Assertions:** Returns HTTP 200 OK for both endpoints without triggering any 401 Unauthorized or 403 Forbidden challenges, verifying public backward compatibility.

### IT-05 — RFC 9457 Problem Details Error Contract
- **Test ID & Name:** IT-05 — RFC 9457 Problem Details Error Contract (Traces: NFR-02 / AC-11)
- **Target & Preconditions:** Target Global Exception / Error Handling Middleware. Precondition: Requesting a non-existent student ID (`GET /api/v1/students/00000000-0000-0000-0000-000000000000`).
- **Input & Execution:** Send HTTP GET request for a missing resource ID.
- **Expected Result & Assertions:** Returns HTTP 404 Not Found with `Content-Type: application/problem+json` containing standard RFC 9457 error fields (`type`, `title`, `status`, `detail`).

### IT-06 — Health Check Endpoint Verification
- **Test ID & Name:** IT-06 — Health Check Endpoint Verification (Traces: FR-03 / AC-12)
- **Target & Preconditions:** Target `GET /health` endpoint and SQLite connectivity monitor. Precondition: Database file initialized.
- **Input & Execution:** Send HTTP GET request to `/health`.
- **Expected Result & Assertions:** Returns HTTP 200 OK with JSON payload `{"status": "Healthy"}`.

---

## 3. Mock Vendor API Tests
*Note: The Technical Design declares `Mock Vendor API Required: NO`. Therefore, no external vendor integration tests (MT-01..MT-03) are applicable or required for this standalone channel app.*

---

## 4. Requirements Traceability Matrix (RTM)

| Requirement ID | Requirement Description | Architectural Component / Endpoint | Test Coverage |
| :--- | :--- | :--- | :--- |
| **FR-01** | `GET /api/v1/students?search=term` case-insensitive substring search | `StudentsController.GetStudents`, EF Core LINQ query | UT-05, IT-02 |
| **FR-02** | `GET /api/v1/students/count` returning total count summary | `StudentsController.GetStudentCount`, EF Core `CountAsync` | IT-03 |
| **FR-03** | Preserve all existing endpoints (`/health`, CRUD operations) | Existing Controller Actions | UT-01, UT-06, IT-01, IT-04, IT-06 |
| **NFR-01** | Zero destructive DDL (`DROP TABLE`, `DROP COLUMN`, `TRUNCATE`) | EF Core Migrations & SQLite Interceptor | UT-04 |
| **NFR-02** | RFC 9457 Problem Details for all error responses | Global Exception Handling Middleware | IT-05 |
| **NFR-03** | Strict JSON payload validation rejecting duplicate/unmapped keys | `System.Text.Json` Global Options | UT-02, UT-03 |