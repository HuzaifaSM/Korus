"""Small numeric helpers shared across the game."""
import math

def roundHalfUp(value: float) -> int:
    return math.floor(value + 0.5)


def splitAmount(total: int, weights: dict) -> dict:
    """Splits a whole number between keys in proportion to their weights, so the shares are whole numbers that add back up to `total`
    (the leftovers go to the largest remainders). Shares that come to 0 are left out."""
    weightTotal = sum(weights.values())
    if total <= 0 or weightTotal <= 0:
        return {}
    exact = {key: total * weight / weightTotal for key, weight in weights.items()}
    shares = {key: math.floor(value) for key, value in exact.items()}
    leftover = total - sum(shares.values())
    for key in sorted(exact, key=lambda k: exact[k] - shares[k], reverse=True)[:leftover]:
        shares[key] += 1
    return {key: share for key, share in shares.items() if share > 0}
