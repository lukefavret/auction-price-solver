"""Split conformal corrections in coins, only for reports with matched calibration data."""
from collections import defaultdict
from math import ceil


# Final-bid only. See docs/improvement-plan/BENCHMARK.md for provenance.
FINAL_MARGINS = {'rough': 3_636_621, 'sample': 2_109_150, 'bank': 3_004_948}


def family(method):
    if method in ('grouped', 'quick'):
        return 'rough'
    if method in ('sample', 'bank'):
        return method
    return None


def fit_margins(rows):
    """Fit separately for sampled quantiles, bank quantiles and rough points."""
    scores = defaultdict(list)
    seen = set()
    for row in rows:
        if row['split'] != 'calibration':
            continue
        key = (row['path'], row['key'])
        if key in seen:
            raise ValueError(f'Duplicate calibration observation {key}')
        seen.add(key)
        group = family(row.get('method'))
        if not group:
            continue
        if group == 'rough':
            # Proven bounds aren't prediction intervals. Calibrate the
            # error of the rough point instead of shrinking hard facts.
            score = abs(row['truth'] - row['estimate'])
        else:
            score = max(0, row['low']-row['truth'], row['truth']-row['high'])
        scores[group].append(score)
    return {group: sorted(values)[ceil(.8*(len(values)+1))-1]
            for group, values in scores.items() if len(values) >= 8}


def calibrated_band(method, mean, band, limits, margins):
    group = family(method)
    if not group or group not in margins or not limits or limits[0] == limits[1]:
        return band
    margin = margins[group]
    low, high = (mean, mean) if group == 'rough' else band
    low = max(limits[0], low-margin)
    high += margin
    if limits[1] is not None:
        high = min(high, limits[1])
    return (low, high) if low < high else band
