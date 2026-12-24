# Technical Design Document: Brownfield Surgical Patch (Sample 03) — ASP.NET Core Web API

## 0. Topology & Mock Vendor Scope
- **Mock Vendor API Required:** NO (Agent 2 Skipped — Standalone Channel App)
- **Mock Vendor Framework:** NONE

## 0.1 Requirements Gaps, Loopholes & Assumptions
1. **Gap:** The brownfield surgical patch introduces a search filter (`search`) and a count summary endpoint (`GET /api/v1/students/count`) without defining pagination for the search results.
   - **Assumption:** The search endpoint (`GET /api/v1/students`) returns an unpaged list matching the design pattern of the original Sample 01 CRUD API, returning all matching records in a single array response.
2. **Gap:** Case-insensitive substring matching rules across multiple properties (`FullName`, `Email`, `EnrollmentNumber`) can have performance implications as the table grows.
   - **Assumption:** SQLite case-insensitive comparison using `EF.Functions.Like` or `.ToLower()` LINQ translations combined with appropriate functional indexing is sufficient for the scale of this brownfield sample.
3. **Gap:** Authentication and authorization rules were not specified in Sample 01 or Sample 03.
   - **Assumption:** All endpoints remain completely public and unauthenticated (`Authentication: Public / Unauthenticated API (Bypassed)`), preserving exact backward compatibility with the existing channel app.

---

## 1. System Architecture & Component Design

### 1.1 Architectural Pattern
The application follows a clean, layered architectural pattern appropriate for **DOTNET_CSHARP** (ASP.NET Core Web API):
- **Presentation Layer (Controllers):** Handles HTTP request parsing, routing, validation invocation, and response serialization conforming to RFC 9457 Problem Details.
- **Service/Business Logic Layer:** Encapsulates core validation, filtering, and domain aggregation rules.
- **Data Access Layer (EF Core):** Manages persistence operations, SQLite configuration, and interceptor integration.

### 1.2 Dependency Injection (DI) Registrations
- **DbContext Registration:** Registered as a scoped service using EF Core with SQLite provider, configured with the `SqlitePragmaInterceptor`.
- **Services:** Domain services registered with scoped lifetime.
- **JSON Serialization Options:** Configured globally in `Program.cs` with `JsonUnmappedMemberHandling.Disallow` and `JsonNumberHandling.Strict` to reject duplicate keys and unexpected payloads with HTTP 400 Bad Request.

### 1.3 Middleware Pipeline Order
The middleware execution sequence in `Program.cs` is strictly maintained as follows:
1. `app.UseForwardedHeaders()` (Mandatory at the very top of the middleware pipeline)
2. Custom Correlation ID Middleware
3. Global Exception Handling / RFC 9457 Problem Details Middleware
4. Routing Middleware
5. Authorization Middleware (configured as pass-through/public per system requirements)
6. Controller Endpoints Mapping

---

## 2. Database Design & Domain Model

### 2.1 Entity: `Student`
The existing `Student` entity from Sample 01 is preserved without dropping or renaming any columns or tables.

| Column Name | Data Type | Nullable | Constraints / Details |
| :--- | :--- | :--- | :--- |
| `Id` | `Guid` | No | Primary Key (`PK_Students`) |
| `FullName` | `TEXT` (String) | No | Max length 150 characters, Unicode scalar validated |
| `Email` | `TEXT` (String) | No | Max length 250 characters, Unique Index (`IX_Students_Email`), Unicode scalar validated |
| `EnrollmentNumber` | `TEXT` (String) | No | Max length 50 characters, Unique Index (`IX_Students_EnrollmentNumber`), Unicode scalar validated |
| `CreatedAt` | `DATETIME` (UTC) | No | UTC roundtrip persistence via value converter |

### 2.2 EF Core Persistence & SQLite Interceptor
- **`SqlitePragmaInterceptor`:** Implements `DbConnectionInterceptor` to execute `PRAGMA foreign_keys = ON;` and `PRAGMA journal_mode = WAL;` upon every database connection opening.
- **DateTime Converter:** All `DateTime` properties utilize an explicit UTC roundtrip `ValueConverter<DateTime, DateTime>` to guarantee timezone integrity in SQLite.

---

## 3. API Specifications

### 3.1 Base URL & Content Negotiation
- Base Route: `/api/v1/students`
- Content Type: `application/json` (Requests & Responses)
- Error Content Type: `application/problem+json` (RFC 9457)

### 3.2 Endpoint Inventory

#### 1. Health Check
- **Endpoint:** `GET /health`
- **Response Status:** `200 OK`
- **Response Body:** `{"status": "Healthy"}`

#### 2. Create Student
- **Endpoint:** `POST /api/v1/students`
- **Request Payload:** `StudentCreateDto` (`FullName`, `Email`, `EnrollmentNumber`)
- **Response Statuses:** `201 Created` (with `Location` header), `400 Bad Request`, `422 Unprocessable Entity`

#### 3. List / Search Students (Enhanced)
- **Endpoint:** `GET /api/v1/students`
- **Query Parameters:** `search` (optional string)
- **Behavior:** Performs case-insensitive substring matching against `FullName`, `Email`, or `EnrollmentNumber` when `search` is provided and non-empty. Returns all students if `search` is omitted or empty.
- **Response Status:** `200 OK`
- **Response Body:** Array of `StudentResponseDto`

#### 4. Get Student Count Summary (New)
- **Endpoint:** `GET /api/v1/students/count`
- **Response Status:** `200 OK`
- **Response Body:**
  ```json
  {
    "totalStudents": 42
  }
  ```

#### 5. Get Student by ID
- **Endpoint:** `GET /api/v1/students/{id}`
- **Response Statuses:** `200 OK`, `404 Not Found`

#### 6. Delete Student
- **Endpoint:** `DELETE /api/v1/students/{id}`
- **Response Statuses:** `204 No Content`, `404 Not Found`

---

## 4. Security, Authentication & Authorization

- **Authentication:** Public / Unauthenticated API (Bypassed). No JWT or authorization guards are configured, maintaining exact backward compatibility with the existing channel app.
- **Input Sanitization & Security:** Strict JSON parsing (`JsonUnmappedMemberHandling.Disallow`) prevents malformed payload injection and duplicate key exploits.

---

## 5. Audit & Validation Rules

- **String Length Boundaries:** String lengths must be validated using Unicode scalar counting (`EnumerateRunes().Count()`).
- **Email Format:** Validated against standard RFC email syntax rules.
- **Immutability:** `CreatedAt` is automatically populated in UTC upon creation and is immutable.

---

## 6. Production Readiness

- **Rate Limiting:** IP-based sliding window rate limiting applied to high-frequency endpoints.
- **Structured Logging:** JSON-formatted structured logging via Serilog incorporating correlation IDs.
- **Correlation IDs:** Propagated via `X-Correlation-ID` request/response headers.
- **Health Checks:** Endpoint `/health` monitors database connectivity and storage availability.

---

## 7. Git Workflow & Branching Strategy

- **Branching Model:** Trunk-Based Development with short-lived feature branches (`feature/surgical-patch-search-count`).
- **PR Requirements:** Automated xUnit test suite execution, static analysis checks, and zero destructive DDL verification.

---

## 8. Requirement Traceability Matrix

| Requirement ID | Requirement Description | Architectural Component / Endpoint | Test Coverage |
| :--- | :--- | :--- | :--- |
| **FR-01** | `GET /api/v1/students?search=term` case-insensitive substring search | `StudentsController.GetStudents`, EF Core LINQ query | xUnit Integration Test |
| **FR-02** | `GET /api/v1/students/count` returning total count summary | `StudentsController.GetStudentCount`, EF Core `CountAsync` | xUnit Integration Test |
| **FR-03** | Preserve all existing endpoints (`/health`, CRUD operations) | Existing Controller Actions | Existing & Extended xUnit Tests |
| **NFR-01** | Zero destructive DDL (`DROP TABLE`, `DROP COLUMN`, `TRUNCATE`) | EF Core Migrations | Migration Review & Tests |
| **NFR-02** | RFC 9457 Problem Details for all error responses | Global Exception Handling Middleware | xUnit Error Tests |
| **NFR-03** | Strict JSON payload validation rejecting duplicate keys | `System.Text.Json` Global Options | xUnit Payload Tests |