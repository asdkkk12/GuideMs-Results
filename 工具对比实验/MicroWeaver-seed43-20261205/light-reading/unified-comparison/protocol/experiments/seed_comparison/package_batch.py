"""Render and hash-freeze the four-case seed43 experiment, without publication."""
import argparse
import csv
import html
import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run_batch import CASES, KEYS, ROOT, read, sha, write

STYLE = '<style>body{max-width:1300px;margin:40px auto;padding:0 24px;font:16px/1.7 system-ui;color:#182638}table{border-collapse:collapse;width:100%;margin:20px 0}td,th{padding:10px;text-align:left;border-bottom:1px solid #ccd5df}th{background:#edf3f8}.note{padding:16px;background:#fff3d9}a{color:#1764a2}code{background:#edf3f8}</style>'


def table(rows, fields, labels=None):
    def cell(v):
        return html.escape(f'{v:.6f}' if isinstance(v, float) else str(v))
    return '<table><tr>' + ''.join('<th>' + html.escape(x) + '</th>' for x in (labels or fields)) + '</tr>' + ''.join(
        '<tr>' + ''.join('<td>' + cell(row.get(key, '')) + '</td>' for key in fields) + '</tr>' for row in rows) + '</table>'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run-dir', type=Path, default=ROOT / 'experiments/seed43-20261205')
    args = p.parse_args()
    run = args.run_dir.resolve()
    aggregate, changes = [], []
    pdf = ROOT.parent / 'UnifyMS_最新完整修改版_20261126.pdf'
    specification = {'path': str(pdf), 'sha256': sha(pdf), 'pages': [8, 9], 'equations': ['4', '6', '7', '8']}
    for name, cfg in CASES.items():
        case, out = run / name, run / name / 'unified-comparison'
        result = read(out / 'metrics.json')
        manifest = result['runManifest']
        if manifest['seed'] != 43 or manifest['solver_random_seed'] != 43 or manifest['reused_weights']:
            raise ValueError('Unexpected seed or weight reuse: ' + name)
        if not result['verification'] or max(max(v['absoluteErrors'].values()) for v in result['verification'].values()) > 1e-12:
            raise ValueError('Incomplete verification: ' + name)
        primary = result['runs']['MicroWeaver-seed43']
        model = read(out / 'common-model.json')
        groups = read(out / 'partition.json')
        baseline = result['seed42Comparison']
        if baseline:
            old = Path(baseline['path'])
            old_app = baseline['previousManifest'].get('app', name)
            same_input = read(old / 'work/data/inputs' / old_app / 'data.json') == read(out / 'work/data/inputs' / name / 'data.json')
            if not same_input:
                raise ValueError('Seed comparison changed encoder input: ' + name)
            selected = set(model['useCases'].values()) | {r['class'] for r in model['entities'].values()}
            project = lambda g: {frozenset(set(cs) & selected) for cs in g.values() if set(cs) & selected}
            baseline.update(sameEncoderInput=True,
                sameSelectedElementGroupsIgnoringLabels=project(read(old / 'partition.json')) == project(groups),
                sameCheckpointHash=baseline['previousManifest'].get('checkpoint_sha256') == manifest['checkpoint_sha256'])
        details = []
        for s, classes in groups.items():
            row = primary['details'][s]
            details.append({'service': s, 'classes': len(classes),
                'functionalProxies': sum(cls in classes for cls in model['useCases'].values()),
                'operations': row['operations'], 'P': len(row['provided']), 'R': len(row['required']),
                'isolated': not (row['provided'] or row['required']), 'Instability': row['Instability']})
        audit = {'primaryPdfScore': primary['Instability'],
                 'isolatedZeroSensitivity': primary['isolatedZeroSensitivity'],
                 'services': details, 'policy': 'All groups retained; no post-hoc deletion or reassignment.'}
        write(out / 'instability-audit.json', audit)
        feature_folder = ROOT / cfg['features'] if 'features' in cfg else case
        feature_audit = read(feature_folder / 'input-audit.json')
        static_log = feature_folder / 'unified-comparison/logs/static-analysis.log'
        if not static_log.exists():
            static_log = feature_folder / 'logs/static-analysis.log'
        errors = feature_audit.get('staticAnalysisErrors')
        if static_log.exists():
            match = re.search(r'Total errors: (\d+)', static_log.read_text())
            if match:
                errors = int(match.group(1))
        fresh = read(case / 'shared-input/extraction.json')
        result['analysisCoverage'] = {'microWeaverStaticAnalysisErrors': errors,
            'sharedUnresolvedProjectCalls': len(fresh.get('unresolved_project_calls', [])),
            'feignRoutes': len(fresh.get('feign_routes', [])),
            'feignMatched': sum(bool(r.get('controller_targets')) for r in fresh.get('feign_routes', [])),
            'note': 'Counts are parser diagnostics, not an estimate of missing dependency edges.'}
        result['metricSpecification'] = specification
        result['instabilityAudit'] = audit
        write(out / 'metrics.json', result)
        row = {'case': cfg['source'], 'seed': 43, 'solverSeed': 43,
               **result['counts'], 'services': primary['services'],
               **{k: primary[k] for k in KEYS}, 'isolatedServices': sum(d['isolated'] for d in details),
               'servicesWithoutFunctionalProxies': sum(d['functionalProxies'] == 0 for d in details),
               'isolatedZeroSensitivity': primary['isolatedZeroSensitivity'], 'solverStatus': manifest['solver_status']}
        aggregate.append(row)
        baseline = result['seed42Comparison']
        if baseline:
            changes.append({'case': cfg['source'], 'sameGroupsIgnoringLabels': baseline['sameGroupsIgnoringLabels'],
                            'sameSelectedElementGroupsIgnoringLabels': baseline['sameSelectedElementGroupsIgnoringLabels'],
                            **{k: baseline['delta'][k] for k in KEYS}})
        comparisons = [{'method': label, 'services': r['services'], **{k: r[k] for k in KEYS}}
                       for label, r in result['runs'].items() if not label.startswith('UnifyMS-Full/')]
        full = [r for label, r in result['runs'].items() if label.startswith('UnifyMS-Full/')]
        if full:
            comparisons.append({'method': f'UnifyMS Full: {len(full)} saved representatives (mean)',
                                'services': sum(r['services'] for r in full) / len(full),
                                **{k: sum(r[k] for r in full) / len(full) for k in KEYS}})
        max_error = max(max(v['absoluteErrors'].values()) for v in result['verification'].values())
        report = '<!doctype html><meta charset="utf-8"><title>' + html.escape(cfg['source']) + ' · MicroWeaver seed43</title>' + STYLE
        report += '<h1>' + html.escape(cfg['source']) + '：MicroWeaver seed=43</h1>'
        report += '<p>指定本机源目录：<code>' + html.escape(result['sourceAudit']['source']) + '</code>。Java 文件逐一哈希一致。公共 Java 分析器重新执行，生成模型与历史快照 SHA-256 一致。</p>'
        report += '<p>' + html.escape(f"{row['javaFiles']}份Java，{row['classes']}个类，{row['useCases']}个功能代理，{row['operations']}个操作，{row['entities']}个实体。") + '</p>'
        report += table(comparisons, ['method', 'services', *KEYS], ['方法', '服务数/均值', 'IFN ↓', 'CHD ↑', 'CMQ ↑', 'Instability ↑'])
        report += '<p class="note">训练从头开始：Python/NumPy/Torch seed=43，PYTHONHASHSEED=43；CP-SAT seed=43、4线程。之前三例训练seed=42、求解器seed=0，因此这是一次新的种子配置，不能仅归因于训练初始化。结构40轮、融合5轮；CPU FP32，关闭Agent和动态分析，描述只用已有JavaDoc。K和容量约束未按输出指标选优；Light-Reading首次试跑预先固定K=4、每组5–50类。</p>'
        report += '<p>特征输入来源：' + html.escape(result['sourceAudit']['featureMode']) + '。已有三例复用哈希核验的图以固定特征提取口径，没有复用训练权重；Light-Reading新做离线JavaParser提取。共享评估分析仍存在静态解析覆盖限制，不能把模型孤立认定为真实系统完全无依赖。</p>'
        report += '<p>' + html.escape(f"MicroWeaver类图提取的解析错误计数：{errors}；公共分析未解析项目调用：{result['analysisCoverage']['sharedUnresolvedProjectCalls']}。这些诊断计数不是缺失依赖边的估计。") + '</p>'
        report += '<h2>Instability逐服务分解</h2>' + table(details, ['service', 'classes', 'functionalProxies', 'operations', 'P', 'R', 'isolated', 'Instability'], ['服务', '类数', '功能代理', '操作', 'P', 'R', '模型孤立', '得分'])
        report += '<p>PDF主口径：P/(P+R)，孤立组=1，按所有返回组平均。孤立=0敏感性值：' + str(primary['isolatedZeroSensitivity']) + '。完整保留基础设施组；不事后删组或移类。基础设施聚类与功能服务定义不同，主表只作为链路试跑，不能直接用于正式排名。</p>'
        if baseline:
            report += '<h2>相对seed42的变化</h2><p>忽略服务标签后，划分是否相同：' + str(baseline['sameGroupsIgnoringLabels']) + '。以下为本次减前次的指标差值。</p>' + table([baseline['delta']], list(KEYS))
            report += '<p>公共模型选中的功能/实体类分组是否相同：' + str(baseline['sameSelectedElementGroupsIgnoringLabels']) + '；编码器输入已逐项核对相同。因此完整类划分变化但公共元素分组不变时，四项指标可能完全相同。</p>'
        else:
            report += '<p>本案例没有既有MicroWeaver seed42基线，不虚构种子差值。</p>'
        report += '<h2>公式、证据与限制</h2><p>PDF第8–9页式(4)、(6)–(8)。跨服务操作访问与有向实体引用推导required/provided集合，按每服务每角色的目标实体去重，不计外部用户接口；IFN为两种接口数之和的服务均值。CHD为不同操作有序对实体访问Jaccard之和除以操作数平方，再按服务平均。CMQ为服务内实体属性Jaccard全局配对均值减跨服务全局配对均值。空Jaccard和空配对均值为0。</p>'
        report += '<p>' + html.escape(f"{len(result['verification'])}份划分与原UnifyMS Java PaperMetrics交叉核验，最大误差{max_error:.3g}，阈值1e-12；Java的孤立=0视图先核对，再按孤立数/K校正到PDF。") + '</p>'
        report += '<p>其他方法为已保存划分重新评估；UnifyMS为全部保存Full代表，未重新搜索。MicroMiner为Remodel适配版，MonoEmbed为API变体，Service Cutter为既有适配映射。重复/缺失归属严格排除，详见metrics.json的excluded。预算、运行次数和部分服务数不同，不构成正式排名。</p>'
        report += '<p><a href="partition.json">类到服务划分</a> · <a href="metrics.json">指标及远程访问来源</a> · <a href="common-model.json">公共评估模型</a> · <a href="instability-audit.json">Instability明细</a> · <a href="run-manifest.json">运行参数</a> · <a href="input-audit.json">源码及特征审计</a> · <a href="README.txt">复现说明</a> · <a href="logs/microweaver.log">训练与求解日志</a></p>'
        (out / 'report.html').write_text(report)
        evidence = out / 'evidence'
        evidence.mkdir(exist_ok=True)
        for filename in ('extraction.json', 'source-manifest.json', 'method-graph.json', cfg['model']):
            shutil.copyfile(case / 'shared-input' / filename, evidence / filename)
        shutil.copyfile(case / cfg['extractor'], evidence / cfg['extractor'])
        shutil.copyfile(case / 'class-info.json', evidence / 'class-info.json')
        shutil.copyfile(case / 'training-command.json', out / 'training-command.json')
        protocol = out / 'protocol'
        paths = ['experiments/seed_comparison/run_batch.py', 'experiments/seed_comparison/package_batch.py',
                 'experiments/seed_comparison/test_batch.py',
                 'experiments/java-online-taxi/run_microweaver.py', 'experiments/java-online-taxi/compare_unified.py',
                 'experiments/java-online-taxi/evaluate_partition.py',
                 'experiments/java-online-taxi/test_metrics.py', 'experiments/java-online-taxi/test_unified.py',
                 'experiments/java-online-taxi/tools/VerifyPaperMetrics.java', 'experiments/spring/prepare.py']
        for filename in paths:
            dst = protocol / filename
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / filename, dst)
        write(out / 'microweaver-source-hashes.json', {str(p.relative_to(ROOT)): sha(p)
              for p in (ROOT / 'src/microweaver').rglob('*.py') if not p.name.startswith('._')})
        (out / 'README.txt').write_text(f'''{cfg['source']} / MicroWeaver seed43 / 2026-12-05
实际源目录：{result['sourceAudit']['source']}
入口report.html，指标/访问来源metrics.json，完整类划分partition.json。
训练seed=43，求解器seed=43，PYTHONHASHSEED=43；没有复用训练权重。
已有三例保持特征图不变，只在核对源文件哈希后复用；Light-Reading新提取。
结构40轮、融合5轮、CPU FP32、4线程，关闭Agent和动态分析。
K={cfg['k']}，每组5–{cfg['upper']}类，求解上限{cfg['seconds']}秒。
OPTIMAL若出现，仅针对稀疏化求解目标，不表示四项评估指标全局最优。
完整保留所有组，模型孤立计1为PDF口径，孤立计0另存敏感性视图。
服务含基础设施组、静态分析存在缺失，属于试跑，不直接用于正式排名。
其他工具为历史划分重算，UnifyMS没有重新搜索，运行次数/预算未统一。
权重保留原仓库work目录，路径和SHA-256记录在run-manifest.json，不复制进结果包。
证据代码快照在protocol；复现从原仓库{ROOT}运行：
.venv/bin/python experiments/seed_comparison/run_batch.py prepare --run-dir <NEW_RUN_DIR>
.venv/bin/python experiments/seed_comparison/run_batch.py train --run-dir <NEW_RUN_DIR> --seed 43 --solver-seed 43 --jobs 2
.venv/bin/python experiments/seed_comparison/run_batch.py evaluate --run-dir <NEW_RUN_DIR>
.venv/bin/python experiments/seed_comparison/package_batch.py --run-dir <NEW_RUN_DIR>
单案例可在前三条命令后添加 --cases {name}。
需要既有原始实验包、分析器JAR、BGE-M3离线缓存和.venv依赖。
javalang==0.13.0需安装至/tmp/microweaver-java-parser；transformers干净副本位于/tmp/microweaver-clean-runtime。
外置盘macOS ._*元数据可能破坏transformers扫描；使用过滤副本，不删除或修改原依赖文件：
import shutil
shutil.copytree('.venv/lib/python3.12/site-packages/transformers','/tmp/microweaver-clean-runtime/transformers',ignore=shutil.ignore_patterns('._*','__pycache__'),dirs_exist_ok=True)
完整包文件哈希见package-manifest.json；主公式文件与页码见metrics.json的metricSpecification。
''')
        files = {str(p.relative_to(out)): sha(p) for p in out.rglob('*') if p.is_file()
                 and not p.name.startswith('._') and p.name != 'package-manifest.json'
                 and 'work' not in p.relative_to(out).parts}
        write(out / 'package-manifest.json', {'subject': cfg['source'], 'seed': 43, 'filesSha256': files,
              'entrypoint': 'report.html', 'excludes': ['work/ (training weights and intermediate graph)']})
    write(run / 'summary.json', {'seed': 43, 'solverSeed': 43, 'cases': aggregate, 'seed42Changes': changes,
                                'metricSpecification': specification})
    with (run / 'comparison.csv').open('w', newline='') as stream:
        fields = ['case', 'seed', 'solverSeed', 'javaFiles', 'classes', 'services', *KEYS, 'isolatedServices',
                  'servicesWithoutFunctionalProxies', 'isolatedZeroSensitivity', 'solverStatus']
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(aggregate)
    report = '<!doctype html><meta charset="utf-8"><title>四源码 · MicroWeaver seed43</title>' + STYLE
    report += '<h1>四个本机Java案例：MicroWeaver seed43</h1><p>四例使用同一套公共接口推导和PDF指标计算；全部从头训练，公共Java分析器重新运行。主表保持所有返回类组，孤立Instability=1；基础设施组和解析缺失仍影响解释，属于试跑。</p>'
    report += table(aggregate, ['case', 'classes', 'services', *KEYS, 'isolatedServices', 'servicesWithoutFunctionalProxies'],
                    ['案例', '类数', '服务数', 'IFN ↓', 'CHD ↑', 'CMQ ↑', 'Instability ↑', '孤立组', '无功能代理组'])
    report += '<h2>相对seed42的差值</h2><p>新配置训练/求解器seed=43；之前训练seed=42、求解器seed=0。差异不能只归因于训练种子。Light-Reading没有既有seed42运行。</p>' + table(changes, ['case', 'sameGroupsIgnoringLabels', 'sameSelectedElementGroupsIgnoringLabels', *KEYS])
    report += '<p>只增加一次种子配置，尚不能估计多次独立实验的稳定性；并行、限时CP-SAT也有运行波动，不能将全部差值归因于训练初始化。无需为了改变0.7500而删组或修改公式。</p><ul>'
    for name, cfg in CASES.items():
        report += '<li><a href="' + name + '/unified-comparison/report.html">' + html.escape(cfg['source']) + ' 完整报告</a></li>'
    report += '</ul><p><a href="comparison.csv">汇总CSV</a> · <a href="summary.json">汇总JSON</a></p>'
    (run / 'report.html').write_text(report)
    write(run / 'batch-manifest.json', {'seed': 43, 'solverSeed': 43,
        'filesSha256': {n: sha(run / n) for n in ['report.html', 'summary.json', 'comparison.csv'] + [
            name + '/unified-comparison/package-manifest.json' for name in CASES]}})
    print(json.dumps(aggregate, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
