import asyncio
import time
from typing import Any

import httpx


async def run_chaos_probes(
    base_url: str,
    test_cases: list[dict[str, Any]],
    client: httpx.AsyncClient,
) -> list[dict[str, Any]]:
    if not base_url or not test_cases:
        return []

    base = base_url.rstrip("/")
    channel_cases = [
        tc for tc in test_cases
        if not str(tc.get("test_key", "")).upper().startswith("MT-")
        and str(tc.get("endpoint", "")).startswith("/")
    ]
    if not channel_cases:
        return []

    results: list[dict[str, Any]] = []

    # CHAOS-01: Malformed JSON Probe on first POST/PUT endpoint
    write_case = next(
        (tc for tc in channel_cases if str(tc.get("http_method", "")).upper() in ("POST", "PUT", "PATCH")),
        None,
    )
    if write_case:
        ep = str(write_case["endpoint"]).split("?", 1)[0]
        method = str(write_case["http_method"]).upper()
        t0 = time.perf_counter()
        try:
            resp = await client.request(
                method,
                f"{base}{ep}",
                content=b"{malformed_json::",
                headers={"Content-Type": "application/json"},
            )
            ms = int((time.perf_counter() - t0) * 1000)
            ok = 400 <= resp.status_code < 500
            results.append({
                "test_key": "CHAOS-01",
                "test_name": "Chaos: Malformed JSON Resilience",
                "category": "CHAOS",
                "http_method": method,
                "endpoint": ep,
                "expected_status": 400,
                "actual_status": resp.status_code,
                "status": "PASSED" if ok else "FAILED",
                "duration": f"{ms}ms",
                "duration_ms": ms,
                "details": (
                    f"Handled malformed JSON gracefully with HTTP {resp.status_code}."
                    if ok
                    else f"Server crashed or accepted malformed JSON (HTTP {resp.status_code}, expected 4xx)."
                ),
            })
        except (httpx.HTTPError, OSError, ValueError) as exc:
            results.append({
                "test_key": "CHAOS-01",
                "test_name": "Chaos: Malformed JSON Resilience",
                "category": "CHAOS",
                "http_method": method,
                "endpoint": ep,
                "expected_status": 400,
                "actual_status": 0,
                "status": "FAILED",
                "duration": "0ms",
                "duration_ms": 0,
                "details": f"Connection failure during malformed JSON probe: {exc}",
            })

    # CHAOS-02: Invalid / Non-Existent Resource ID Probe
    get_case = next(
        (tc for tc in channel_cases if str(tc.get("http_method", "")).upper() == "GET"),
        None,
    )
    if get_case:
        raw_ep = str(get_case["endpoint"]).split("?", 1)[0].rstrip("/")
        invalid_ep = f"{raw_ep}/nonexistent-chaos-id-999999" if raw_ep and raw_ep != "/health" else "/api/v1/nonexistent-chaos-route-999999"
        t0 = time.perf_counter()
        try:
            resp = await client.get(f"{base}{invalid_ep}")
            ms = int((time.perf_counter() - t0) * 1000)
            ok = resp.status_code < 500
            results.append({
                "test_key": "CHAOS-02",
                "test_name": "Chaos: Invalid Resource ID Boundary",
                "category": "CHAOS",
                "http_method": "GET",
                "endpoint": invalid_ep,
                "expected_status": 404,
                "actual_status": resp.status_code,
                "status": "PASSED" if ok else "FAILED",
                "duration": f"{ms}ms",
                "duration_ms": ms,
                "details": (
                    f"Invalid ID handled without server crash (HTTP {resp.status_code})."
                    if ok
                    else f"Unhandled 5xx crash on invalid resource ID (HTTP {resp.status_code})."
                ),
            })
        except (httpx.HTTPError, OSError, ValueError) as exc:
            results.append({
                "test_key": "CHAOS-02",
                "test_name": "Chaos: Invalid Resource ID Boundary",
                "category": "CHAOS",
                "http_method": "GET",
                "endpoint": invalid_ep,
                "expected_status": 404,
                "actual_status": 0,
                "status": "FAILED",
                "duration": "0ms",
                "duration_ms": 0,
                "details": f"Connection failure during invalid ID probe: {exc}",
            })

        # CHAOS-03: Concurrent Burst Stability Probe (5 simultaneous GET requests)
        burst_ep = str(get_case["endpoint"])
        t0 = time.perf_counter()
        responses = await asyncio.gather(
            *(client.get(f"{base}{burst_ep}") for _ in range(5)),
            return_exceptions=True,
        )
        ms = int((time.perf_counter() - t0) * 1000)
        server_errors = [
            r for r in responses
            if isinstance(r, Exception) or (isinstance(r, httpx.Response) and r.status_code >= 500)
        ]
        ok = len(server_errors) == 0
        results.append({
            "test_key": "CHAOS-03",
            "test_name": "Chaos: Concurrent Burst Stability (5x)",
            "category": "CHAOS",
            "http_method": "GET",
            "endpoint": burst_ep,
            "expected_status": 200,
            "actual_status": 200 if ok else 500,
            "status": "PASSED" if ok else "FAILED",
            "duration": f"{ms}ms",
            "duration_ms": ms,
            "details": (
                f"All 5 concurrent GET requests completed without 5xx or lock errors in {ms}ms."
                if ok
                else f"{len(server_errors)}/5 concurrent requests crashed with 5xx/connection error."
            ),
        })

    return results
