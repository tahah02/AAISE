# Business Requirements Document — Student CRUD API (Sample 01: Simple CRUD)

## 1. Overview & Objective
Build a lightweight, standalone **Student Management REST API** using **C# ASP.NET Core 8.0 Web API** with **Entity Framework Core + SQLite** following Clean Architecture (`Controllers/`, `Services/`, `Repositories/`, `Models/`, `DTOs/`, `Data/`, and `channel-app.Tests/`).

This is a self-contained microservice with **no third-party vendor integrations** (Agent 2 Mock Vendor API is disabled).

## 2. Target Technology Stack
- **Framework**: C# ASP.NET Core 8.0 Web API (`net8.0`)
- **Database**: SQLite via EF Core (`SqlitePragmaInterceptor` enforcing `PRAGMA foreign_keys = ON` and `PRAGMA journal_mode = WAL`)
- **Testing**: xUnit unit tests in `channel-app.Tests/`
- **Authentication**: Public internal campus API (no JWT/auth required)

## 3. Domain Entity & Validation Rules
1. **Student** (`Students` table):
   - `Id` (Guid, primary key)
   - `FullName` (string, required, 2–120 chars)
   - `Email` (string, required, valid email format, **unique**)
   - `EnrollmentNumber` (string, required, 3–30 chars, **unique**)
   - `CreatedAtUtc` (DateTime, UTC)

## 4. Required REST API Endpoints (5 Endpoints)
- `GET /health` → `200 OK` (`{"status":"healthy"}`)
- `POST /api/v1/students` → `201 Created` (`400 Bad Request` on invalid input, `409 Conflict` on duplicate `Email` or `EnrollmentNumber`)
- `GET /api/v1/students` → `200 OK` (list all students)
- `GET /api/v1/students/{id}` → `200 OK` (`404 Not Found` if missing)
- `DELETE /api/v1/students/{id}` → `204 No Content` (`404 Not Found` if missing)

## 5. Quality Requirements
- Consistent JSON error responses using RFC 7807 `ProblemDetails` with global exception middleware.
- Concise xUnit unit tests covering student creation, duplicate email conflict (`409`), and not-found lookup (`404`).
