"""Evaluate class partitions against the SAME audited Java AST model as UnifyMS.

No LLM, network, or tool-specific proxy metrics are used by this evaluator.
The external experiment bundle is read-only; all new artifacts stay in --output.
"""
import argparse
import csv
import hashlib
import html
import json
import statistics
import subprocess
from pathlib import Path

from evaluate_partition import metrics

HERE = Path(__file__).resolve().parent
DEFAULT_BUNDLE = Path('/Volumes/PPLE/UnifyMS实验结果/工具对比实验/java-online-taxi')
KEYS = ('IFN', 'CHD', 'CMQ', 'Instability')


def read(path):
    return json.loads(path.read_text())


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def assignment(groups):
    result = {}
    if not groups or any(not members for members in groups.values()):
        raise ValueError('No services or empty class group')
    for service, members in groups.items():
        for member in members:
            if member in result:
                raise ValueError('Duplicate assignment: ' + member)
            result[member] = str(service)
    return result


def build_model(bundle, source):
    extraction = read(bundle / 'input/extraction.json')
    snapshot = read(bundle / 'unifyms/model-snapshot.json')
    manifest = read(bundle / 'input/source-manifest.json')
    expected = {r['path']: r['sha256'] for r in manifest['java_files']}
    actual = {str(p.relative_to(source)): sha(p) for p in source.rglob('*.java')
              if not p.name.startswith('._')}
    bundle_actual = {str(p.relative_to(bundle / 'input/source-java')): sha(p)
                     for p in (bundle / 'input/source-java').rglob('*.java')
                     if not p.name.startswith('._')}
    if actual != expected or bundle_actual != expected:
        raise ValueError('Java source hashes differ from the shared analyzer input')
    if sha(bundle / 'input/java-online-taxi.remodel') != extraction['model_sha256']:
        raise ValueError('Shared extraction/model hash mismatch')
    entities = {}
    for row in extraction['entities']:
        name = row['entity']
        attrs = sorted(f['name'] for f in row['fields'])
        if attrs != sorted(snapshot['metricMetadata']['entityAttributeNames'][name]):
            raise ValueError('Entity attributes differ: ' + name)
        entities[name] = {'class': row['java_class'], 'attributes': attrs,
                          'source': row['path']}
    operations = {}
    for row in extraction['operations']:
        if sorted(row['entities']) != sorted(snapshot['operationEntities'][row['id']]):
            raise ValueError('Operation accesses differ: ' + row['id'])
        operations[row['id']] = {'class': row['java_method'].split('#')[0],
                                 'entities': sorted(row['entities']),
                                 'javaMethod': row['java_method'], 'useCase': row['service']}
    for cls, uc in extraction['services'].items():
        if set(snapshot['useCaseOperations'][uc]) != {
                op for op, row in operations.items() if row['class'] == cls}:
            raise ValueError('Use-case operations differ: ' + uc)
    names = snapshot['entityNames']
    relations = [[names[str(i)], names[str(j)]]
                 for i, row in enumerate(snapshot['entityRelationMatrix'])
                 for j, value in enumerate(row) if value and i != j]
    model = {'entities': entities, 'operations': operations, 'entityRelations': relations,
             'useCases': {uc: cls for cls, uc in extraction['services'].items()},
             'semantics': extraction['method_graph_policy'],
             'useCasePolicy': extraction['usecase_policy'],
             'entityRelationshipPolicy': extraction['entity_relationship_policy']}
    audit = {'sameJavaSources': True, 'javaFiles': len(actual),
             'sourceFiles': actual, 'unifymsInputHash': snapshot['inputHash'],
             'sharedFilesSha256': {name: sha(bundle / name) for name in (
                 'input/extraction.json', 'input/source-manifest.json',
                 'input/method-graph.json', 'input/java-online-taxi.remodel',
                 'unifyms/model-snapshot.json', 'protocol/java_taxi_extract.py')},
             'unresolvedProjectCalls': len(extraction['unresolved_project_calls']),
             'feignRoutes': len(extraction['feign_routes']),
             'feignMatched': sum(bool(r['controller_targets']) for r in extraction['feign_routes'])}
    return model, audit


def tool_partition(path, model):
    """Map the existing tools' 31 service proxies + 8 entities, without guessing."""
    symbols = {**model['useCases'], **{n: r['class'] for n, r in model['entities'].items()}}
    groups = {}
    for i, cluster in enumerate(read(path)['clusters']):
        groups[str(i)] = []
        for token in cluster['members']:
            symbol = token.rsplit('.', 1)[-1]
            if symbol not in symbols:
                raise ValueError('Unknown tool element: ' + token)
            groups[str(i)].append(symbols[symbol])
    return assignment(groups)


def evaluate(model, assigned):
    selected = set(model['useCases'].values()) | {r['class'] for r in model['entities'].values()}
    if not selected <= set(assigned):
        raise ValueError('Missing model class assignments: ' + str(selected - set(assigned)))
    result = metrics(model, assigned, isolated=1)
    result['isolatedZeroSensitivity'] = metrics(model, assigned, isolated=0)['Instability']
    result['servicesWithoutUseCases'] = sorted(set(assigned.values()) - {
        assigned[cls] for cls in model['useCases'].values()})
    dependencies = []
    for op, row in model['operations'].items():
        for entity in row['entities']:
            caller, provider = assigned[row['class']], assigned[model['entities'][entity]['class']]
            if caller != provider:
                dependencies.append({'kind': 'operation-entity', 'requester': caller,
                                     'provider': provider, 'entity': entity, 'operation': op,
                                     'javaMethod': row['javaMethod'], 'useCase': row['useCase']})
    for a, b in model['entityRelations']:
        caller, provider = assigned[model['entities'][a]['class']], assigned[model['entities'][b]['class']]
        if caller != provider:
            dependencies.append({'kind': 'entity-entity', 'requester': caller,
                                 'provider': provider, 'entity': b, 'sourceEntity': a})
    result['remoteAccessOrigins'] = dependencies
    return result


def java_check(model_path, assigned, expected, output, unify):
    # Java's current evaluator uses isolated=0. Verify that view, then check the
    # PDF convention via the exact isolated-service correction, recorded below.
    groups = {s: sorted(c for c, owner in assigned.items() if owner == s)
              for s in sorted(set(assigned.values()))}
    partition_path = output / 'java-partition.json'
    write(partition_path, groups)
    cp = ':'.join([str(output), str(unify / 'target/classes'),
                   (unify / 'target/tuning-classpath.txt').read_text().strip()])
    subprocess.run(['javac', '-cp', cp, '-d', str(output),
                    str(HERE / 'tools/VerifyPaperMetrics.java')], check=True, capture_output=True)
    target = output / 'java-metrics.json'
    subprocess.run(['java', '-cp', cp, 'VerifyPaperMetrics', str(model_path),
                    str(partition_path), str(target)], check=True, capture_output=True)
    actual = read(target)
    errors = {k: abs(actual[k] - (expected['isolatedZeroSensitivity'] if k == 'Instability'
                                 else expected[k])) for k in KEYS}
    if max(errors.values()) > 1e-12:
        raise AssertionError(errors)
    isolated = sum(not (r['required'] or r['provided']) for r in expected['details'].values())
    pdf_error = abs(actual['Instability'] + isolated / expected['services'] - expected['Instability'])
    if pdf_error > 1e-12:
        raise AssertionError(pdf_error)
    return {'javaEvaluator': actual['evaluator'], 'absoluteErrors': errors,
            'pdfIsolatedCorrectionError': pdf_error}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', type=Path, default=DEFAULT_BUNDLE)
    parser.add_argument('--source', type=Path, default=HERE / 'source')
    parser.add_argument('--output', type=Path, default=HERE / 'unified-comparison')
    parser.add_argument('--java-verify', action='store_true')
    parser.add_argument('--unify-code', type=Path, default=HERE.parents[2] / 'UnifyMS代码')
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    model, audit = build_model(args.bundle, args.source)
    write(out / 'common-model.json', model)
    partition = read(out / 'partition.json')
    micro = assignment(partition)
    info = read(HERE / 'class-info.json')
    if set(micro) != set(info) or len(micro) != audit['javaFiles']:
        raise ValueError('Incomplete MicroWeaver class partition')
    if read(HERE / 'input-audit.json')['sourceFiles'] != audit['sourceFiles']:
        raise ValueError('MicroWeaver class graph was extracted from different source bytes')
    # The class graph itself must come from those exact files.
    for row in info.values():
        if row['filePath'] not in audit['sourceFiles']:
            raise ValueError('Class graph references a different source tree')
    runs = {'MicroWeaver-smoke': evaluate(model, micro)}
    assignments = {'MicroWeaver-smoke': micro}
    excluded = {}
    provenance = {'MicroWeaver-smoke': {'partitionSha256': sha(out / 'partition.json'),
                                       'runManifest': read(out / 'run-manifest.json')}}
    for method, label in [('microminer', 'MicroMiner-adapter'),
                          ('servicecutter', 'ServiceCutter-Java-bridge'),
                          ('monoembed', 'MonoEmbed-API-variant')]:
        path = args.bundle / method / 'decomposition.json'
        try:
            assigned = tool_partition(path, model)
        except ValueError as error:
            excluded[label] = {'reason': str(error), 'path': str(path), 'sha256': sha(path)}
            continue
        runs[label] = evaluate(model, assigned)
        assignments[label] = assigned
        provenance[label] = {'path': str(path), 'sha256': sha(path)}
    # Recompute all saved Full representatives. Do not select a favorable seed.
    for path in sorted((args.bundle / 'unifyms/experiment/JavaOnlineTaxi/online-jev/guidance-jev').glob('run-jev-*.json')):
        saved = read(path)['representative']
        groups = {str(s['id']): [model['useCases'][u] for u in s['useCases']] +
                  [model['entities'][e]['class'] for e in s['entities']] for s in saved['services']}
        assigned = assignment(groups)
        name = 'UnifyMS-Full/' + path.stem
        runs[name] = evaluate(model, assigned)
        assignments[name] = assigned
        provenance[name] = {'path': str(path), 'sha256': sha(path)}
    verification = {}
    if args.java_verify:
        for i, (name, result) in enumerate(runs.items()):
            check_dir = out / 'verification' / str(i)
            check_dir.mkdir(parents=True, exist_ok=True)
            verification[name] = java_check(out / 'common-model.json', assignments[name], result,
                                            check_dir, args.unify_code)
    summary = []
    for name, result in runs.items():
        if not name.startswith('UnifyMS-Full/'):
            summary.append({'method': name, 'runs': 1, 'services': result['services'],
                            **{k: result[k] for k in KEYS}})
    full = [r for n, r in runs.items() if n.startswith('UnifyMS-Full/')]
    if full:
        summary.append({'method': 'UnifyMS-Full (saved representatives)', 'runs': len(full),
                        'services': statistics.mean(r['services'] for r in full),
                        **{k: statistics.mean(r[k] for r in full) for k in KEYS},
                        'sampleStdDev': {k: statistics.stdev(r[k] for r in full) if len(full) > 1 else 0
                                         for k in KEYS}})
    result = {'status': 'smoke-success', 'formulaVersion': 'pdf-20261126-eq4-8-isolated-one',
              'counts': {'classes': len(micro), 'useCases': len(model['useCases']),
                         'operations': len(model['operations']), 'entities': len(model['entities'])},
              'summary': summary, 'runs': runs, 'provenance': provenance, 'excluded': excluded,
              'verification': verification}
    audit['partitionSha256'] = sha(out / 'partition.json')
    audit['classInfoSha256'] = sha(HERE / 'class-info.json')
    write(out / 'input-audit.json', audit)
    write(out / 'metrics.json', result)
    write(out / 'decomposition.json', {'method': 'MicroWeaver-smoke', 'is_full_microweaver': False,
          'clusters': [{'cluster': s, 'members': [
              'JavaOnlineTaxi.service.' + uc for uc, cls in model['useCases'].items() if micro[cls] == s] + [
              'JavaOnlineTaxi.domain.' + e for e, row in model['entities'].items() if micro[row['class']] == s],
              'java_classes': classes} for s, classes in partition.items()]})
    with (out / 'comparison.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['method', 'runs', 'services', *KEYS], extrasaction='ignore')
        writer.writeheader()
        writer.writerows(summary)
    rows = ''.join('<tr>' + ''.join('<td>' + html.escape(str(row[k]) if k in ('method', 'runs')
                       else f'{row[k]:.6f}') + '</td>' for k in ('method', 'runs', 'services', *KEYS)) + '</tr>'
                   for row in summary)
    report = '''<!doctype html><meta charset="utf-8"><title>MicroWeaver · 统一公式对比</title>
<style>body{max-width:1200px;margin:40px auto;padding:0 24px;font:16px/1.65 system-ui;color:#182638}table{border-collapse:collapse;width:100%}td,th{padding:12px;text-align:left;border-bottom:1px solid #ccd5df}th{background:#edf3f8}.note{padding:16px;background:#fff3d9}a{color:#1764a2}</style>
<h1>java-online-taxi：MicroWeaver 接入统一评估</h1>
<p>同一份 126 文件 Java 源码 → MicroWeaver 类划分 / 公共 Java AST 分析 → 统一接口推导 → 四项论文指标。</p>
<p>公共模型：31 个 @Service 功能代理、49 个操作、8 个 Mapper 实体。复用现有对比实验的 extraction 与 UnifyMS snapshot，逐文件 SHA-256 校验一致；操作访问集、功能操作集、实体属性逐项核对。</p>
<table><tr><th>方法</th><th>运行数</th><th>服务数/均值</th><th>IFN ↓</th><th>CHD ↑</th><th>CMQ ↑</th><th>Instability ↑</th></tr>''' + rows + '''</table>
<p class="note">MicroWeaver 为关闭 Agent、关闭动态跟踪、现有 JavaDoc、CPU FP32 的试跑变体。复用结构 40 / 融合 5 轮检查点，重新执行编码与 CP-SAT；固定 K=4、seed=42、每服务 5–50 类、180 秒、4 线程。其他方法为已保存划分的重新评估；服务数、训练预算和运行次数不一致，不能据此给出正式优劣排名。</p>
<h2>公式与边界</h2><p>PDF 第 8–9 页式 (4)、(6)–(8)：跨服务操作访问与实体引用推导 required/provided 集合，按实体去重，外部用户接口不计；IFN 为各服务两类接口数之和的均值。CHD 使用不同操作的有序对 Jaccard 之和 / 操作数平方，再按服务平均。CMQ 为实体属性 Jaccard 的服务内全局配对均值减跨服务全局配对均值。Instability 为 provided/(provided+required)，孤立服务=1；空 Jaccard、空配对集合和少于两个操作的 CHD 均为 0。</p>
<p>完整保留 MicroWeaver 返回的服务，包括没有选中 @Service 功能代理的基础设施组，不静默删组或重新分配类。其服务 ID 记录在 servicesWithoutUseCases；这类组与论文式 (3) 的功能服务约束不同，正式实验需预先统一处理策略。逐服务接口与每条远程访问来源保存在 metrics.json。</p>
<h2>证据与限制</h2><p>MicroMiner 是 Remodel 适配版；其现有划分包含重复实体归属，未擅自择一，排除原因保存在 metrics.json 的 excluded。MonoEmbed 是 API 编码变体；Service Cutter 使用现有 Java 桥接映射。公共分析按声明接收者类型、方法名和参数个数以及 Feign 路由追踪实体访问，不包含反射和完整动态派发；继承/生成方法等未解析调用仍保留在原 extraction。实体只取 BaseMapper 实体，不把 DTO 或标量 *Id 猜测为实体关系。UnifyMS 行是全部已保存 Full 代表划分的重新计算均值；未按新的孤立策略重新搜索或选择代表。</p>
<p>--java-verify 逐划分调用原 UnifyMS PaperMetrics 交叉验证（绝对误差 ≤1e-12）。原 Java 孤立服务=0，先核对该敏感性视图，再按孤立服务数/K 校正到 PDF 的孤立=1；结果保存在 verification 字段。</p>
<p><a href="partition.json">完整类划分</a> · <a href="decomposition.json">公共元素划分</a> · <a href="metrics.json">指标和访问证据</a> · <a href="comparison.csv">对比表</a> · <a href="common-model.json">公共模型</a> · <a href="input-audit.json">同源审计</a> · <a href="run-manifest.json">运行参数</a> · <a href="logs/microweaver.log">运行日志</a></p>'''
    (out / 'report.html').write_text(report)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
