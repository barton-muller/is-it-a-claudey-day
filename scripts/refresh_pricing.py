"""Refresh data/pricing.json from LiteLLM. Usage: uv run python scripts/refresh_pricing.py"""
import datetime
import json
import urllib.request
from pathlib import Path

URL = "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
KEYS = ("input_cost_per_token", "output_cost_per_token", "cache_read_input_token_cost",
        "cache_creation_input_token_cost", "cache_creation_input_token_cost_above_1hr")
PROVIDERS = ("anthropic", "openai", "gemini", "deepseek", "mistral", "xai")

d = json.load(urllib.request.urlopen(URL))
keep = {k: {"provider": v["litellm_provider"], **{x: v[x] for x in KEYS if x in v}}
        for k, v in d.items()
        if isinstance(v, dict) and v.get("mode") == "chat" and v.get("litellm_provider") in PROVIDERS
        and KEYS[0] in v and KEYS[1] in v}
out = Path(__file__).resolve().parents[1] / "data" / "pricing.json"
out.write_text(json.dumps({"source": "BerriAI/litellm", "fetched": datetime.date.today().isoformat(), "models": keep},
                          indent=0, sort_keys=True))
print(len(keep), "models")
