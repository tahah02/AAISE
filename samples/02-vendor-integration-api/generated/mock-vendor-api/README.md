# Mock Vendor API

Standalone Mock Vendor API (.NET 8 Web API) providing deterministic account verification responses for testing channel integrations.

## Deterministic Test Accounts

| Account Number | Bank Code | Expected Status | Account Title / Reason |
| :--- | :--- | :--- | :--- |
| `PK36SCBL0000001123456701` | `SCBL` | `200 OK` | Alice Smith (ACTIVE) |
| `PK36SCBL0000001123456702` | `SCBL` | `200 OK` | Bob Jones (ACTIVE) |
| `PK12HBL0000002234567801` | `HBL` | `200 OK` | Acme Corp Ltd (ACTIVE) |
| `PK99MEZN0000003345679001` | `MEZN` | `200 OK` | Global Logistics Inc (ACTIVE) |
| `INVALID0001` | `SCBL` | `404 Not Found` | Account not found |
| `PK36SCBL9999999999999999` | `SCBL` | `422 Unprocessable` | Account is inactive or restricted |

## Running the API
```bash
dotnet run --urls http://127.0.0.1:5100
```

Swagger UI available at `http://127.0.0.1:5100/swagger`.