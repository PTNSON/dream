"""Token accounting from recorded response metadata, never inferred from text length."""
from datetime import timedelta, timezone

_KEYS = ('input_tokens', 'output_tokens', 'cache_read_tokens', 'cache_write_tokens')


def _integer(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    return value if isinstance(value, int) and value >= 0 else None


def normalize_usage(normalized=None, provider=None, raw=None):
    """LangChain normalized input includes cache; raw Anthropic input excludes it."""
    for usage, mode in ((normalized, 'normalized'), (provider, 'openai'), (raw, 'raw')):
        if not isinstance(usage, dict):
            continue
        input_tokens = _integer(usage.get('prompt_tokens' if mode == 'openai' else 'input_tokens'))
        output_tokens = _integer(usage.get('completion_tokens' if mode == 'openai' else 'output_tokens'))
        if input_tokens is None or output_tokens is None:
            continue
        if mode == 'normalized':
            details = usage.get('input_token_details') or {}
            details = details if isinstance(details, dict) else {}
            read = _integer(details.get('cache_read')) or 0
            write = _integer(details.get('cache_creation')) or 0
        elif mode == 'openai':
            details = usage.get('prompt_tokens_details') or {}
            read = (_integer(details.get('cached_tokens')) or 0) if isinstance(details, dict) else 0
            write = 0
        else:
            read = _integer(usage.get('cache_read_input_tokens')) or 0
            write = _integer(usage.get('cache_creation_input_tokens')) or 0
            input_tokens += read + write
        return dict(input_tokens=input_tokens, output_tokens=output_tokens,
                    cache_read_tokens=min(read, input_tokens), cache_write_tokens=min(write, input_tokens))
    return None


def _empty():
    return dict.fromkeys(_KEYS, 0)


def _add(target, value):
    for key in _KEYS:
        target[key] += value[key]


async def recorded_usage(con, generated_at, days):
    today = generated_at.astimezone(timezone(timedelta(hours=7))).date()
    dates = [today - timedelta(days=days - 1 - index) for index in range(days)]
    all_time = _empty()
    period = _empty()
    daily = {day: _empty() for day in dates}
    models = {}
    measured_ids = set()
    model_calls = await con.fetchval("""
        SELECT count(*) FROM agent_events v JOIN agent_sessions s ON s.id=v.session_id
        JOIN explorations e ON e.id=s.exploration_id
        WHERE NOT e.conversation_only AND v.kind='model_response'
    """)
    # Project only usage/model metadata. Do not load prompt, reasoning or tool content.
    query = """
        SELECT v.id,timezone('Asia/Ho_Chi_Minh',v.created_at)::date AS day,
          body->'usage_metadata' AS normalized,
          body#>'{response_metadata,token_usage}' AS provider,
          body#>'{response_metadata,usage}' AS raw,
          COALESCE(NULLIF(body#>>'{response_metadata,model_name}',''),
                   NULLIF(body#>>'{response_metadata,model}',''),'Unattributed') AS model
        FROM agent_events v JOIN agent_sessions s ON s.id=v.session_id
        JOIN explorations e ON e.id=s.exploration_id
        CROSS JOIN LATERAL jsonb_array_elements(
          CASE WHEN jsonb_typeof(v.data->'generations')='array' THEN v.data->'generations' ELSE '[]'::jsonb END
        ) AS generation(value)
        CROSS JOIN LATERAL (SELECT COALESCE(generation.value->0->'data',generation.value->0) AS body) AS message
        WHERE NOT e.conversation_only AND v.kind='model_response' ORDER BY v.id
    """
    async for row in con.cursor(query, prefetch=256):
        usage = normalize_usage(row['normalized'], row['provider'], row['raw'])
        if usage is None:
            continue
        measured_ids.add(row['id'])
        _add(all_time, usage)
        if row['day'] not in daily:
            continue
        _add(period, usage)
        _add(daily[row['day']], usage)
        model = models.setdefault(row['model'], {'totals': _empty(), 'daily': {day: _empty() for day in dates}})
        _add(model['totals'], usage)
        _add(model['daily'][row['day']], usage)
    return {
        'available': bool(measured_ids), 'model_calls': model_calls,
        'measured_calls': len(measured_ids), 'unmetered_calls': model_calls - len(measured_ids),
        'all_time': all_time, 'totals': period,
        'daily': [{'day': day, **values} for day, values in daily.items()],
        'models': [{'model': model, 'totals': value['totals'],
                    'daily': [{'day': day, **values} for day, values in value['daily'].items()]}
                   for model, value in sorted(models.items())],
    }
