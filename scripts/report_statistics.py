"""Deterministic report statistics; no network or filesystem side effects."""
import math
import statistics
from datetime import datetime


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def benchmark(values):
    valid = [v for v in values if is_number(v)]
    return {
        'mean': statistics.mean(valid) if valid else None,
        'median': statistics.median(valid) if valid else None,
        'sample_count': len(valid),
    }


def relative_change(value, base):
    return value / base - 1 if is_number(value) and is_number(base) and base > 0 else None


def percentile_rank(value, values):
    """Map average ascending rank to 0..100; ties share a rank; singleton=50."""
    if not is_number(value):
        return None
    valid = [v for v in values if is_number(v)]
    if not valid or value not in valid:
        return None
    if len(valid) == 1:
        return 50.0
    below = sum(v < value for v in valid)
    tied = sum(v == value for v in valid)
    return (below + (tied - 1) / 2) / (len(valid) - 1) * 100


def publication_age_days(published_at, collected_at):
    try:
        seconds = (datetime.fromisoformat(collected_at.replace('Z', '+00:00'))
                   - datetime.fromisoformat(published_at.replace('Z', '+00:00'))).total_seconds()
        return seconds / 86400 if seconds >= 0 else None
    except (ValueError, TypeError, AttributeError):
        return None
