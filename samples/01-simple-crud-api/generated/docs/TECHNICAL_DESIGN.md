# Technical Design Document: Student CRUD API (Sample 01: Simple CRUD)

## 0. Topology & Mock Vendor Scope
- **Mock Vendor API Required:** NO (Agent 2 Skipped — Standalone Channel App)
- **Mock Vendor Framework:** NONE

## 0.1 Requirements Gaps, Loopholes & Assumptions
- **Assumption 1 (Database File Location):** The SQLite database file (`students.db`) will be located in the application working directory or specified via configuration (`ConnectionStrings:DefaultConnection`), created automatically upon application startup if it does not exist.
- **Assumption 2 (Unique Constraint Conflict Handling):** When a `POST /api/v1/students` request attempts to insert a duplicate `Email` or `EnrollmentNumber`, the database unique index violation will be caught by the data persistence layer or service layer, mapping cleanly to an HTTP `409 Conflict` response with an RFC 7807 Problem Details body.
- **Assumption 3 (Identifier Generation):** Client-provided `Id` values on `POST` requests are ignored or forbidden; the service layer must generate a secure, unique `Guid` (Guid.NewGuid()) and set `CreatedAtUtc` to `DateTime.UtcNow`.
- **Assumption 4 (Search and Pagination):** The `GET /api/v1/students` endpoint returns an unpaginated JSON array of all student records sorted descending by `CreatedAtUtc`, as no pagination parameters or filtering criteria were requested in the baseline SRS.

---

## 1. System Architecture & Component Design

### 1.1 Architectural Pattern
The application follows Clean Architecture principles tailored for a lightweight ASP.NET Core 8.0 Web API (`DOTNET_CSHARP`). The solution structure separates concerns into distinct layers to enforce unidirectional dependency flow (Controllers depend on Services/Repositories, never vice versa).

- **Presentation Layer (`Controllers/`):** Contains ASP.NET Core API Controllers decorated with `[ApiController]` and route attributes. Responsible for HTTP request handling, model binding validation, and returning standardized HTTP status codes with RFC 9457 Problem Details.
- **Service Layer (`Services/`):** Contains business logic, domain validation orchestrations, transaction boundary management, and mapping between domain models and DTOs.
- **Data Access & Persistence Layer (`Repositories/`, `Data/`):** Contains the Entity Framework Core `DbContext` (`StudentDbContext`), database entity models (`Models/`), repository implementations (`Repositories/`), and SQLite connection interceptors enforcing PRAGMA settings.
- **Testing Layer (`channel-app.Tests/`):** Contains xUnit unit tests validating controller endpoints, service logic, and database constraints.

### 1.2 Dependency Injection (DI) & Lifecycle Management
- **DbContext:** Registered with scoped lifetime (`AddDbContext<StudentDbContext>`) tied to the HTTP request lifecycle.
- **Repositories:** Registered as Scoped services (`AddScoped<IStudentRepository, StudentRepository>`) to ensure safe transaction and unit-of-work boundaries per request.
- **Services:** Registered as Scoped services (`AddScoped<IStudentService, StudentService>`) encapsulating business workflows.
- **Interceptors:** Registered as singletons or service-scope dependencies injected into the EF Core DbContext options builder.

### 1.3 Asynchronous Execution Flow
All I/O bound operations (database queries, inserts, deletes) must use asynchronous programming patterns (`async`/`await`) utilizing EF Core's async extensions (`ToListAsync`, `FirstOrDefaultAsync`, `AddAsync`, `SaveChangesAsync`) to maximize thread pool efficiency and concurrency throughput.

---

## 2. Database Design & Domain Model

### 2.1 Database Engine & PRAGMA Enforcement
- **Engine:** SQLite via Entity Framework Core 8.0.
- **Pragma Interceptor:** A custom `SqlitePragmaInterceptor` inheriting from `DbConnectionInterceptor` must intercept connection opening events to execute SQLite PRAGMA commands:
  - `PRAGMA foreign_keys = ON;`
  - `PRAGMA journal_mode = WAL;` (Write-Ahead Logging for concurrent read/write performance).

### 2.2 Entity Schema: `Students` Table
| Column Name | Data Type | Nullable | Constraints & Indexes | Description |
| :--- | :--- | :--- | :--- | :--- |
| `Id` | `TEXT` (UUID) | No | Primary Key (`PK_Students`) | Unique surrogate identifier generated as a GUID. |
| `FullName` | `TEXT` (NVARCHAR) | No | Length: 2–120 characters | The full name of the student. |
| `Email` | `TEXT` (NVARCHAR) | No | Unique Index (`IX_Students_Email`), Valid Email Format | Primary electronic mail address, strictly unique across all students. |
| `EnrollmentNumber` | `TEXT` (NVARCHAR) | No | Unique Index (`IX_Students_EnrollmentNumber`), Length: 3–30 chars | Institution-assigned enrollment identifier, strictly unique. |
| `CreatedAtUtc` | `TEXT` (ISO-8601) | No | UTC Timestamp | Timestamp of record creation, stored as UTC using a value converter. |

### 2.3 ORM Mappings, Migrations & DateTime Persistence
- **DateTime Persistence:** An explicit EF Core `ValueConverter<DateTime, DateTime>` must ensure all `DateTime` properties are serialized and stored in UTC and read back as `DateTimeKind.Utc`.
- **Migrations:** EF Core Migrations will be managed in the project repository to generate and apply schema updates to the SQLite database file.

---

## 3. API Specifications

### 3.1 Global Headers & Pipeline Configuration
- **Reverse Proxy Header Support:** `app.UseForwardedHeaders()` must be placed at the absolute top of the middleware pipeline in `Program.cs` to correctly process incoming proxy headers (`X-Forwarded-For`, `X-Forwarded-Proto`).
- **Strict JSON Parsing:** `System.Text.Json` must be configured with `JsonUnmappedMemberHandling.Disallow` and `JsonNumberHandling.Strict` to reject malformed payloads, unexpected properties, or duplicate JSON keys with an HTTP `400 Bad Request`.
- **Error Handling:** Global exception handling middleware must catch unhandled exceptions and format them into RFC 9457 `ProblemDetails` (`application/problem+json`).

### 3.2 Endpoint Inventory

#### 1. Health Check
- **HTTP Method & Path:** `GET /health`
- **Authentication:** Public / Unauthenticated API (Bypassed)
- **Request Headers:** Standard HTTP headers.
- **Success Response (`200 OK`):**
  ```json
  {
    "status": "healthy"
  }
  ```

#### 2. Create Student
- **HTTP Method & Path:** `POST /api/v1/students`
- **Authentication:** Public / Unauthenticated API (Bypassed)
- **Request Content-Type:** `application/json`
- **Request Body DTO (`CreateStudentRequest`):**
  - `FullName`: string (Required, 2–120 Unicode scalar runes)
  - `Email`: string (Required, valid email format)
  - `EnrollmentNumber`: string (Required, 3–30 Unicode scalar runes)
- **Success Response (`201 Created`):**
  - **Headers:** `Location: /api/v1/students/{id}`
  - **Body (`StudentResponse`):**
    - `id`: string (UUID)
    - `fullName`: string
    - `email`: string
    - `enrollmentNumber`: string
    - `createdAtUtc`: string (ISO-8601 UTC)
- **Error Responses:**
  - `400 Bad Request`: Validation failure (e.g., string length out of bounds, invalid email, duplicate JSON keys). Returns RFC 9457 `ProblemDetails`.
  - `409 Conflict`: Duplicate `Email` or `EnrollmentNumber` already exists in the database. Returns RFC 9457 `ProblemDetails`.

#### 3. List All Students
- **HTTP Method & Path:** `GET /api/v1/students`
- **Authentication:** Public / Unauthenticated API (Bypassed)
- **Success Response (`200 OK`):**
  - **Body:** JSON array of `StudentResponse` objects.

#### 4. Get Student by ID
- **HTTP Method & Path:** `GET /api/v1/students/{id}`
- **Authentication:** Public / Unauthenticated API (Bypassed)
- **Path Parameters:** `id` (Guid)
- **Success Response (`200 OK`):**
  - **Body:** `StudentResponse` object.
- **Error Responses:**
  - `404 Not Found`: Student with the specified ID does not exist. Returns RFC 9457 `ProblemDetails`.

#### 5. Delete Student
- **HTTP Method & Path:** `DELETE /api/v1/students/{id}`
- **Authentication:** Public / Unauthenticated API (Bypassed)
- **Path Parameters:** `id` (Guid)
- **Success Response (`204 No Content`):** Empty body.
- **Error Responses:**
  - `404 Not Found`: Student with the specified ID does not exist. Returns RFC 9457 `ProblemDetails`.

---

## 4. Security, Authentication & Authorization

### 4.1 Authentication Scope
- **Authentication:** Public / Unauthenticated API (Bypassed)
- As specified in the authoritative business requirements, this is a public internal campus API with no JWT, OAuth, API keys, or authorization guards required. All endpoints are publicly accessible.

### 4.2 Security Hardening
- **Input Sanitization & Validation:** All string inputs are validated for length using Unicode scalar counting (`EnumerateRunes().Count()`) and pattern matching (Email regex format).
- **Transport Security:** Production deployments expect TLS termination at the reverse proxy layer, with `UseForwardedHeaders` ensuring correct protocol propagation.

---

## 5. Audit & Validation Rules

### 5.1 Field Lifecycle & Validation Constraints
1. **`FullName`**:
   - Required.
   - Length constraint: Between 2 and 120 Unicode scalar runes.
   - Validation failure results in HTTP 400.
2. **`Email`**:
   - Required.
   - Must conform to standard RFC 5322 email syntax.
   - Must be strictly unique across the database; duplicate insertion attempts trigger HTTP 409 Conflict.
3. **`EnrollmentNumber`**:
   - Required.
   - Length constraint: Between 3 and 30 Unicode scalar runes.
   - Must be strictly unique across the database; duplicate insertion attempts trigger HTTP 409 Conflict.
4. **`CreatedAtUtc`**:
   - Automatically generated by the application layer upon successful entity creation using `DateTime.UtcNow`.
   - Immutable once persisted.

---

## 6. Production Readiness

### 6.1 Logging & Observability
- **Structured Logging:** ASP.NET Core built-in `ILogger<T>` utilized across services and controllers with structured template logging.
- **Correlation IDs:** Middleware captures or generates an `X-Correlation-ID` header for every incoming HTTP request, propagating it through logging scopes.

### 6.2 Health Checks
- Built-in ASP.NET Core health check infrastructure exposing the `/health` endpoint returning `200 OK` (`{"status":"healthy"}`). Additional database connectivity checks can be attached to verify SQLite file accessibility.

---

## 7. Git Workflow & Branching Strategy

### 7.1 Branching Model (GitFlow / GitHub Flow)
- **`main`**: Production-ready branch. Direct commits prohibited; changes enter via Pull Requests.
- **`develop`**: Integration branch for ongoing feature development.
- **Feature Branches**: Named `feature/feature-name` branched from `develop` and merged back via PR upon successful CI build and test execution.

---

## 8. Requirement Traceability Matrix (RTM)

| Requirement ID | Requirement Description | Architectural Component / Layer | Verification Method / Test Coverage |
| :--- | :--- | :--- | :--- |
| **FR-01** | `GET /health` returns `200 OK` with status healthy | `HealthController` / Routing | Integration / Unit Test in `channel-app.Tests` |
| **FR-02** | `POST /api/v1/students` creates student (`201 Created`) | `StudentsController` / `StudentService` / `IStudentRepository` | Unit test verifying successful creation and headers |
| **FR-03** | `POST /api/v1/students` rejects invalid input (`400 Bad Request`) | FluentValidation / Model Binding / JSON Options | Unit test verifying bad request on length/email violations |
| **FR-04** | `POST /api/v1/students` rejects duplicate email/enrollment (`409 Conflict`) | EF Core Unique Index / Service Exception Handling | Unit test verifying 409 Conflict response on duplicate key |
| **FR-05** | `GET /api/v1/students` returns list of all students (`200 OK`) | `StudentsController` / `StudentService` | Unit test verifying list retrieval |
| **FR-06** | `GET /api/v1/students/{id}` returns student or `404 Not Found` | `StudentsController` / `StudentService` | Unit test verifying successful lookup and 404 behavior |
| **FR-07** | `DELETE /api/v1/students/{id}` deletes student or `404 Not Found` | `StudentsController` / `StudentService` | Unit test verifying deletion and 404 behavior |
| **NFR-01** | RFC 7807 Problem Details for all error responses | Global Exception Handling Middleware | Unit tests asserting `application/problem+json` content type |
| **NFR-02** | SQLite PRAGMA enforcement (foreign keys, WAL) | `SqlitePragmaInterceptor` / DbContext Configuration | Database integration tests |