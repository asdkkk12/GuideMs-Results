"""Audited four-source MicroWeaver rerun with an explicit new random seed.

Reuses verified feature graphs for existing cases to isolate seed changes.
Reexecutes each shared Java analyzer and verifies its model against the snapshot.
All outputs are new; historical runs and source files are read-only.
"""
import argparse
import concurrent.futures
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments/java-online-taxi'))
from compare_unified import KEYS, assignment, evaluate, java_check, read, sha, tool_partition, write

BASE = Path('/Volumes/PPLE/UnifyMS实验结果/工具对比实验')
SOURCES = ROOT.parent / 'UnifyMS代码'
CASES = {
    'spring': {'source': 'Spring-cloud-shop', 'bundle': 'Spring', 'extractor': 'spring_extract.py',
               'model': 'Spring.remodel', 'history': 'Spring', 'k': 8, 'upper': 150, 'seconds': 300,
               'features': 'experiments/spring', 'baseline': 'experiments/spring/unified-comparison'},
    'piggymetrics': {'source': 'PiggyMetrics', 'bundle': 'PiggyMetrics', 'extractor': 'piggy_metrics_extract.py',
                    'model': 'PiggyMetrics.remodel', 'history': 'PiggyMetrics', 'k': 4, 'upper': 35, 'seconds': 180,
                    'features': 'experiments/piggymetrics/runs/20261205-source',
                    'baseline': 'experiments/piggymetrics/runs/20261205-source/unified-comparison'},
    'light-reading': {'source': 'Light-Reading', 'bundle': 'light-reading', 'extractor': 'light_reading_extract.py',
                      'model': 'light-reading.remodel', 'history': 'LightReading', 'k': 4, 'upper': 50, 'seconds': 180},
    'java-online-taxi': {'source': 'java-online-taxi', 'bundle': 'java-online-taxi', 'extractor': 'java_taxi_extract.py',
                        'model': 'java-online-taxi.remodel', 'history': 'JavaOnlineTaxi', 'k': 4, 'upper': 50,
                        'seconds': 180, 'features': 'experiments/java-online-taxi',
                        'baseline': 'experiments/java-online-taxi/unified-comparison'},
}


def source_hashes(source):
    return {str(p.relative_to(source)): sha(p) for p in source.rglob('*.java')
            if '/src/main/java/' in str(p) and '/target/' not in str(p) and not p.name.startswith('._')}


def command(argv, log, env=None):
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('w') as stream:
        subprocess.run([str(a) for a in argv], cwd=ROOT, env=env, stdout=stream,
                        stderr=subprocess.STDOUT, check=True)


def prepare_case(run, name, cfg):
    case = run / name
    out = case / 'unified-comparison'
    if (case / 'prepared.json').exists():
        raise ValueError('Case already prepared; choose a new run directory: ' + name)
    (out / 'logs').mkdir(parents=True, exist_ok=True)
    source, bundle = SOURCES / cfg['source'], BASE / cfg['bundle']
    expected = {r['path']: r['sha256'] for r in read(bundle / 'input/source-manifest.json')['java_files']}
    actual = source_hashes(source)
    if actual != expected:
        raise ValueError('Requested source differs from the common experiment input: ' + name)
    original = bundle / 'protocol' / cfg['extractor']
    code = []
    for line in original.read_text().splitlines(keepends=True):
        code.append(line)
        if line.lstrip().startswith('for p in ') and line.rstrip().endswith(':'):
            indent = line[:len(line) - len(line.lstrip())]
            code.append(indent + " if p.name.startswith('._'):continue\n")
    extractor = case / cfg['extractor']
    extractor.write_text(''.join(code))
    env = {**os.environ, 'PYTHONPATH': '/tmp/microweaver-java-parser', 'PYTHONDONTWRITEBYTECODE': '1'}
    command([sys.executable, extractor, '--source', source, '--output', case / 'shared-input'],
            out / 'logs/common-analysis.log', env)
    fresh = read(case / 'shared-input/extraction.json')
    snapshot = read(bundle / 'unifyms/model-snapshot.json')
    if not (sha(case / 'shared-input' / cfg['model']) == fresh['model_sha256'] == snapshot['inputHash']):
        raise ValueError('Fresh shared model differs; historical partitions cannot be reused: ' + name)
    if {r['path']: r['sha256'] for r in read(case / 'shared-input/source-manifest.json')['java_files']} != actual:
        raise ValueError('Fresh analyzer source coverage mismatch: ' + name)
    if 'features' in cfg:
        previous = ROOT / cfg['features']
        graph_audit = read(previous / 'input-audit.json')
        if graph_audit['sourceFiles'] != actual:
            raise ValueError('Feature graph was not extracted from identical Java bytes: ' + name)
        for filename in ('class-info.json', 'input-audit.json'):
            shutil.copyfile(previous / filename, case / filename)
        feature_mode = 'reused SHA-256 verified feature graph; new training, no weight reuse'
    else:
        command([sys.executable, ROOT / 'experiments/spring/prepare.py', '--bundle', bundle,
                 '--source', source, '--case-dir', case], out / 'logs/prepare.log')
        feature_mode = 'fresh module-aware MicroWeaver JavaParser extraction'
    write(case / 'prepared.json', {'source': str(source), 'bundle': str(bundle),
          'sourceFiles': actual, 'featureMode': feature_mode, 'classInfoSha256': sha(case / 'class-info.json'),
          'sharedModelSha256': fresh['model_sha256'], 'originalExtractorSha256': sha(original),
          'executedExtractorSha256': sha(extractor), 'sourcePomSha256': {
              str(p.relative_to(source)): sha(p) for p in source.rglob('pom.xml') if '/target/' not in str(p)},
          'extractionPolicyChange': 'Ignore macOS ._* metadata only; no semantic changes'})
    print('PREPARED', name, len(actual), 'Java files', len(read(case / 'class-info.json')), 'classes', flush=True)


def train_case(run, name, cfg, seed, solver_seed):
    case, out = run / name, run / name / 'unified-comparison'
    if (out / 'run-manifest.json').exists():
        raise ValueError('Refusing to overwrite an existing training run: ' + name)
    argv = [sys.executable, '-u', ROOT / 'experiments/java-online-taxi/run_microweaver.py',
            '--class-info', case / 'class-info.json', '--app-name', name, '--services', cfg['k'],
            '--min-size', 5, '--max-size', cfg['upper'], '--time-limit', cfg['seconds'],
            '--output-dir', out, '--seed', seed, '--solver-seed', solver_seed]
    env = {**os.environ, 'PYTHONPATH': '/tmp/microweaver-clean-runtime',
           'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONHASHSEED': str(seed)}
    write(case / 'training-command.json', {'argv': [str(a) for a in argv],
          'environmentOverrides': {k: env[k] for k in ('PYTHONPATH', 'PYTHONDONTWRITEBYTECODE', 'PYTHONHASHSEED')}})
    print('TRAINING', name, 'seed', seed, 'solver seed', solver_seed, flush=True)
    command(argv, out / 'logs/microweaver.log', env)
    print('TRAINED', name, read(out / 'run-manifest.json')['solver_status'], flush=True)


def build_model(case, cfg):
    fresh = read(case / 'shared-input/extraction.json')
    snapshot = read(BASE / cfg['bundle'] / 'unifyms/model-snapshot.json')
    info = read(case / 'class-info.json')
    def owner(token, path=None):
        if token in info:
            return token
        candidates = [q for q in info if q.split('|')[-1] == token]
        if path:
            candidates = [q for q in candidates if info[q]['filePath'] == path]
        if len(candidates) != 1:
            raise ValueError('Ambiguous or missing source owner: ' + token)
        return candidates[0]
    entities = {}
    for row in fresh['entities']:
        name = row['entity']
        attrs = sorted({f['name'] for f in row['fields']})
        if attrs != sorted(snapshot['metricMetadata']['entityAttributeNames'][name]):
            raise ValueError('Attribute mismatch: ' + name)
        entities[name] = {'class': owner(row['java_class'], row['path']), 'attributes': attrs,
                          'source': row['path'], 'fields': row['fields']}
    operations = {}
    for row in fresh['operations']:
        if set(row['entities']) != set(snapshot['operationEntities'][row['id']]):
            raise ValueError('Operation access mismatch: ' + row['id'])
        operations[row['id']] = {'class': owner(row['java_method'].split('#')[0]),
            'entities': sorted(row['entities']), 'javaMethod': row['java_method'],
            'useCase': row['service'], 'source': row['path'], 'inherited': row.get('inherited', False)}
    use_cases = {uc: owner(cls) for cls, uc in fresh['services'].items()}
    if set(operations) != set(snapshot['operationEntities']):
        raise ValueError('Operation coverage mismatch')
    for uc, cls in use_cases.items():
        if set(snapshot['useCaseOperations'][uc]) != {n for n, r in operations.items() if r['class'] == cls}:
            raise ValueError('Functional realization mismatch: ' + uc)
    names = snapshot['entityNames']
    relations = [[names[str(i)], names[str(j)]] for i, row in enumerate(snapshot['entityRelationMatrix'])
                 for j, value in enumerate(row) if value and i != j]
    return {'entities': entities, 'operations': operations, 'useCases': use_cases,
            'entityRelations': relations, 'analysisPolicies': {k: v for k, v in fresh.items() if 'policy' in k}}


def evaluate_case(run, name, cfg):
    case, out = run / name, run / name / 'unified-comparison'
    prepared = read(case / 'prepared.json')
    if source_hashes(Path(prepared['source'])) != prepared['sourceFiles']:
        raise ValueError('Source bytes changed during the run')
    model = build_model(case, cfg)
    write(out / 'common-model.json', model)
    groups = read(out / 'partition.json')
    micro = assignment(groups)
    if set(micro) != set(read(case / 'class-info.json')):
        raise ValueError('Incomplete class partition')
    runs = {'MicroWeaver-seed43': evaluate(model, micro)}
    assignments = {'MicroWeaver-seed43': micro}
    excluded, provenance = {}, {}
    bundle = BASE / cfg['bundle']
    for folder, label in [('microminer', 'MicroMiner-adapter'), ('servicecutter', 'ServiceCutter-adapter'),
                          ('monoembed', 'MonoEmbed-API-variant')]:
        path = bundle / folder / 'decomposition.json'
        try:
            a = tool_partition(path, model)
            r = evaluate(model, a)
        except ValueError as error:
            excluded[label] = {'reason': str(error), 'path': str(path), 'sha256': sha(path)}
            continue
        assignments[label], runs[label] = a, r
        provenance[label] = {'path': str(path), 'sha256': sha(path)}
    histories = sorted((bundle / 'unifyms/experiment' / cfg['history'] / 'online-jev/guidance-jev').glob('run-jev-*.json'))
    if not histories:
        raise ValueError('No saved UnifyMS Full representatives found: ' + cfg['history'])
    for path in histories:
        saved = read(path)['representative']
        a = assignment({str(s['id']): [model['useCases'][u] for u in s['useCases']] +
                        [model['entities'][e]['class'] for e in s['entities']] for s in saved['services']})
        label = 'UnifyMS-Full/' + path.stem
        assignments[label], runs[label] = a, evaluate(model, a)
        provenance[label] = {'path': str(path), 'sha256': sha(path)}
    verification = {}
    for i, (label, result) in enumerate(runs.items()):
        check = out / 'verification' / str(i)
        check.mkdir(parents=True, exist_ok=True)
        verification[label] = java_check(out / 'common-model.json', assignments[label], result, check, SOURCES)
    manifest = read(out / 'run-manifest.json')
    manifest['checkpoint_sha256'] = sha(Path(manifest['checkpoint']))
    write(out / 'run-manifest.json', manifest)
    baseline = None
    if 'baseline' in cfg:
        old = ROOT / cfg['baseline']
        old_groups = read(old / 'partition.json')
        previous = read(old / 'metrics.json')['runs']['MicroWeaver-smoke']
        selected_classes = set(model['useCases'].values()) | {r['class'] for r in model['entities'].values()}
        project = lambda g: {frozenset(set(cs) & selected_classes) for cs in g.values() if set(cs) & selected_classes}
        old_manifest = read(old / 'run-manifest.json')
        old_app = old_manifest.get('app', name)
        same_encoder_input = read(old / 'work/data/inputs' / old_app / 'data.json') == read(out / 'work/data/inputs' / name / 'data.json')
        if not same_encoder_input:
            raise ValueError('Feature input changed; cannot attribute differences only to seed configuration')
        baseline = {'path': str(old), 'previousManifest': read(old / 'run-manifest.json'),
            'previousMetrics': {k: previous[k] for k in KEYS},
            'delta': {k: runs['MicroWeaver-seed43'][k] - previous[k] for k in KEYS},
            'sameEncoderInput': same_encoder_input,
            'sameSelectedElementGroupsIgnoringLabels': project(old_groups) == project(groups),
            'sameGroupsIgnoringLabels': {frozenset(c) for c in old_groups.values()} == {frozenset(c) for c in groups.values()}}
    write(out / 'metrics.json', {'subject': cfg['source'], 'status': 'smoke-success',
          'formulaVersion': 'pdf-20261126-eq4-8-isolated-one', 'counts': {
              'javaFiles': len(prepared['sourceFiles']), 'classes': len(micro), 'useCases': len(model['useCases']),
              'operations': len(model['operations']), 'entities': len(model['entities'])},
          'runManifest': manifest, 'runs': runs, 'verification': verification, 'excluded': excluded,
          'historicalProvenance': provenance, 'seed42Comparison': baseline, 'sourceAudit': prepared})
    write(out / 'input-audit.json', prepared)
    print('EVALUATED', name, {k: runs['MicroWeaver-seed43'][k] for k in KEYS}, flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage', choices=['prepare', 'train', 'evaluate'])
    p.add_argument('--run-dir', type=Path, default=ROOT / 'experiments/seed43-20261205')
    p.add_argument('--seed', type=int, default=43)
    p.add_argument('--solver-seed', type=int, default=43)
    p.add_argument('--jobs', type=int, default=2)
    p.add_argument('--cases', nargs='+', choices=list(CASES), default=list(CASES))
    args = p.parse_args()
    if args.seed != 43:
        raise ValueError('This batch labels its outputs seed43; create a separate protocol for another seed')
    run = args.run_dir.resolve()
    run.mkdir(parents=True, exist_ok=True)
    if args.stage == 'prepare':
        for name in args.cases:
            prepare_case(run, name, CASES[name])
    elif args.stage == 'train':
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = {pool.submit(train_case, run, n, CASES[n], args.seed, args.solver_seed): n for n in args.cases}
            errors = []
            for future in concurrent.futures.as_completed(futures):
                try:
                    future.result()
                except Exception as error:
                    errors.append((futures[future], str(error)))
                    print('FAILED', futures[future], str(error), flush=True)
            if errors:
                raise RuntimeError(errors)
    else:
        for name in args.cases:
            evaluate_case(run, name, CASES[name])


if __name__ == '__main__':
    main()
