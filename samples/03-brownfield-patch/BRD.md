# Business Requirements Document — Brownfield Surgical Patch (Sample 03)

## 1. Context
This is a **lightweight brownfield surgical patch** applied on top of the existing C# ASP.NET Core **Student CRUD API** generated in Sample 01 (`samples/01-simple-crud-api/generated/channel-app`).

## 2. Surgical Change Request (Non-Destructive)
Without dropping or renaming any existing tables, columns, or endpoints, apply this single focused enhancement:

1. **Student Search Filter**:
   - Enhance `GET /api/v1/students` to accept an optional `search` query parameter (`GET /api/v1/students?search=ali`) performing a case-insensitive substring match against `FullName`, `Email`, or `EnrollmentNumber`. When `search` is omitted or empty, return all students as before.
2. **Student Count Summary Endpoint**:
   - Add `GET /api/v1/students/count` returning `200 OK` with `{"totalStudents": <int>}`.
3. **Regression Safety**:
   - Preserve all existing endpoints (`GET /health`, `POST /api/v1/students`, `GET /api/v1/students`, `GET /api/v1/students/{id}`, `DELETE /api/v1/students/{id}`) and existing xUnit tests.
   - Add xUnit test coverage for the `search` filter and `GET /api/v1/students/count`.
   - Zero destructive DDL (`DROP TABLE`, `DROP COLUMN`, `TRUNCATE`).
