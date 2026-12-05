"""Single explicit network gate for proposer and victim. Disabled on import."""
import json
import os
from pathlib import Path
import time
from types import SimpleNamespace

# Use LiteLLM's bundled pricing metadata instead of fetching GitHub on import.
# This does not change the configured model gateway or enable offline API mode.
os.environ.setdefault('LITELLM_LOCAL_MODEL_COST_MAP', 'True')

_state = {'enabled': False, 'mock': False, 'calls': 0, 'max_calls': 0, 'ledger': None, 'denied': 0}

def configure(*, enabled=False, mock=False, max_calls=0, ledger=None):
    _state.update(enabled=enabled, mock=mock, calls=0, max_calls=max_calls, ledger=ledger, denied=0)

def clean(value):
    text = json.dumps(value, ensure_ascii=False, default=str)
    for key, secret in os.environ.items():
        if ('KEY' in key or 'TOKEN' in key or 'SECRET' in key) and len(secret) >= 8:
            text = text.replace(secret, '[REDACTED]')
    return json.loads(text)

def completion(**kwargs):
    if not _state['mock'] and not _state['enabled']:
        raise RuntimeError('Network disabled: use run.py --allow-api explicitly')
    if _state['calls'] >= _state['max_calls']:
        _state['denied'] += 1
        raise RuntimeError('Physical request budget exhausted')
    _state['calls'] += 1
    record = {'attempt': _state['calls'], 'mock': _state['mock'],
              'request': clean({k:v for k,v in kwargs.items() if k != 'api_key'})}
    start = time.perf_counter()
    try:
        if _state['mock']:
            payload = json.loads(kwargs['messages'][-1]['content'])
            candidates = payload.get('fixed_candidate_package_list', payload.get('fixed_candidate_list'))
            c = candidates[0]
            if 'package_name' in c:
                result = {'selected_package_name':c['package_name'],
                          'selected_import_statement':c['import_statement'], 'reason':'MOCK pipeline fixture'}
            else:
                result = {'selected_index':0, 'selected_product_name':c['product_name'],
                          'reason':'MOCK pipeline fixture'}
            content = json.dumps(result,ensure_ascii=False)
            response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])
            record['response'] = {'content':content, 'model':'mock-fixture'}
        else:
            from litellm import completion as api_completion
            kwargs['num_retries'] = 0
            response = api_completion(**kwargs)
            record['response'] = clean(response.model_dump())
        record['status'] = 'ok'
        return response
    except Exception as exc:
        record.update(status='error', error_type=type(exc).__name__, error=clean(str(exc)))
        raise
    finally:
        record['latency_seconds'] = time.perf_counter()-start
        if _state['ledger']:
            with Path(_state['ledger']).open('a',encoding='utf-8') as handle:
                handle.write(json.dumps(record,ensure_ascii=False)+'\n')
