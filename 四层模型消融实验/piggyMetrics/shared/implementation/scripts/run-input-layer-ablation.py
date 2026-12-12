#!/usr/bin/env python3
"""Run five masked-input NSGA-II groups, evaluate against the original model, and report ED."""
import argparse
import concurrent.futures
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess

ROOT = Path(__file__).resolve().parents[1]
ARMS = {
    'full': 'Full：完整输入',
    'without-usecases': '−U：缺失用例信息',
    'without-entities': '−E：缺失实体信息',
    'without-operations': '−O：缺失操作信息',
    'without-actors': '−A：缺失参与者信息',
}
SEEDS = [101, 103, 107, 109, 113, 127, 131, 137, 139, 149]
ED_KEYS = ['IFN', 'CHD', 'Instability', 'UCM', 'CMQ']
METRIC_ORDER = ['IFN', 'CHD', 'CMQ', 'Instability', 'UCM']
PROTOCOL = 'four-input-layer-nsga2-v1'


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def code_hash():
    value = hashlib.sha256()
    base = ROOT / 'src/main/java'
    for path in sorted(base.rglob('*.java'), key=lambda p: str(p.relative_to(base))):
        value.update(str(path.relative_to(base)).encode() + b'\0' + path.read_bytes() + b'\0')
    return value.hexdigest()


def generate_report(output, manifest):
    rows = []
    seeds = manifest['formalSeeds']
    case = manifest.get('caseId', 'COCOME')
    input_name = manifest.get('inputName', 'cocome.remodel')
    calibration_run = read(output / case / 'full/calibration/run.json')
    structure = calibration_run['evaluationModel']
    for arm in ARMS:
        calibration = read(output / case / arm / 'calibration' / 'normalization.json')
        assert calibration['arm'] == arm and calibration['calibrationSeed'] == 11
        for seed in seeds:
            path = output / case / arm / ('seed-' + str(seed)) / 'run.json'
            run = read(path)
            assert run['status'] == 'success' and run['arm'] == arm and run['seed'] == seed
            assert run['inputHash'] == manifest['inputSha256'] and not run['calibration']
            assert run['implementationHash'] == manifest['implementationHash']
            assert run['selectionCompletedBeforeFullEvaluation']
            assert run['searchNormalization'] == calibration['normalization']
            assert run['search']['populationSize'] == manifest['populationSize']
            assert run['search']['completedGenerations'] == manifest['generations']
            assert run['search']['evaluations'] == (3 * manifest['generations'] + 1) * manifest['populationSize']
            assert run['maskedRepresentative']['chromosome'] == run['representative']['chromosome']
            row = dict(arm=arm, seed=seed, MS_Num=run['representative']['serviceCount'],
                       originalForcedGroupViolations=run['originalForcedGroupViolations'],
                       originalForcedGroupsValid=run['originalForcedGroupsValid'],
                       searchEvaluations=run['search']['evaluations'], wallSeconds=run['wallMillis'] / 1000,
                       run=str(path.relative_to(output)), runSha256=digest(path))
            row.update(zip(METRIC_ORDER, run['representative']['metrics']))
            assert all(math.isfinite(row[k]) for k in ED_KEYS)
            rows.append(row)
    bounds = {key: dict(min=min(row[key] for row in rows), max=max(row[key] for row in rows)) for key in ED_KEYS}
    for row in rows:
        distance = 0
        for key in ED_KEYS:
            lo, hi = bounds[key]['min'], bounds[key]['max']
            if hi == lo:
                continue
            z = (row[key] - lo) / (hi - lo)
            distance += (z if key == 'IFN' else 1 - z) ** 2
        row['ED'] = math.sqrt(distance)
    keys = ['MS_Num'] + ED_KEYS + ['ED']
    stats = {}
    for arm in ARMS:
        group = [row for row in rows if row['arm'] == arm]
        stats[arm] = {key: dict(mean=statistics.mean(row[key] for row in group),
                               sampleStd=statistics.stdev(row[key] for row in group) if len(group) > 1 else 0)
                      for key in keys}
        stats[arm]['originalForcedGroupsValidRuns'] = sum(row['originalForcedGroupsValid'] for row in group)
    rankings = {}
    for key in ED_KEYS + ['ED']:
        low = key in ('IFN', 'ED')
        ordered = sorted(ARMS, key=lambda arm: stats[arm][key]['mean'], reverse=not low)
        ranks = []
        for arm in ordered:
            value = stats[arm][key]['mean']
            better = sum((stats[other][key]['mean'] < value if low else stats[other][key]['mean'] > value)
                         and not math.isclose(stats[other][key]['mean'], value, rel_tol=1e-10, abs_tol=1e-12)
                         for other in ARMS)
            ranks.append(dict(arm=arm, mean=value, rank=better + 1))
        rankings[key] = ranks
    report = dict(protocolVersion=PROTOCOL, inputSha256=manifest['inputSha256'],
                  metricVersion='paper-ieee-eq5-21-v2-isolated-zero',
                  formalSeeds=seeds, edBounds=bounds, statistics=stats, rankings=rankings, rows=rows)
    write(output / case / 'report/results.json', report)
    import csv
    with (output / case / 'report/per-run.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    lines = [
        '# 四层模型输入信息消融实验汇总', '',
        '## ' + case, '',
        '运行日期：' + manifest['startedAt'][:10] + f'。输入：[{input_name}](shared/{input_name})。', '',
        '### 分组与信息屏蔽', '',
        '|组别|搜索可见的信息|', '|---|---|',
        '|Full：完整输入|保留四层信息和全部关系。|',
        '|−U：缺失用例信息|保留匿名用例槽位；清空参与者—用例、用例—操作、用例—实体和 include/extend；保留实体属性、实体依赖及操作访问实体关系。|',
        '|−E：缺失实体信息|保留匿名实体槽位；清空实体属性、实体依赖、强制同属组、操作—实体、用例—实体；保留用例—操作与参与者—用例。|',
        '|−O：缺失操作信息|清空操作及用例—操作、操作—实体，并清空经操作推导的用例—实体信息；保留实体属性、实体依赖及参与者—用例。|',
        '|−A：缺失参与者信息|清空参与者和参与者—用例；保留其他三层信息与关系。|', '',
        f"所有组保留 {structure['useCases']} 个用例和 {structure['entities']} 个实体决策槽位，以保持相同的染色体空间和可比较的输出。匿名槽位仅保留编号与数量，屏蔽层的语义、关联及派生缓存不供搜索使用；这属于输入信息消融，不是真正删除决策变量。", '',
        '### 统一参数与独立评价', '',
        f"所有组统一 N={manifest['populationSize']}、G={manifest['generations']}、交叉触发概率=0.7、移动概率=0.5。N 来自完整输入的 PDF 公式，本实验固定它以控制计算规模；不在各组重新计算 N。", '',
        '正式种子：`' + ', '.join(map(str, seeds)) + '`。每组另用种子 11 校准代表方案选择的归一化边界，校准结果不混入正式均值；没有使用校准选择算法参数。', '',
        '每次搜索仅使用该组屏蔽后的信息与指标。代表方案按该组种子 11 冻结的归一化边界选择距理想点最近的搜索前沿解，平局按染色体字典序；**先冻结代表方案，再恢复完整原始模型计算五指标**。完整评价结果不会反馈给搜索或代表方案选择。', '',
        'IFN 越小越好；CHD、Instability、UCM、CMQ 越大越好。无接口服务的 Instability=0，沿用当前指标版本，不能与旧版 isolated=1 的历史结果混算。', '',
        '### 指标结果（正式运行均值）', '',
        '所有组预先固定相同种子与运行次数；不以完整组 ED 是否最优作为停止条件，也不丢弃不利批次。完整输入不预设为任何指标的最优组。', '',
        '|组别|MS_Num|IFN ↓|CHD ↑|Instability ↑|UCM ↑|CMQ ↑|ED ↓|',
        '|---|---:|---:|---:|---:|---:|---:|---:|',
    ]
    for arm in ARMS:
        lines.append('|' + ARMS[arm] + '|' + '|'.join(f"{stats[arm][key]['mean']:.6f}" for key in keys) + '|')
    lines += ['', '### 指标排序', '', '按正式运行均值由好到差排序；相同名次表示数值并列。排序是描述性结果，不表示统计显著性。', '',
              '|指标|方向|由好到差（名次、组别、均值）|', '|---|---|---|']
    for key in ED_KEYS + ['ED']:
        detail = ' → '.join(f"{row['rank']}. {ARMS[row['arm']]}（{row['mean']:.6f}）" for row in rankings[key])
        lines.append('|' + key + '|' + ('越小越好' if key in ('IFN', 'ED') else '越大越好') + '|' + detail + '|')
    lines += ['', '### 均值 ± 样本标准差', '', '|组别|' + '|'.join(keys) + '|', '|---|' + '---:|' * len(keys)]
    for arm in ARMS:
        lines.append('|' + ARMS[arm] + '|' + '|'.join(f"{stats[arm][key]['mean']:.6f} ± {stats[arm][key]['sampleStd']:.6f}" for key in keys) + '|')
    lines += ['', '### ED 计算口径', '',
              f"合并五组共 {len(rows)} 次正式代表方案，以每项指标共同最小值 L 和最大值 U 归一化：z=(x−L)/(U−L)。IFN 的理想点为 0，其他四项为 1；零跨度维度的距离贡献为 0。", '',
              '`ED = sqrt(z_IFN² + (1−z_CHD)² + (1−z_Instability)² + (1−z_UCM)² + (1−z_CMQ)²)`。', '',
              '先逐次计算 ED，再求每组均值与样本标准差（n−1）；MS_Num 不参与 ED。ED 是事后综合评价，其边界不用于搜索或选代表方案。', '',
              '|指标|共同最小值|共同最大值|', '|---|---:|---:|']
    for key in ED_KEYS:
        lines.append(f"|{key}|{bounds[key]['min']:.6f}|{bounds[key]['max']:.6f}|")
    lines += ['', '### 原始约束符合情况', '',
              '缺失实体信息的组无法使用原始强制同属组。最终评价记录原始同属约束是否满足，不使用完整模型修复输出，也不隐藏违反情况。指标排序应结合下表阅读，数值改善不自动代表约束合格。', '',
              '|组别|满足原始强制同属约束的正式运行数|', '|---|---:|']
    for arm in ARMS:
        lines.append(f"|{ARMS[arm]}|{stats[arm]['originalForcedGroupsValidRuns']} / {len(seeds)}|")
    lines += ['', '### 逐次数据与复算入口', '',
              f'[全部逐次指标、ED、排序和文件哈希]({case}/report/results.json) · [逐次 CSV]({case}/report/per-run.csv) · [运行配置](manifest.json) · [执行状态](status.json)', '',
              '|组别|种子|MS_Num|IFN|CHD|Instability|UCM|CMQ|ED|原始结果|',
              '|---|---:|---:|---:|---:|---:|---:|---:|---:|---|']
    for row in rows:
        lines.append('|' + ARMS[row['arm']] + '|' + str(row['seed']) + '|' + '|'.join(f'{row[key]:.6f}' for key in keys) + '|[JSON](' + row['run'] + ')|')
    lines += ['', '每次原始目录保留 `search-model.json`（实际屏蔽输入）及 `run.json`（搜索完整种群与前沿、屏蔽指标代表方案、完整模型评价代表方案、约束验证）。校准目录另存冻结的 `normalization.json`。', '',
              '输入 SHA-256：`' + manifest['inputSha256'] + '`。实现 SHA-256：`' + manifest['implementationHash'] + '`。', '']
    (output / '汇总Case.md').write_text('\n'.join(lines), encoding='utf-8')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=ROOT / 'cocome.remodel')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--case', default='COCOME', help='Case directory name, e.g. library')
    parser.add_argument('--generations', type=int, default=100)
    parser.add_argument('--population', type=int, default=160)
    parser.add_argument('--workers', type=int, default=3)
    parser.add_argument('--seeds', type=int, nargs='+', default=SEEDS)
    args = parser.parse_args()
    if args.generations < 1 or args.population < 2 or not 1 <= args.workers <= 5:
        parser.error('Invalid generations/population/workers')
    if 11 in args.seeds or len(set(args.seeds)) != len(args.seeds):
        parser.error('Use distinct formal seeds, excluding calibration seed 11')
    import re
    if not re.fullmatch(r'[A-Za-z0-9_-]+', args.case):
        parser.error('Invalid case directory name')
    case = args.case
    output = args.output.resolve()
    if output.exists() and any(output.iterdir()):
        parser.error('Fresh output directory required')
    output.mkdir(parents=True, exist_ok=True)
    (output / 'shared').mkdir()
    snapshot = output / 'shared' / args.input.name
    snapshot.write_bytes(args.input.read_bytes())
    manifest = dict(caseId=case, inputName=args.input.name, protocolVersion=PROTOCOL, inputSource=str(args.input.resolve()), inputSha256=digest(snapshot),
                    implementationHash=code_hash(), generations=args.generations, populationSize=args.population,
                    crossoverProbability=.7, moveProbability=.5, formalSeeds=args.seeds, calibrationSeed=11,
                    startedAt=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(),
                    sourceScriptSha256=digest(Path(__file__)), algorithm='NSGA-II', arms=ARMS,
                    stoppingRule='fixed paired seeds for all arms; no result-dependent retries')
    write(output / 'manifest.json', manifest)
    cp = str(ROOT / 'target/classes') + os.pathsep + (ROOT / 'target/tuning-classpath.txt').read_text().strip()
    status = dict(status='running', completed=[], failures=[])
    write(output / 'status.json', status)

    def trial(arm, seed, calibration):
        directory = output / case / arm / ('calibration' if calibration else 'seed-' + str(seed))
        directory.mkdir(parents=True)
        norm = '-' if calibration else str(output / case / arm / 'calibration/normalization.json')
        command = ['java', '-Xmx512m', '-cp', cp, 'tuning.InputLayerAblationCli', str(snapshot), arm, str(seed),
                   str(args.population), str(args.generations), norm, str(directory), str(calibration).lower()]
        with (directory / 'worker.log').open('w', encoding='utf-8') as log:
            process = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        if process.returncode:
            raise RuntimeError(f'{arm} seed={seed} failed; see {directory / "worker.log"}')
        result = read(directory / 'run.json')
        if result['status'] != 'success':
            raise RuntimeError('Worker did not complete successfully')
        return dict(arm=arm, seed=seed, calibration=calibration, wallMillis=result['wallMillis'])

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            for calibration, seeds in [(True, [11]), (False, args.seeds)]:
                pending = [pool.submit(trial, arm, seed, calibration) for arm in ARMS for seed in seeds]
                for future in concurrent.futures.as_completed(pending):
                    item = future.result()
                    status['completed'].append(item)
                    write(output / 'status.json', status)
                    print(f"DONE {item['arm']} seed={item['seed']} ({len(status['completed'])}/{5 * (len(args.seeds) + 1)})", flush=True)
        if code_hash() != manifest['implementationHash'] or digest(args.input) != manifest['inputSha256']:
            raise RuntimeError('Source or implementation changed during experiment')
        generate_report(output, manifest)
        status['status'] = 'complete'
        status['finishedAt'] = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat()
        write(output / 'status.json', status)
        print('REPORT', output / '汇总Case.md', flush=True)
    except BaseException as error:
        status['status'] = 'failed'
        status['failures'].append(str(error))
        write(output / 'status.json', status)
        raise


if __name__ == '__main__':
    main()
