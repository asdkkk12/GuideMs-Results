"""Evaluate frozen model/partition JSON with one paper-formula policy.

No assignment completion, clustering, API calls or score-based reselection.
"""
import json
import math
import statistics
from itertools import combinations
from pathlib import Path

VERSION = 'paper-formulas-strict-model-v1'
KEYS = ['IFN', 'CHD', 'Instability', 'UCM', 'CMQ']
DIRECTIONS = {k: ('minimize' if k == 'IFN' else 'maximize') for k in KEYS}


def jaccard(a, b):
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 0.0


def cosine(a, b):
    a, b = set(a), set(b)
    return len(a & b) / math.sqrt(len(a) * len(b)) if a and b else 0.0


def pair_modularity(names, owners, similarity):
    within, across = [], []
    for a, b in combinations(names, 2):
        (within if owners[a] == owners[b] else across).append(similarity(a, b))
    intra = math.fsum(within) / len(within) if within else 0.0
    inter = math.fsum(across) / len(across) if across else 0.0
    return {'value': intra - inter, 'intra_mean': intra, 'inter_mean': inter,
            'intra_pair_count': len(within), 'inter_pair_count': len(across)}


def complete_owners(names, saved, k):
    owners, issues = {}, {}
    for name in names:
        candidates = sorted(set(saved.get(name, [])))
        if any(type(i) is not int or not 0 <= i < k for i in candidates):
            raise ValueError('Invalid cluster for ' + name)
        if len(candidates) != 1:
            issues[name] = {'reason': 'missing_owner' if not candidates else 'overlapping_or_ambiguous_owners',
                            'candidate_clusters': candidates}
        else:
            owners[name] = candidates[0]
    return owners, issues


def available(value, **detail):
    if not math.isfinite(value):
        raise ValueError('Non-finite metric')
    return {'value': value, 'status': 'computable_on_frozen_model', 'details': detail}


def unavailable(**reasons):
    return {'value': None, 'status': 'not_computable_without_extra_assumptions', 'reasons': reasons}


def evaluate(model, partition):
    k = partition['service_count']
    assert k > 0
    entities, ucs, ops = model['entities'], model['use_cases'], model['operations']
    eo, ei = complete_owners(entities, partition['owners']['entities'], k)
    uo, ui = complete_owners(ucs, partition['owners']['use_cases'], k)
    oo, oi = complete_owners(ops, partition['owners']['operations'], k)
    unknown_ops = [o for o, data in ops.items() if data['entities'] is None]
    unknown_ucs = [u for u, data in ucs.items() if data['entities'] is None]
    unknown_attrs = [e for e, data in entities.items() if data['attributes'] is None]
    result = {'case': model['case'], 'method': partition['method'],
              'run_id': partition['run_id'], 'seed': partition.get('seed'),
              'MS_Num': k, 'metrics': {}, 'provenance': partition['provenance'],
              'coverage': {'entity_ownership_issues': ei, 'use_case_ownership_issues': ui,
                           'operation_ownership_issues': oi, 'unknown_operation_access': unknown_ops,
                           'unknown_use_case_access': unknown_ucs, 'unknown_entity_attributes': unknown_attrs}}
    metrics = result['metrics']

    if ei or unknown_attrs:
        metrics['CMQ'] = unavailable(entity_ownership=ei, unknown_attributes=unknown_attrs)
    else:
        detail = pair_modularity(entities, eo,
                                 lambda a, b: jaccard(entities[a]['attributes'], entities[b]['attributes']))
        value = detail.pop('value')
        metrics['CMQ'] = available(value, **detail)

    if ui or unknown_ucs or model['unsupported_scenario_relations']:
        metrics['UCM'] = unavailable(use_case_ownership=ui, unknown_access=unknown_ucs,
                                     scenario_declarations=model['unsupported_scenario_relations'])
    else:
        relations = {frozenset(pair) for pair in model['scenario_relations']}
        def similarity(a, b):
            return (0.2 * bool(set(ucs[a]['actors']) & set(ucs[b]['actors']))
                    + 0.3 * (frozenset((a, b)) in relations)
                    + 0.5 * cosine(ucs[a]['entities'], ucs[b]['entities']))
        detail = pair_modularity(ucs, uo, similarity)
        value = detail.pop('value')
        metrics['UCM'] = available(value, **detail)

    if oi or unknown_ops:
        metrics['CHD'] = unavailable(operation_ownership=oi, unknown_access=unknown_ops)
    else:
        per_service = []
        for i in range(k):
            members = [o for o in ops if oo[o] == i]
            n = len(members)
            numerator = 2 * math.fsum(jaccard(ops[a]['entities'], ops[b]['entities'])
                                      for a, b in combinations(members, 2))
            per_service.append({'service': i, 'operation_count': n,
                                'ordered_distinct_pair_sum': numerator,
                                'denominator': n * n,
                                'CHD': numerator / (n * n) if n else 0.0})
        metrics['CHD'] = available(math.fsum(x['CHD'] for x in per_service) / k,
                                   services=per_service)

    if ei or ui or unknown_ucs:
        reasons = {'entity_ownership': ei, 'use_case_ownership': ui,
                   'unknown_use_case_access': unknown_ucs}
        metrics['IFN'] = unavailable(**reasons)
        metrics['Instability'] = unavailable(**reasons)
    else:
        required, provided = [set() for _ in range(k)], [set() for _ in range(k)]
        for e, data in entities.items():
            for target in data['references']:
                if eo[e] != eo[target]:
                    required[eo[e]].add(target)
                    provided[eo[target]].add(target)
        for u, data in ucs.items():
            for e in data['entities']:
                if uo[u] != eo[e]:
                    required[uo[u]].add(e)
                    provided[eo[e]].add(e)
        detail = []
        for i in range(k):
            p, r = provided[i], required[i]
            assert not (p & r)
            detail.append({'service': i, 'required': sorted(r), 'provided': sorted(p),
                           'IFN_count': len(p | r), 'isolated': not (p or r),
                           'Instability': len(p) / (len(p) + len(r)) if p or r else 1.0})
        metrics['IFN'] = available(sum(x['IFN_count'] for x in detail) / k,
                                   interface_semantics='distinct_remote_entity_interfaces', services=detail)
        metrics['Instability'] = available(math.fsum(x['Instability'] for x in detail) / k,
                                           interface_semantics='distinct_remote_entity_interfaces', services=detail)
    for key, value in metrics.items():
        x = value['value']
        if x is not None:
            assert x >= 0 if key == 'IFN' else (-1 <= x <= 1 if key in ['UCM', 'CMQ'] else 0 <= x <= 1)
    return result


def summarize(runs):
    first = runs[0]
    summary = {'case': first['case'], 'method': first['method'], 'run_count': len(runs),
               'MS_Num': {'mean': statistics.mean(r['MS_Num'] for r in runs),
                          'sample_std': statistics.stdev(r['MS_Num'] for r in runs) if len(runs) > 1 else None},
               'metrics': {}}
    for key in KEYS:
        values = [r['metrics'][key]['value'] for r in runs if r['metrics'][key]['value'] is not None]
        complete = len(values) == len(runs)
        summary['metrics'][key] = {
            'mean': statistics.mean(values) if complete else None,
            'sample_std': statistics.stdev(values) if complete and len(values) > 1 else None,
            'valid_runs': len(values), 'expected_runs': len(runs),
            'status': 'computable_on_frozen_model' if complete else 'incomplete_no_subset_averaging',
        }
    return summary


def run_bundle(bundle):
    bundle = Path(bundle)
    summaries, records, comparisons = [], [], []
    for file in sorted((bundle / 'inputs').glob('*/model.json')):
        model = json.loads(file.read_text())
        case = model['case']
        current = []
        for method in ['microminer', 'monoembed', 'servicecutter', 'unifyms']:
            runs = [evaluate(model, json.loads(p.read_text())) for p in sorted(
                (bundle / 'partitions' / case).glob(method + '-*.json'))]
            if not runs:
                raise ValueError('Missing method ' + case + '/' + method)
            records.extend(runs)
            row = summarize(runs)
            row['generation_inputs_identical'] = model['generation_inputs_identical']
            summaries.append(row)
            current.append(row)
        eligible = {key: all(row['metrics'][key]['mean'] is not None for row in current) for key in KEYS}
        comparison = {'case': case, 'four_method_metric_computable': eligible,
                      'generation_inputs_identical': model['generation_inputs_identical'],
                      'four_method_same_input_comparison_eligible': {
                          key: bool(ok and model['generation_inputs_identical']) for key, ok in eligible.items()},
                      'metric_ranks': {}, 'ED': None,
                      'ED_status': 'not_computable_incomplete_five_metric_vectors'}
        # Descriptive ranks only. No p-values from unequal replication counts.
        for key in KEYS:
            if eligible[key]:
                def better(a, b):
                    return a < b - 1e-12 if DIRECTIONS[key] == 'minimize' else a > b + 1e-12
                comparison['metric_ranks'][key] = {
                    row['method']: 1 + sum(better(other['metrics'][key]['mean'], row['metrics'][key]['mean'])
                                               for other in current) for row in current}
        if all(eligible.values()) and model['generation_inputs_identical']:
            bounds = {key: [min(row['metrics'][key]['mean'] for row in current),
                             max(row['metrics'][key]['mean'] for row in current)] for key in KEYS}
            distances = {}
            for row in current:
                loss = []
                for key, (low, high) in bounds.items():
                    value = row['metrics'][key]['mean']
                    loss.append(0 if low == high else ((value - low) / (high - low)
                                if DIRECTIONS[key] == 'minimize' else (high - value) / (high - low)))
                distances[row['method']] = math.sqrt(math.fsum(x*x for x in loss))
            comparison.update(ED=distances, ED_status='descriptive_equal_weight_minmax_distance_of_method_means',
                              ED_normalization_bounds=bounds)
        elif all(eligible.values()):
            comparison['ED_status'] = 'excluded_generation_input_hash_mismatch'
        comparisons.append(comparison)
    result = {'version': VERSION, 'scope': 'frozen_model_evaluation_not_runtime_measurement',
              'metric_directions': DIRECTIONS, 'summary': summaries,
              'comparisons': comparisons, 'runs': records}
    (bundle / 'results.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    return result


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--bundle', type=Path, default=Path(__file__).resolve().parent)
    run_bundle(parser.parse_args().bundle)
