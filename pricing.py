import decimal
import re

__all__ = ['estimate']

# Rates in USD per million tokens, scaled by 10,000 for exact arithmetic.
# Columns: fresh input, cached input, output, 30m write, 12h write.
_RATES = {
    'gpt-6.3-astra': (40000, 2000, 200000, 50000, 100000),
    'gpt-6.2-sol': (10000, 500, 50000, 12500, 25000),
    'gpt-6.1-terra': (5000, 250, 25000, 6250, 12500),
    'gpt-6-luna': (500, 50, 2500, 625, 1250),
    'gpt-5.4-mini': (3750, 375, 22500, None, None),
}

_DATE_SUFFIX = re.compile(r'-[0-9]{4}-[0-9]{2}-[0-9]{2}\Z')
_WRITE_TTLS = frozenset({'ttl_30m_tokens', 'ttl_12h_tokens'})


def _count(value: object, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f'{name} must be a nonnegative integer')
    return value


def _details(value: object, name: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f'{name} must be a dictionary')
    return value


def estimate(model: str, usage: dict) -> decimal.Decimal:
    """Return the exact USD cost of a short Batch API request.

    Input tokens include cached hits and cache writes. Output tokens already
    include reasoning tokens. A write total, when supplied, must agree with
    the TTL breakdown. Unknown models raise KeyError; invalid usage raises
    ValueError.
    """
    if not isinstance(model, str):
        raise KeyError(model)
    base_model = _DATE_SUFFIX.sub('', model)
    if base_model not in _RATES:
        raise KeyError(model)
    fresh_rate, hit_rate, output_rate, rate_30m, rate_12h = _RATES[base_model]

    usage = _details(usage, 'usage')
    input_tokens = _count(usage.get('input_tokens'), 'input_tokens')
    output_tokens = _count(usage.get('output_tokens'), 'output_tokens')
    details = _details(usage.get('input_tokens_details', {}),
                       'input_tokens_details')
    hits = _count(details.get('cached_tokens', 0), 'cached_tokens')
    write_details = _details(details.get('cache_write_tokens_details', {}),
                             'cache_write_tokens_details')

    if set(write_details) - _WRITE_TTLS:
        raise ValueError('Unknown cache write TTL')

    writes_30m = _count(write_details.get('ttl_30m_tokens', 0),
                        'ttl_30m_tokens')
    writes_12h = _count(write_details.get('ttl_12h_tokens', 0),
                        'ttl_12h_tokens')
    ttl_total = writes_30m + writes_12h
    writes = _count(details.get('cache_write_tokens', ttl_total),
                    'cache_write_tokens')

    if writes != ttl_total:
        raise ValueError('Cache write total does not match TTL breakdown')
    if hits + writes > input_tokens:
        raise ValueError('Cached hits and writes exceed total input tokens')
    if writes and (rate_30m is None or rate_12h is None):
        raise ValueError(f'{base_model} does not support cache writes')

    fresh = input_tokens - hits - writes
    cost_units = (fresh * fresh_rate
                  + hits * hit_rate
                  + output_tokens * output_rate)
    if writes:
        cost_units += writes_30m * rate_30m + writes_12h * rate_12h

    # Divide by 10,000 (rate scaling) and 1,000,000 (per-million pricing).
    # Decimal construction from a string avoids context-dependent rounding.
    return decimal.Decimal(f'{cost_units}e-10')
