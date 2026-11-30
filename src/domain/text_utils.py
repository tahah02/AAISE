import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)


def clean_markdown_fence(text: str) -> str:
    s = (text or "").strip()
    prefixes = ("```markdown", "```md", "```json", "```python", "```csharp", "```cs", "```ts", "```")
    for prefix in prefixes:
        if s.startswith(prefix):
            s = s[len(prefix) :]
            break
    if s.endswith("```"):
        s = s[:-3]
    return s.strip()


def extract_json_object(raw_content: str) -> dict[str, Any] | None:
    if not raw_content:
        return None

    cleaned = clean_markdown_fence(raw_content)
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
    except Exception:
        pass

    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw_content, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(1))
            if isinstance(data, dict):
                return data
        except Exception:
            pass

    start = raw_content.find("{")
    end = raw_content.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            data = json.loads(raw_content[start : end + 1])
            if isinstance(data, dict):
                return data
        except Exception:
            pass

    return None
