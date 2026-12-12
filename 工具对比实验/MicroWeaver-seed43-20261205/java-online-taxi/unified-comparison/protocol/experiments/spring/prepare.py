"""Run MicroWeaver's JavaParser extractor offline with module-qualified identities.

Only an experiment-local copy of the analyzer is patched. The original type and
expression dependency extraction is retained; Maven downloads are disabled.
"""
import argparse
import collections
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
TAXI = HERE.parent / 'java-online-taxi'
sys.path.insert(0, str(TAXI))
from compare_unified import read, sha, write

BUNDLE = Path('/Volumes/PPLE/UnifyMS实验结果/工具对比实验/Spring')


def module_scopes(source, extraction):
    if 'module_scopes' in extraction:
        return extraction['module_scopes']
    ns = {'m': 'http://maven.apache.org/POM/4.0.0'}
    modules, artifacts = {}, {}
    for pom in sorted(source.rglob('pom.xml')):
        tree = ET.fromstring(pom.read_text())
        module = str(pom.parent.relative_to(source))
        artifact = tree.findtext('m:artifactId', namespaces=ns)
        artifacts[artifact] = module
        modules[module] = [e.findtext('m:artifactId', namespaces=ns)
                           for e in tree.findall('m:dependencies/m:dependency', ns)]
        modules[module].append(tree.findtext('m:parent/m:artifactId', namespaces=ns))
    scopes = {}
    for module in modules:
        reached, todo = {module}, [module]
        while todo:
            for artifact in modules[todo.pop()]:
                target = artifacts.get(artifact)
                if target is not None and target not in reached:
                    reached.add(target)
                    todo.append(target)
        scopes[module] = sorted(reached)
    return scopes


def qualify_dependencies(info, scopes):
    index = collections.defaultdict(list)
    for name in info:
        index[name.split('|', 1)[1]].append(name)
    ambiguous = []

    def resolve(source, fqn):
        module = source.split('|')[0]
        # Inner classes are represented by their enclosing top-level input unit.
        while fqn not in index and '.' in fqn:
            fqn = fqn.rsplit('.', 1)[0]
        options = index.get(fqn, [])
        local = module + '|' + fqn
        if local in options:
            return local
        allowed = [q for q in options if q.split('|')[0] in scopes.get(module, [module])]
        if len(allowed) == 1:
            return allowed[0]
        group = [q for q in allowed or options if q.split('/')[0] == module.split('/')[0]]
        if len(group) == 1:
            return group[0]
        if len(options) == 1:
            return options[0]
        if options:
            ambiguous.append({'source': source, 'type': fqn, 'candidates': options})
        return None

    for name, row in info.items():
        for key in ['dependencies', 'extendsAndImplements']:
            row[key] = sorted({r for dep in row[key] if (r := resolve(name, dep)) and r != name})
    return ambiguous


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', type=Path, default=BUNDLE)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--case-dir', type=Path, default=HERE)
    args = parser.parse_args()
    bundle = args.bundle.resolve()
    source = args.source.resolve() if args.source else bundle / 'input/source-java'
    case_dir = args.case_dir.resolve()
    out = case_dir / 'unified-comparison'
    tools = case_dir / 'tools'
    tools.mkdir(parents=True, exist_ok=True)
    (out / 'logs').mkdir(parents=True, exist_ok=True)
    manifest = read(bundle / 'input/source-manifest.json')
    extraction = read(bundle / 'input/extraction.json')
    scopes = module_scopes(source, extraction)
    scopes_path = case_dir / 'module-scopes.json'
    write(scopes_path, {'module_scopes': scopes})
    hashes = {r['path']: r['sha256'] for r in manifest['java_files']}
    actual = {str(p.relative_to(source)): sha(p) for p in source.rglob('*.java')
              if not p.name.startswith('._') and '/src/main/java/' in str(p) and '/target/' not in str(p)}
    if actual != hashes:
        raise ValueError('Shared source bytes differ from the source manifest')
    original = TAXI / 'tools/analyzer/src/main/java/ClassDependencyAnalyzer.java'
    code = original.read_text()
    changes = {
        'public class ClassDependencyAnalyzer {': 'public class SpringClassDependencyAnalyzer {\n    private static final Set<String> noTypes = ConcurrentHashMap.newKeySet();',
        'loadStaticDependencies(combinedTypeSolver, projectRootDir);':
            '// Offline experiment: never execute Maven or write to the source tree.\n'
            '        collectAllDependencies = true;\n'
            '        Map<String, CombinedTypeSolver> moduleSolvers = new HashMap<>();\n'
            '        com.google.gson.JsonObject scopes = com.google.gson.JsonParser.parseString(Files.readString(Path.of(args[2]))).getAsJsonObject().getAsJsonObject("module_scopes");\n'
            '        for (File local : sourceDirs) {\n'
            '            String module = getRelativePath(local, projectRootDir).split("/src/main/java")[0];\n'
            '            CombinedTypeSolver scoped = new CombinedTypeSolver(new ReflectionTypeSolver());\n'
            '            scoped.add(new JavaParserTypeSolver(local));\n'
            '            Set<String> allowed = new HashSet<>();\n'
            '            if (scopes.has(module)) for (com.google.gson.JsonElement e : scopes.getAsJsonArray(module)) allowed.add(e.getAsString());\n'
            '            for (File dep : sourceDirs) if (!dep.equals(local) && allowed.contains(getRelativePath(dep, projectRootDir).split("/src/main/java")[0])) scoped.add(new JavaParserTypeSolver(dep));\n'
            '            moduleSolvers.put(module, scoped);\n'
            '        }',
        'projectPackagePrefix = args[2];': 'projectPackagePrefix = null;',
        'int numThreads = Runtime.getRuntime().availableProcessors();': 'int numThreads = 4;',
        'parser.getParserConfiguration().setSymbolResolver(new JavaSymbolSolver(combinedTypeSolver));':
            'CombinedTypeSolver scoped = moduleSolvers.get(getRelativePath(javaFile, projectRootDir).split("/src/main/java/")[0]);\n'
            '                    parser.getParserConfiguration().setSymbolResolver(new JavaSymbolSolver(scoped));',
        'JavaParserFacade facade = JavaParserFacade.get(combinedTypeSolver);':
            'JavaParserFacade facade = JavaParserFacade.get(scoped);',
        'String typeName = getFullName(typeDecl, packageName);':
            'String typeName = fileRelativePath.split("/src/main/java/")[0] + "|" + getFullName(typeDecl, packageName);',
        'List<TypeDeclaration<?>> topLevelTypes = cu.getTypes();':
            'List<TypeDeclaration<?>> topLevelTypes = cu.getTypes();\n'
            '            if (topLevelTypes.isEmpty()) noTypes.add(getRelativePath(javaFile, projectRootDir));',
        'writeClassInfoToFile(classInfoMap, classInfoPath);':
            'writeClassInfoToFile(classInfoMap, classInfoPath);\n'
            '        Files.writeString(Path.of(classInfoPath + ".empty-files.json"), new GsonBuilder().setPrettyPrinting().create().toJson(new java.util.TreeSet<>(noTypes)));',
        'file.getName().endsWith(".java")':
            'file.getName().endsWith(".java") && !file.getName().startsWith("._")',
    }
    for before, after in changes.items():
        if before not in code:
            raise ValueError('Analyzer source changed: ' + before)
        code = code.replace(before, after)
    java = tools / 'SpringClassDependencyAnalyzer.java'
    java.write_text(code)
    jar = TAXI / 'tools/analyzer/target/class-dependency-analyzer.jar'
    subprocess.run(['javac', '-cp', str(jar), '-d', str(tools), str(java)], check=True)
    raw = case_dir / 'class-info-raw.json'
    with (out / 'logs/static-analysis.log').open('w') as log:
        subprocess.run(['java', '-Xmx6g', '-cp', str(tools) + ':' + str(jar),
                        'SpringClassDependencyAnalyzer', str(source), str(raw),
                        str(scopes_path)], stdout=log, stderr=subprocess.STDOUT, check=True)
    info = read(raw)
    extraction = read(bundle / 'input/extraction.json')
    ambiguous = qualify_dependencies(info, scopes)
    expected_files = set(hashes)
    analyzed_files = {r['filePath'] for r in info.values()}
    empty_files = set(read(Path(str(raw) + '.empty-files.json')))
    if expected_files != analyzed_files | empty_files or analyzed_files & empty_files:
        raise ValueError('Source coverage differs: ' + str(expected_files ^ analyzed_files))
    if len(info) != extraction['parsed_classes'] + len(extraction.get('duplicate_fqn_sources', [])):
        raise ValueError('Class count differs from the shared source analyzer')
    write(case_dir / 'class-info.json', info)
    write(case_dir / 'input-audit.json', {
        'sourceFiles': hashes, 'sourceDirectory': str(source), 'sameJavaSources': True,
        'classes': len(info), 'javaFiles': len(hashes), 'originalAnalyzerSha256': sha(original),
        'filesWithoutTopLevelTypes': sorted(empty_files),
        'adaptedAnalyzerSha256': sha(java), 'classInfoSha256': sha(case_dir / 'class-info.json'),
        'moduleIdentity': 'Maven module relative path | fully qualified top-level class',
        'dependencyPolicy': 'Original MicroWeaver JavaParser type/expression extraction; module-local and POM closure source solvers, no external jars or Maven. Resolved FQNs mapped by local, dependency closure, same business group, unique global definition; ambiguous targets dropped and audited.',
        'ambiguousDependencies': ambiguous,
        'staticAnalysisLogSha256': sha(out / 'logs/static-analysis.log')})
    print(json.dumps({'classes': len(info), 'javaFiles': len(hashes),
                      'dependencyEdges': sum(len(r['dependencies']) for r in info.values()),
                      'ambiguousDependencies': len(ambiguous)}))


if __name__ == '__main__':
    main()
