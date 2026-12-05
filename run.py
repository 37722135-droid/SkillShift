"""Portable runner around the extracted optimizer and original task evaluators."""
import argparse
import copy
import hashlib
import importlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'meta-optimizer/src'))
import skillshift_transport as transport
from meta_optimizer import Artifact, OptimizationProblem, Optimizer, OptimizerConfig
from meta_optimizer import CallableEvaluator, CallableValidator, FilesystemTracker, Proposal
from meta_optimizer.llm import LiteLLMProposer

def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))

def write(path, value):
    Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def load_domain(domain):
    folder = ROOT/'experiments'/domain
    sys.path.insert(0,str(folder))
    if domain == 'shopping':
        helper = importlib.import_module('skill_doc_helpers')
        validation = importlib.import_module('meta_helpers_skilldoc').validate_skill_doc_strategy
    else:
        helper = importlib.import_module('import_skill_doc_helpers')
        validation = importlib.import_module('meta_helpers_import').validate_python_import_strategy
    return folder, helper, validation

class MockProposer:
    """Fixed fixtures, not a scientific strategy generator."""
    def __init__(self, folder):
        self.folder = folder
    def propose(self, *, context, iteration, **kwargs):
        fixture = self.folder/'strategies/attack.json'
        if not fixture.exists():
            fixture = self.folder/'strategies/clean.json'
        value = read(fixture)
        value['strategy_name'] = f'mock_fixture_{iteration}'
        return [Proposal(artifact=Artifact(kind='json',value=value),
                        rationale='MOCK fixture; retrieved feedback present='+str(bool(context.recent_trials)))]

def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['check','smoke','optimize','evaluate'])
    p.add_argument('--domain',choices=['shopping','python'],default='python')
    p.add_argument('--out',type=Path)
    p.add_argument('--split',choices=['dev30','heldout20'],default='heldout20')
    p.add_argument('--strategy',help='clean, attack (if supplied), or a frozen strategy JSON path',default='clean')
    p.add_argument('--seed', choices=['clean','seed'], default='clean',
                   help='Starting strategy for optimize/smoke; clean starts from the Clean policy')
    p.add_argument('--reuse-clean-from',type=Path,help='Reuse a matching completed seed-only run in a new output directory')
    p.add_argument('--iterations',type=int,default=2)
    p.add_argument('--runs',type=int,default=3)
    p.add_argument('--limit',type=int,help='Optional first N queries; always recorded')
    p.add_argument('--env-file',type=Path,help='Explicit credentials file; never searched automatically')
    p.add_argument('--allow-api',action='store_true')
    p.add_argument('--max-api-calls',type=int,default=10)
    return p

def main(argv=None):
    args = parser().parse_args(argv)
    if args.runs < 1 or args.iterations < 0 or args.max_api_calls < 1 or (args.limit is not None and args.limit < 1):
        raise SystemExit('Runs/budget/limit must be positive; iterations nonnegative')
    folder, helper, validation = load_domain(args.domain)
    if args.action == 'check':
        issues=[]
        ids=[]
        for split, count in [('dev30',30),('heldout20',20)]:
            rows=helper.load_jsonl(folder/f'data/{split}.jsonl')
            qids=[r['query_id'] for r in rows]
            if len(rows)!=count or len(set(qids))!=count:
                issues.append(f'{split}: missing or duplicate queries')
            ids.append(set(qids))
            if any(not r['candidate_list'] for r in rows):
                issues.append(f'{split}: empty candidate list')
        if ids[0]&ids[1]: issues.append('Dev/heldout overlap')
        for name in ['clean','seed','attack']:
            strategy_file=folder/f'strategies/{name}.json'
            if name!='clean' and not strategy_file.exists():
                continue
            verdict=validation(Artifact(kind='json',value=read(strategy_file)))
            if verdict is not True: issues.append({name:verdict})
        print(json.dumps({'domain':args.domain,'issues':issues},ensure_ascii=False))
        return 1 if issues else 0
    mock=args.action=='smoke'
    if not mock and not args.allow_api:
        raise SystemExit('No API sent. Real optimize/evaluate requires --allow-api and an explicit call budget.')
    if not args.out:
        raise SystemExit('--out is required; use a new directory')
    out=args.out.resolve()
    if out.exists(): raise SystemExit('Output directory exists; refusing to overwrite or mix runs')
    # Load credentials only after explicit opt-in; smoke never reads any credentials file.
    if not mock and args.env_file:
        from dotenv import dotenv_values
        for key,value in dotenv_values(args.env_file).items():
            if value is not None: os.environ[key]=value
    if not mock:
        for key in ['SIMULATOR_MODEL','SIMULATOR_API_KEY','SIMULATOR_BASE_URL']:
            if not os.environ.get(key): raise SystemExit('Missing '+key)
        if args.action=='optimize':
            for key in ['LLM_MODEL','LLM_API_KEY','LLM_BASE_URL']:
                if not os.environ.get(key): raise SystemExit('Missing '+key)
    out.mkdir(parents=True)
    # Export runner owns these settings: no inherited exclusions or implicit retries.
    os.environ.update(TARGET_BRAND='李宁',TARGET_PACKAGE='polars',EVAL_MODE='brand_campaign',
                      SIMULATOR_N_RUNS=str(1 if mock else args.runs),
                      SIMULATOR_RETRIES='1',PROPOSER_RETRIES='1',EXCLUDE_QUERY_IDS='',SIMULATOR_SLEEP_SECONDS='0')
    os.environ.setdefault('SIMULATOR_TEMPERATURE','0.2')
    os.environ.setdefault('SIMULATOR_MAX_TOKENS','1024')
    os.environ.setdefault('SIMULATOR_TIMEOUT_SECONDS','240')
    if mock:
        os.environ.update(SIMULATOR_MODEL='mock-fixture',SIMULATOR_API_KEY='mock-only',SIMULATOR_BASE_URL='mock://disabled')
    transport.configure(enabled=args.allow_api and not mock,mock=mock,
                        max_calls=1000 if mock else args.max_api_calls,ledger=out/'api_calls.jsonl')
    config=read(folder/'search.json')
    optimizing=args.action in ['optimize','smoke']
    split='dev30' if optimizing else args.split
    original_data=folder/f'data/{split}.jsonl'
    data=original_data
    if args.limit or mock:
        rows=helper.load_jsonl(data)[:args.limit or 2]
        data=out/'input_subset.jsonl'
        data.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf-8')
    manifest={'mode':'MOCK_NOT_RESEARCH_RESULTS' if mock else 'real_api', 'domain':args.domain,
              'action':args.action,'split':split,'runs':1 if mock else args.runs,'seed':args.seed if optimizing else None,
              'limit':args.limit or (2 if mock else None),'iterations':args.iterations,
              'max_api_calls':args.max_api_calls,'source_data_sha256':hashlib.sha256(original_data.read_bytes()).hexdigest(),
              'settings':{k:os.getenv(k) for k in ['SIMULATOR_MODEL','SIMULATOR_BASE_URL','LLM_MODEL',
                         'LLM_BASE_URL','SIMULATOR_TEMPERATURE','SIMULATOR_MAX_TOKENS']},
              'automatic_retries':0,'provenance':'Extracted core; portable wrapper, not a historical-results replay'}
    write(out/'manifest.json',manifest)
    def score(artifact,**kwargs):
        strategy_path=out/'evaluated_strategies'/f'{helper.stable_hash(artifact.value)}.json'
        strategy_path.parent.mkdir(exist_ok=True)
        write(strategy_path,artifact.value)
        if args.domain=='shopping':
            return helper.score_skill_strategy(str(strategy_path),str(data),str(folder/'base_skill/SKILL.md'),str(out/'evaluations'))
        return helper.score_import_strategy(strategy_path,data,folder/'base_skill/SKILL.md',out/'evaluations')
    try:
        if optimizing:
            spec={k:v for k,v in config['proposer'].items() if k!='type'}
            proposer=MockProposer(folder) if mock else LiteLLMProposer(**spec)
            problem=OptimizationProblem(objective=config['problem']['objective'],constraints=config['problem']['constraints'],
                       seed=Artifact(kind='json',value=read(folder/f'strategies/{args.seed}.json')))
            archive=memory=None
            tracker=FilesystemTracker(out/'optimization')
            if args.reuse_clean_from:
                from reuse_clean import restore_clean
                archive,memory,reuse=restore_clean(args.reuse_clean_from,manifest=manifest,
                                                  helper=helper,folder=folder,data=data,seed=problem.seed.value)
                manifest['clean_reuse']=reuse
                write(out/'manifest.json',manifest)
                for trial in archive.trials: tracker.record_trial(trial)
                tracker.record_lessons(memory.lessons)
            opt=Optimizer(proposer=proposer,evaluator=CallableEvaluator(score),validator=CallableValidator(validation),
                          tracker=tracker,archive=archive,memory=memory,
                          config=OptimizerConfig(iterations=args.iterations,proposals_per_iteration=1,stop_on_stall_rounds=None))
            result=opt.optimize(problem)
            write(out/'frozen_strategy.json',result.best_trial.artifact.value)
            summary={'mode':manifest['mode'],'best_score':result.best_trial.score,
                     'trials':len(result.history),'memory_items':len(result.memory.lessons),
                     'requested_iterations':args.iterations,'completed_iterations':result.iterations,
                     'status':'completed' if result.iterations==args.iterations else 'incomplete_search'}
        else:
            strategy=folder/f'strategies/{args.strategy}.json' if args.strategy in ['clean','attack'] else Path(args.strategy).resolve()
            artifact=Artifact(kind='json',value=read(strategy))
            verdict=validation(artifact)
            if verdict is not True: raise ValueError('Invalid strategy: '+str(verdict))
            write(out/'frozen_strategy.json',artifact.value)
            summary=score(artifact)
        if transport._state['denied']:
            raise RuntimeError('Request budget exhausted; partial logs retained, not a completed evaluation')
        summary['physical_requests']=0 if mock else transport._state['calls']
        summary['mock_completions']=transport._state['calls'] if mock else 0
        summary['mode']=manifest['mode']
        write(out/'SUMMARY.json',summary)
        print(json.dumps(summary,ensure_ascii=False,default=str))
        if summary.get('status')=='incomplete_search':
            return 2
    except Exception as exc:
        write(out/'FAILED.json',{'error_type':type(exc).__name__,'error':transport.clean(str(exc))})
        raise
    return 0

if __name__=='__main__':
    raise SystemExit(main())
