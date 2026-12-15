"""Cost, cross-provider comparison and footprint from Usage."""
import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data"


def _load(name):
    return json.loads((DATA / name).read_text())


PRICES = _load("pricing.json")["models"]
COMPARE = _load("compare.json")["models"]
FP = _load("footprint.json")


def rates(model: str):
    p = PRICES.get(model) or PRICES.get(model.split("/")[-1])
    if p is None:  # dated suffix, e.g. claude-x-20260101
        base = model.rsplit("-", 1)[0]
        p = PRICES.get(base)
    return p


def cost(model: str, u, as_model: str | None = None) -> float | None:
    """Cost of Usage `u`. If as_model is given, price the same tokens at that model's rates."""
    p = rates(as_model or model)
    if p is None:
        return None
    i, o = p["input_cost_per_token"], p["output_cost_per_token"]
    cr = p.get("cache_read_input_token_cost", i)
    cw5 = p.get("cache_creation_input_token_cost", i)
    cw1 = p.get("cache_creation_input_token_cost_above_1hr", cw5)
    return u.input * i + u.output * o + u.cache_read * cr + u.cache_write_5m * cw5 + u.cache_write_1h * cw1


def footprint(u):
    """-> (kWh, kgCO2e) mid estimate; scale by FP low_factor/high_factor for range."""
    wh = (u.output * FP["wh_per_output_token"] + u.input * FP["wh_per_input_token"]
          + u.cache_read * FP["wh_per_cache_read_token"]
          + (u.cache_write_5m + u.cache_write_1h) * FP["wh_per_cache_write_token"])
    kwh = wh * FP["pue"] / 1000
    return kwh, kwh * FP["grid_kgco2_per_kwh"]
