"""CVSS 3.1 base score — deterministic, offline. Formula per FIRST CVSS v3.1 spec.

Only the Base metric group is scored (no Temporal/Environmental). `evaluate` turns a
base vector string into a normalized vector, a 0-10 score and a qualitative severity.
"""
from __future__ import annotations

import math

# Numeric weights per the spec. PR depends on Scope and is handled separately.
_W = {
    'AV': {'N': 0.85, 'A': 0.62, 'L': 0.55, 'P': 0.2},
    'AC': {'L': 0.77, 'H': 0.44},
    'UI': {'N': 0.85, 'R': 0.62},
    'C': {'H': 0.56, 'L': 0.22, 'N': 0.0},
    'I': {'H': 0.56, 'L': 0.22, 'N': 0.0},
    'A': {'H': 0.56, 'L': 0.22, 'N': 0.0},
}
_PR_UNCHANGED = {'N': 0.85, 'L': 0.62, 'H': 0.27}
_PR_CHANGED = {'N': 0.85, 'L': 0.68, 'H': 0.5}
_ALLOWED = {'AV': 'NALP', 'AC': 'LH', 'PR': 'NLH', 'UI': 'NR', 'S': 'UC', 'C': 'HLN', 'I': 'HLN', 'A': 'HLN'}
_ORDER = ('AV', 'AC', 'PR', 'UI', 'S', 'C', 'I', 'A')


class CvssError(ValueError):
    """Invalid or incomplete CVSS 3.1 base vector."""


def parse_vector(vector: str) -> dict:
    """Return the 8 base metrics as {code: value}; raise CvssError if anything is off."""
    if not isinstance(vector, str) or not vector.strip():
        raise CvssError('provide a CVSS 3.1 base vector')
    metrics: dict[str, str] = {}
    for part in (p for p in vector.strip().split('/') if p):
        if part.upper().startswith('CVSS:'):
            if part.upper() not in ('CVSS:3.1', 'CVSS:3.0'):
                raise CvssError('only CVSS 3.1 vectors are supported')
            continue
        key, sep, value = part.partition(':')
        key, value = key.upper(), value.upper()
        if not sep or key not in _ALLOWED:
            raise CvssError(f'unexpected metric segment: {part}')
        if value not in _ALLOWED[key]:
            raise CvssError(f'invalid value "{value}" for metric {key}')
        metrics[key] = value
    missing = [k for k in _ORDER if k not in metrics]
    if missing:
        raise CvssError(f'missing base metric(s): {", ".join(missing)}')
    return {k: metrics[k] for k in _ORDER}


def _roundup(value: float) -> float:
    """Spec roundup: round up to one decimal place."""
    scaled = round(value * 100000)
    if scaled % 10000 == 0:
        return scaled / 100000.0
    return (math.floor(scaled / 10000) + 1) / 10.0


def base_score(vector: str) -> float:
    m = parse_vector(vector)
    changed = m['S'] == 'C'
    pr = (_PR_CHANGED if changed else _PR_UNCHANGED)[m['PR']]
    iss = 1 - (1 - _W['C'][m['C']]) * (1 - _W['I'][m['I']]) * (1 - _W['A'][m['A']])
    impact = (7.52 * (iss - 0.029) - 3.25 * (iss - 0.02) ** 15) if changed else (6.42 * iss)
    exploitability = 8.22 * _W['AV'][m['AV']] * _W['AC'][m['AC']] * pr * _W['UI'][m['UI']]
    if impact <= 0:
        return 0.0
    raw = 1.08 * (impact + exploitability) if changed else (impact + exploitability)
    return _roundup(min(raw, 10.0))


def severity(score: float) -> str:
    if score <= 0:
        return 'none'
    if score < 4.0:
        return 'low'
    if score < 7.0:
        return 'medium'
    if score < 9.0:
        return 'high'
    return 'critical'


def normalize_vector(vector: str) -> str:
    m = parse_vector(vector)
    return 'CVSS:3.1/' + '/'.join(f'{k}:{m[k]}' for k in _ORDER)


def evaluate(vector: str) -> dict:
    """{'vector','score','severity'} for a base vector, or raise CvssError."""
    score = base_score(vector)
    return {'vector': normalize_vector(vector), 'score': score, 'severity': severity(score)}
