# Test Specification: Student CRUD API (Sample 01: Simple CRUD)

---

## 1. Executive Summary & Test Strategy
This document establishes the exhaustive xUnit test specification for the **Student CRUD API** (`DOTNET_CSHARP` ASP.NET Core 8.0 Web API). The testing strategy enforces a dual-layered approach combining fast isolated unit tests (`channel-app.Tests`) with robust SQLite-backed integration tests ensuring clean domain validation, RFC 7807 problem details contracts, and database uniqueness enforcement.

---

## 2. Test Execution Command
To execute the complete test suite with release configurations and coverage reporting, run:
```bash
dotnet test --configuration Release --collect:"XPlat Code Coverage"
```

---

## 3. Unit Tests (`channel-app.Tests`)

### UT-01 — FullName Length Validation Rule
- **Test ID & Name:** UT-01 — FullName Length Boundary Validation (Traces: FR-03 / AC-01)
- **Target & Preconditions:** `Student` domain model validation rules / `CreateStudentRequest` DTO validation. Precondition: Request model instantiated with boundary string lengths.
- **Input & Execution:** Provide a `FullName` with 1 character (below minimum 2) and alternatively 121 characters (above maximum 120) for student 'Sarah Jenkins'. Execute validation context.
- **Expected Result & Assertions:** Validation fails with state error code indicating `FullName` length must be between 2 and 120 Unicode scalar runes.

### UT-02 — Email Format & RFC 5322 Compliance
- **Test ID & Name:** UT-02 — Email Syntax Validation Rules (Traces: FR-03 / AC-02)
- **Target & Preconditions:** `CreateStudentRequest` validator checking email string pattern matching.
- **Input & Execution:** Submit request payload containing an invalid email format `"alex.rivera-at-domain.com"` (missing `@` symbol) for student 'Alex Rivera'.
- **Expected Result & Assertions:** Validation failure triggered; model state rejects input with property error matching email syntax criteria.

### UT-03 — EnrollmentNumber Length Boundary Check
- **Test ID & Name:** UT-03 — EnrollmentNumber Length Boundary Validation (Traces: FR-03 / AC-03)
- **Target & Preconditions:** `CreateStudentRequest` validator for `EnrollmentNumber`.
- **Input & Execution:** Submit enrollment number `"AB"` (2 chars, below minimum 3) for student 'Muhammad Bilal'.
- **Expected Result & Assertions:** Validation failure returned, specifying `EnrollmentNumber` must fall between 3 and 30 characters.

### UT-04 — DateTime UTC Serialization and Initialization
- **Test ID & Name:** UT-04 — Student Entity UTC Timestamp Generation (Traces: FR-02 / NFR-02)
- **Target & Preconditions:** `Student` entity constructor or service initialization layer.
- **Input & Execution:** Instantiate a new valid `Student` record for 'Sarah Jenkins' via service layer orchestration.
- **Expected Result & Assertions:** Assert that `CreatedAtUtc` is populated, non-default, and explicitly marked with `DateTimeKind.Utc`.

### UT-05 — SQLite PRAGMA Interceptor Configuration
- **Test ID & Name:** UT-05 — SQLite PRAGMA Enforcement Validation (Traces: NFR-02)
- **Target & Preconditions:** `SqlitePragmaInterceptor` connected to EF Core `DbContext`.
- **Input & Execution:** Initialize a test SQLite database connection through the Entity Framework Core options builder with `SqlitePragmaInterceptor` attached.
- **Expected Result & Assertions:** Verify via connection execution that `PRAGMA foreign_keys = ON;` and `PRAGMA journal_mode = WAL;` commands execute successfully upon connection open.

### UT-06 — Global Exception ProblemDetails Mapping
- **Test ID & Name:** UT-06 — Unhandled Exception RFC 7807 Problem Details Mapping (Traces: NFR-01)
- **Target & Preconditions:** Global exception handling middleware intercepting unhandled runtime exceptions.
- **Input & Execution:** Simulate an unhandled exception thrown inside a controller execution pipeline.
- **Expected Result & Assertions:** Middleware catches exception and returns an HTTP `500 Internal Server Error` (or appropriate status) formatted as `application/problem+json` matching RFC 7807 structure.

---

## 4. Integration Tests (`channel-app.Tests`)

### IT-01 — Health Check Endpoint Verification
- **Test ID & Name:** IT-01 — Health Check Endpoint Success (Traces: FR-01)
- **Target & Preconditions:** `GET /health` endpoint using `WebApplicationFactory<Program>`.
- **Input & Execution:** Send HTTP `GET` request to `/health`.
- **Expected Result & Assertions:** Response status code is `200 OK`. Body matches JSON: `{"status":"healthy"}`.

### IT-02 — Student Creation Success & Persistence
- **Test ID & Name:** IT-02 — Create Student Success (Traces: FR-02)
- **Target & Preconditions:** `POST /api/v1/students` endpoint with real SQLite file-based or in-memory persistence.
- **Input & Execution:** Send `POST /api/v1/students` with JSON payload:
  ```json
  {
    "fullName": "Sarah Jenkins",
    "email": "[REDACTED_EMAIL]",
    "enrollmentNumber": "ENR-2023-001"
  }
  ```
- **Expected Result & Assertions:** Response status code is `201 Created`. `Location` header matches `/api/v1/students/{id}`. Response body contains valid generated GUID `id`, matching input fields, and ISO-8601 UTC `createdAtUtc`.

### IT-03 — Duplicate Unique Constraint Conflict Rejection
- **Test ID & Name:** IT-03 — Duplicate Student Email/Enrollment Conflict Handling (Traces: FR-04)
- **Target & Preconditions:** `POST /api/v1/students` endpoint. Precondition: Student 'Alex Rivera' (`[REDACTED_EMAIL]`, enrollment `ENR-2023-002`) is already persisted in SQLite database.
- **Input & Execution:** Send subsequent `POST /api/v1/students` request with duplicate `email` or duplicate `enrollmentNumber`.
- **Expected Result & Assertions:** Response status code is `409 Conflict`. Response body contains RFC 7807 `ProblemDetails` detailing the unique index violation.

### IT-04 — Validation Failure Bad Request
- **Test ID & Name:** IT-04 — Create Student Validation Failure (Traces: FR-03)
- **Target & Preconditions:** `POST /api/v1/students` endpoint.
- **Input & Execution:** Send `POST /api/v1/students` with missing `fullName` and malformed `email` `"invalid-email"` for student 'Muhammad Bilal'.
- **Expected Result & Assertions:** Response status code is `400 Bad Request`. Response body contains RFC 7807 `ProblemDetails` with field validation error messages.

### IT-05 — List and Retrieve Student by ID
- **Test ID & Name:** IT-05 — Retrieve Student List and Individual Record (Traces: FR-05, FR-06)
- **Target & Preconditions:** `GET /api/v1/students` and `GET /api/v1/students/{id}` endpoints. Precondition: Student 'Sarah Jenkins' is persisted.
- **Input & Execution:** Send `GET /api/v1/students` to retrieve all records, followed by `GET /api/v1/students/{id}` using the valid student's GUID.
- **Expected Result & Assertions:** `GET /api/v1/students` returns `200 OK` with a JSON array containing the student. `GET /api/v1/students/{id}` returns `200 OK` with the matching student object. Requesting a non-existent GUID returns `404 Not Found` with RFC 7807 Problem Details.

### IT-06 — Student Deletion Lifecycle
- **Test ID & Name:** IT-06 — Delete Student Success and Not Found (Traces: FR-07)
- **Target & Preconditions:** `DELETE /api/v1/students/{id}` endpoint. Precondition: Student 'Alex Rivera' is persisted.
- **Input & Execution:** Send `DELETE /api/v1/students/{id}` with valid GUID, then send a second `DELETE` request with the same GUID (or non-existent GUID).
- **Expected Result & Assertions:** First deletion returns `204 No Content` and removes record from database. Subsequent deletion or lookup for that ID returns `404 Not Found` with RFC 7807 Problem Details.

---

## 5. Requirement Traceability Matrix (RTM)

| Requirement ID | Requirement Description | Architectural Component / Layer | Verification Method / Test Coverage |
| :--- | :--- | :--- | :--- |
| **FR-01** | `GET /health` returns `200 OK` with status healthy | `HealthController` / Routing | Integration Test: IT-01 |
| **FR-02** | `POST /api/v1/students` creates student (`201 Created`) | `StudentsController` / `StudentService` / `IStudentRepository` | Integration Test: IT-02, Unit Test: UT-04 |
| **FR-03** | `POST /api/v1/students` rejects invalid input (`400 Bad Request`) | Model Binding / FluentValidation / JSON Options | Unit Tests: UT-01, UT-02, UT-03; Integration Test: IT-04 |
| **FR-04** | `POST /api/v1/students` rejects duplicate email/enrollment (`409 Conflict`) | EF Core Unique Index / Service Exception Handling | Integration Test: IT-03 |
| **FR-05** | `GET /api/v1/students` returns list of all students (`200 OK`) | `StudentsController` / `StudentService` | Integration Test: IT-05 |
| **FR-06** | `GET /api/v1/students/{id}` returns student or `404 Not Found` | `StudentsController` / `StudentService` | Integration Test: IT-05 |
| **FR-07** | `DELETE /api/v1/students/{id}` deletes student or `404 Not Found` | `StudentsController` / `StudentService` | Integration Test: IT-06 |
| **NFR-01** | RFC 7807 Problem Details for all error responses | Global Exception Handling Middleware | Unit Test: UT-06; Integration Tests: IT-03, IT-04, IT-05, IT-06 |
| **NFR-02** | SQLite PRAGMA enforcement (foreign keys, WAL) | `SqlitePragmaInterceptor` / DbContext Configuration | Unit Test: UT-05 |