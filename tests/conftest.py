import os

import pytest

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
os.environ["LITELLM_MODE"] = "DEV"
os.environ["LITELLM_TELEMETRY"] = "False"
os.environ["ANONYMOUS_TELEMETRY"] = "False"


@pytest.fixture(autouse=True)
def _isolate_global_settings():
    from src.infrastructure.config import settings

    orig_llm_config = settings._llm_config
    orig_llm_config_path = settings.LLM_CONFIG_PATH
    try:
        yield
    finally:
        settings._llm_config = orig_llm_config
        settings.LLM_CONFIG_PATH = orig_llm_config_path
