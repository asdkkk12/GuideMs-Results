package tuning;

import com.alibaba.fastjson2.*;
import com.debacharya.nsgaii.datastructure.*;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.*;
import tuning.RunResult.SolutionRecord;

/** Optional read-only population/HV accounting; never draws randomness or evaluates objectives. */
public final class RuntimeTrace {
    private final Path file;
    private final Quality.Normalization normalization;
    private final long started=System.nanoTime();
    public RuntimeTrace(Path directory,Quality.Normalization n)throws Exception {
        normalization=n;Files.createDirectories(directory);file=directory.resolve("runtime-populations.jsonl");
        Files.createFile(file);
    }
    public static List<SolutionRecord> capture(Population p) {
        List<SolutionRecord> out=new ArrayList<>();
        for(Chromosome c:p.getPopulace()) {
            SolutionRecord r=new SolutionRecord();r.chromosome=SearchRunner.canonical(SearchRunner.genes(c));r.objectives=new double[5];r.metrics=new double[5];
            for(int j=0;j<5;j++){r.objectives[j]=c.getObjectiveValue(j);r.metrics[j]=(j==0?-1:1)*r.objectives[j];}
            for(int i=0;i<GA.DiagramParser.numofUC;i++)r.serviceCount=Math.max(r.serviceCount,r.chromosome[i]+1);
            out.add(r);
        }return out;
    }
    private static double hv(List<SolutionRecord> rows,Quality.Normalization n) {
        Map<String,SolutionRecord> unique=new TreeMap<>();for(SolutionRecord r:rows)unique.putIfAbsent(Arrays.toString(r.objectives),r);
        return Quality.hv(Quality.front(new ArrayList<>(unique.values())),n);
    }
    /** Ordered coverage accounting, not a counterfactual rerun or an estimate of causal treatment effect. */
    public static JSONObject account(List<SolutionRecord> parent,List<SolutionRecord> child,List<SolutionRecord> selected,List<int[]> guides,Quality.Normalization n) {
        Map<String,Integer> quota=new HashMap<>();for(int[] g:guides){String k=Arrays.toString(SearchRunner.canonical(g));quota.put(k,quota.getOrDefault(k,0)+1);}
        List<SolutionRecord> ordinary=new ArrayList<>(parent);
        for(SolutionRecord r:child){String k=Arrays.toString(r.chromosome);int q=quota.getOrDefault(k,0);if(q>0)quota.put(k,q-1);else ordinary.add(r);}
        for(int q:quota.values())if(q!=0)throw new IllegalStateException("Injected guide missing from observed offspring");
        List<SolutionRecord> union=new ArrayList<>(parent);union.addAll(child);
        double hp=hv(parent,n),ho=hv(ordinary,n),hu=hv(union,n),hs=hv(selected,n);
        JSONObject a=new JSONObject();a.put("parentHv",hp);a.put("ordinaryUnionHv",ho);a.put("unionHv",hu);a.put("selectedHv",hs);
        a.put("ordinaryCoverageGain",ho-hp);a.put("guideMarginalCoverage",hu-ho);a.put("selectionTruncationDelta",hs-hu);a.put("selectedDelta",hs-hp);
        a.put("injectedGuideCount",guides.size());a.put("decompositionOrder","parent -> parent + ordinary offspring -> union including guides -> selected population");
        return a;
    }
    private JSONObject snapshot(List<SolutionRecord> rows) {
        JSONObject s=new JSONObject();JSONArray values=new JSONArray();Set<String> unique=new HashSet<>(),frontPoints=new HashSet<>();
        for(SolutionRecord r:Quality.front(rows))frontPoints.add(Arrays.toString(r.objectives));
        for(SolutionRecord r:rows){JSONObject a=new JSONObject();a.put("chromosome",r.chromosome);a.put("metrics",r.metrics);a.put("objectives",r.objectives);a.put("normalizedLoss",normalization.normalize(r.objectives));a.put("serviceCount",r.serviceCount);a.put("nonDominated",frontPoints.contains(Arrays.toString(r.objectives)));values.add(a);unique.add(Arrays.toString(r.chromosome));}
        s.put("size",rows.size());s.put("uniqueGenotypes",unique.size());s.put("nonDominatedObjectivePoints",frontPoints.size());s.put("members",values);return s;
    }
    public void record(int generation,List<SolutionRecord> parent,Population child,Population selected,List<int[]> guides,long evaluations)throws Exception {
        List<SolutionRecord> p=parent,q=capture(child),s=capture(selected);
        JSONObject row=account(p,q,s,guides,normalization);row.put("generation",generation);row.put("timestampUtc",Instant.now().toString());row.put("elapsedMillis",(System.nanoTime()-started)/1e6);row.put("evaluations",evaluations);
        row.put("metricOrder",GuidanceEvidence.METRICS);row.put("normalization",normalization);row.put("parent",snapshot(p));row.put("offspring",snapshot(q));row.put("selected",snapshot(s));
        Files.write(file,(JSON.toJSONString(row)+"\n").getBytes(StandardCharsets.UTF_8),StandardOpenOption.APPEND);
    }
}
