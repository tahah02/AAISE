import os

import pytest

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
os.environ["LITELLM_MODE"] = "DEV"
os.environ["LITELLM_TELEMETRY"] = "False"
os.environ["ANONYMOUS_TELEMETRY"] = "False"


@pytest.fixture(autouse=True)
def _isolate_global_settings():
    from src.infrastructure.config import settings
    from src.infrastructure.llm.resilience import default_circuit_breaker, default_rate_limiter

    orig_llm_config = settings._llm_config
    orig_llm_config_path = settings.LLM_CONFIG_PATH
    orig_auth_enabled = settings.AAISE_AUTH_ENABLED
    orig_jwt_secret = settings.AAISE_JWT_SECRET
    # Legacy unit/integration tests opt out of auth unless explicitly enabled (see test_auth_rbac.py)
    settings.AAISE_AUTH_ENABLED = False
    default_rate_limiter.reset()
    default_circuit_breaker.reset()
    try:
        yield
    finally:
        settings._llm_config = orig_llm_config
        settings.LLM_CONFIG_PATH = orig_llm_config_path
        settings.AAISE_AUTH_ENABLED = orig_auth_enabled
        settings.AAISE_JWT_SECRET = orig_jwt_secret
        default_rate_limiter.reset()
        default_circuit_breaker.reset()
