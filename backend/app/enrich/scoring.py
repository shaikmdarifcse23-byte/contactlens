"""Confidence scoring and waterfall ordering (the formulas from the design doc)."""
import math
from dataclasses import dataclass

# ~30% of B2B contact data goes stale a year -> survival 0.7/yr -> tau = 1/ln(1/0.7) years.
TAU_DAYS = 365.0 / math.log(1 / 0.7)


@dataclass
class Evidence:
    reliability: float  # r_s in [0, 1]
    age_days: float     # a_s


def confidence(evidence: list[Evidence], smtp_verified_recently: bool = False, catch_all: bool = False) -> float:
    """conf = 1 - prod_s (1 - r_s * exp(-a_s / tau)), then the SMTP floor and catch-all cap."""
    miss = 1.0
    for e in evidence:
        miss *= 1.0 - max(0.0, min(1.0, e.reliability)) * math.exp(-e.age_days / TAU_DAYS)
    conf = 1.0 - miss
    if smtp_verified_recently:
        conf = max(conf, 0.9)
    if catch_all:
        conf = min(conf, 0.7)
    return round(conf, 3)


def label(conf: float) -> str:
    if conf >= 0.9:
        return "verified"
    if conf >= 0.7:
        return "likely"
    return "guessed"


def order_by_cost_per_hit(stats: dict[str, tuple[float, int, int]]) -> list[str]:
    """stats: name -> (cost per call, hits, calls). Sort ascending by c / h_hat.

    h_hat is the Beta(1, 1) posterior mean, so a new provider starts at 0.5 instead of 0 or 1.
    Minimizing expected cost to the first hit = sorting by c_i / h_i (sequential search result).
    """
    def ratio(item):
        cost, hits, calls = item[1]
        h_hat = (hits + 1) / (calls + 2)
        return cost / h_hat
    return [name for name, _ in sorted(stats.items(), key=ratio)]
