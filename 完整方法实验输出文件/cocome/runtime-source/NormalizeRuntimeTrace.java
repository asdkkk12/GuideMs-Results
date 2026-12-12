import tuning.*;
import tuning.RunResult.SolutionRecord;
import com.alibaba.fastjson2.*;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.io.*;
import java.util.*;

/** Preserve raw audit; reconstruct P exactly as the multiset (P+Q)-Q. No search or API calls. */
public final class NormalizeRuntimeTrace {
 static String key(JSONObject a){return a.getJSONArray("chromosome").toJSONString()+":"+a.getJSONArray("objectives").toJSONString();}
 static List<SolutionRecord> records(JSONArray a){List<SolutionRecord> out=new ArrayList<>();for(Object v:a)out.add(((JSONObject)v).toJavaObject(SolutionRecord.class));return out;}
 static JSONObject parentSnapshot(JSONArray members){
  JSONObject p=new JSONObject();Set<String> genotypes=new HashSet<>(),points=new HashSet<>();for(SolutionRecord r:Quality.front(records(members)))points.add(Arrays.toString(r.objectives));
  for(Object v:members){JSONObject a=(JSONObject)v;genotypes.add(a.getJSONArray("chromosome").toJSONString());a.put("nonDominated",points.contains(Arrays.toString(a.getObject("objectives",double[].class))));}
  p.put("members",members);p.put("size",members.size());p.put("uniqueGenotypes",genotypes.size());p.put("nonDominatedObjectivePoints",points.size());return p;
 }
 static Map<String,Integer> counts(JSONArray a){Map<String,Integer> out=new TreeMap<>();for(Object v:a){String k=key((JSONObject)v);out.put(k,out.getOrDefault(k,0)+1);}return out;}
 static void close(double a,double b){if(Math.abs(a-b)>1e-9)throw new IllegalStateException("HV mismatch "+a+" != "+b);}
 public static void main(String[] args)throws Exception {
  Path study=Paths.get(args[0]);JSONObject cfg=FilesIO.object(study.resolve("run-config.json"));String name=cfg.getJSONArray("systems").getJSONObject(0).getString("id");Path root=study.resolve("experiment").resolve(name),dest=study.resolve("runtime-normalized");Files.createDirectories(dest);JSONArray proof=new JSONArray();Map<Integer,JSONObject> existing=new HashMap<>();Path priorManifest=dest.resolve("normalization-manifest.json");if(Files.exists(priorManifest))for(Object r:FilesIO.object(priorManifest).getJSONArray("runs")){JSONObject p=(JSONObject)r;existing.put(p.getIntValue("seed"),p);}
  for(Object v:cfg.getJSONArray("validationSeeds")){
   int seed=((Number)v).intValue();Path runPath=root.resolve("online-jev/guidance-jev/run-jev-"+seed+".json");if(!Files.exists(runPath))continue;
   JSONObject result=FilesIO.object(runPath),run=result.getJSONObject("run");if(!"success".equals(run.getString("status")))continue;
   int n=run.getJSONObject("config").getIntValue("populationSize");Path audit=Paths.get(run.getJSONObject("onlineControl").getString("auditDirectory")),guidance=Paths.get(run.getJSONObject("guidance").getString("auditDirectory")),raw=audit.resolve("runtime-populations.jsonl"),out=dest.resolve("seed-"+seed+".jsonl");
   String rawHash=FilesIO.digest(Files.readAllBytes(raw));if(!rawHash.equals(FilesIO.object(audit.resolve("audit-files.json")).getString("runtime-populations.jsonl")))throw new IllegalStateException("Unbound raw trace");
   JSONObject priorProof=existing.get(seed);if(priorProof!=null && rawHash.equals(priorProof.getString("sourceSha256")) && Files.exists(out) && FilesIO.digest(Files.readAllBytes(out)).equals(priorProof.getString("normalizedSha256"))){proof.add(priorProof);System.out.println("VERIFIED EXISTING "+seed);continue;}
   List<String> observed=Files.readAllLines(audit.resolve("generation-stats.jsonl"),StandardCharsets.UTF_8);int count=0;double previous=Double.NaN;JSONArray previousSelected=null;
   try(BufferedReader reader=Files.newBufferedReader(raw,StandardCharsets.UTF_8);BufferedWriter writer=Files.newBufferedWriter(out,StandardCharsets.UTF_8)){
    String line;while((line=reader.readLine())!=null){JSONObject row=JSON.parseObject(line);int generation=row.getIntValue("generation");JSONArray merged=row.getJSONObject("parent").getJSONArray("members"),child=row.getJSONObject("offspring").getJSONArray("members"),selected=row.getJSONObject("selected").getJSONArray("members"),parent=new JSONArray();
     if(merged.size()!=2*n||child.size()!=n||selected.size()!=n)throw new IllegalStateException("Unexpected stage size");Map<String,Integer> remove=counts(child);
     for(Object m:merged){String k=key((JSONObject)m);int q=remove.getOrDefault(k,0);if(q>0)remove.put(k,q-1);else parent.add(JSON.parseObject(((JSONObject)m).toJSONString()));}
     for(int q:remove.values())if(q!=0)throw new IllegalStateException("Offspring missing from merged snapshot");if(parent.size()!=n)throw new IllegalStateException("Parent cardinality mismatch");
     if(previousSelected!=null&&!counts(parent).equals(counts(previousSelected)))throw new IllegalStateException("Parent differs from previous selected population");
     List<int[]> guides=new ArrayList<>();if(generation>1){Path prior=guidance.resolve(String.format(Locale.ROOT,"window-%04d.json",generation-1));if(Files.exists(prior))for(Object s:FilesIO.object(prior).getJSONArray("selected"))guides.add(((JSONObject)s).getJSONObject("solution").getObject("chromosome",int[].class));}
     Quality.Normalization normal=row.getObject("normalization",Quality.Normalization.class);JSONObject account=RuntimeTrace.account(records(parent),records(child),records(selected),guides,normal),obs=JSON.parseObject(observed.get(count));
     close(account.getDoubleValue("parentHv"),obs.getDoubleValue("parentHv"));close(account.getDoubleValue("unionHv"),obs.getDoubleValue("unionHv"));if(count>0)close(account.getDoubleValue("parentHv"),previous);
     row.putAll(account);row.put("parent",parentSnapshot(parent));row.put("parentSnapshotNormalization","Original P exactly recovered by multiset subtraction of recorded Q from in-place merged P+Q; raw audited file retained unchanged");
     writer.write(row.toJSONString());writer.newLine();previous=account.getDoubleValue("selectedHv");previousSelected=selected;count++;
    }
   }
   if(count!=run.getIntValue("completedGenerations"))throw new IllegalStateException("Missing generations");close(previous,result.getDoubleValue("hv"));JSONObject p=new JSONObject();p.put("seed",seed);p.put("generations",count);p.put("source",raw.toString());p.put("sourceSha256",rawHash);p.put("normalized",out.toString());p.put("normalizedSha256",FilesIO.digest(Files.readAllBytes(out)));p.put("allParentCountsAndPreviousSelectedMultisetsVerified",true);p.put("allParentAndUnionHvMatchIndependentObserver",true);proof.add(p);System.out.println("NORMALIZED "+seed+" "+count);
  }
  JSONObject manifest=new JSONObject();manifest.put("method","Exact multiset P=(recorded merged P+Q)-recorded Q, including duplicate multiplicities; original parent list is sorted in-place by library and must not be recovered by position");manifest.put("rawAuditsUnchanged",true);manifest.put("runs",proof);FilesIO.write(dest.resolve("normalization-manifest.json"),manifest);
 }
}
