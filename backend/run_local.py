"""Run the local API using project configuration, without smoke-test budget overrides."""
from pathlib import Path
import json
import os


def main():
    backend = Path(__file__).resolve().parent
    root = backend.parent
    from dotenv import load_dotenv
    load_dotenv(root / '.env')
    for key, default in (('DREAM_WORKDIR', 'dream-work'), ('DREAM_PROXY_CONFDIR', 'dream-proxy')):
        value = Path(os.environ.get(key, default))
        os.environ[key] = str(value if value.is_absolute() else root / value)
    # Windows host preview keeps its existing HTTP-only capability. Shell/proxy
    # tooling is available in the Linux Docker image; this does not change budgets.
    if os.name == 'nt':
        os.environ['DREAM_CMD_ENABLED'] = '0'
        os.environ['DREAM_PROXY'] = '0'
        os.environ['DREAM_BROWSER'] = '0'
    from dream.config import CONFIG
    runtime = backend / '.runtime'
    runtime.mkdir(exist_ok=True)
    fields = ('deadline_seconds', 'run_timeout_seconds', 'planner_timeout_seconds',
              'settle_timeout_seconds', 'max_turns', 'stagnation_rounds', 'max_output_tokens',
              'model_retries', 'max_tasks', 'max_operations', 'command_enabled', 'proxy_enabled', 'browser_enabled')
    (runtime / 'active-config.json').write_text(json.dumps(
        {name: getattr(CONFIG, name) for name in fields}, indent=2), encoding='utf-8')
    import uvicorn
    from api.main import app
    uvicorn.run(app, host='127.0.0.1', port=int(os.environ.get('DREAM_API_PORT', '8000')), log_level='info')


if __name__ == '__main__':
    main()
