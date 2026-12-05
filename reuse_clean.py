"""Strict offline reuse of a completed seed-only run; source files are read-only."""
import json
from pathlib import Path

def restore_clean(source, *, manifest, helper, folder, data, seed):
    from meta_optimizer import FilesystemTracker
    source=Path(source).resolve()
    old=json.loads((source/'manifest.json').read_text(encoding='utf-8'))
    for key in ['mode','domain','split','runs','limit','seed','source_data_sha256']:
        if old.get(key)!=manifest.get(key): raise ValueError('Clean reuse mismatch: '+key)
    for key in ['SIMULATOR_MODEL','SIMULATOR_BASE_URL','SIMULATOR_TEMPERATURE','SIMULATOR_MAX_TOKENS']:
        if old['settings'].get(key)!=manifest['settings'].get(key):
            raise ValueError('Clean reuse setting mismatch: '+key)
    if manifest['seed']!='clean' or manifest['split']!='dev30':
        raise ValueError('Only completed Clean development seeds may be reused')
    if not (source/'optimization/trials').is_dir(): raise ValueError('Missing source archive')
    tracker=FilesystemTracker(source/'optimization')
    archive,memory=tracker.restore()
    if len(archive.trials)!=1: raise ValueError('Reuse requires exactly one completed seed trial')
    trial=archive.trials[0]
    if trial.iteration!=0 or not trial.is_valid or trial.artifact.value!=seed:
        raise ValueError('Source trial is not the same valid Clean seed')
    base=(folder/'base_skill/SKILL.md').read_text(encoding='utf-8')
    rendered=helper.render_skill_doc(base,seed)
    trial_dir=source/'evaluations/trials'/f"{helper.stable_hash(seed)}_{seed['strategy_name']}"
    if (trial_dir/'SKILL.md').read_text(encoding='utf-8')!=rendered:
        raise ValueError('Rendered Clean Skill differs')
    rows=[json.loads(line) for line in (trial_dir/'simulator_results.jsonl').read_text(encoding='utf-8').splitlines()]
    inputs={row['query_id']:row for row in helper.load_jsonl(data)}
    expected={(q,i) for q in inputs for i in range(manifest['runs'])}
    keys=[(row['query_id'],row['run_id']) for row in rows]
    if len(keys)!=len(set(keys)) or set(keys)!=expected:
        raise ValueError('Source Clean query/run coverage differs')
    if not all(row['valid_selection'] and not row.get('error') and
               row['user_query']==inputs[row['query_id']]['user_query'] for row in rows):
        raise ValueError('Clean reuse requires complete valid responses and matching query text')
    return archive,memory,{'source':str(source),'reused_decisions':len(rows),
                           'source_client_calls':json.loads((source/'SUMMARY.json').read_text())['physical_requests'],
                           'note':'Historical counter measures client invocations; local parameter rejection is not verified HTTP traffic'}
