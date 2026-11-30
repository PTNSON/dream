"""Token accounting from recorded response metadata, never inferred from text length."""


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
