import tuning.*;
import com.alibaba.fastjson2.*;
import com.debacharya.nsgaii.Service;
import com.debacharya.nsgaii.datastructure.Chromosome;
import java.nio.file.*;
import java.util.*;
public class FourArmResultAudit {
 static void check(boolean b,String msg){if(!b)throw new IllegalStateException(msg);}
 static void near(double a,double b,String msg){check(Math.abs(a-b)<1e-10,msg+" "+a+" != "+b);}
 public static void main(String[] args)throws Exception{
  Path root=Paths.get(args[0]);JSONObject cal=FilesIO.object(root.resolve("experiment/Trainticket/calibration.json"));Quality.Normalization norm=cal.getObject("normalization",Quality.Normalization.class);ModelLoader.load(root.resolve("shared/Trainticket.remodel"));
  int rows=0,runs=0;
  for(String arm:Arrays.asList("full","without-offline","without-probability","without-guidance"))for(int seed:new int[]{101,103,107,109,113,127,131,137,139,149}){
   Path file=root.resolve("arms/"+arm+"/seed-"+seed+"/run.json");if(!Files.exists(file) && args.length>1)continue;JSONObject out=FilesIO.object(file);RunResult run=JSON.parseObject(out.getJSONObject("run").toJSONString(),RunResult.class);
   for(RunResult.SolutionRecord s:run.population){check(SearchRunner.valid(s.chromosome),"Invalid chromosome");Chromosome c=SearchRunner.chromosome(s.chromosome);Service.calculateObjectiveValues(c,SearchRunner.objectives());RunResult.SolutionRecord actual=SearchRunner.record(c);for(int i=0;i<5;i++)near(s.metrics[i],actual.metrics[i],file+" metric "+i);rows++;}
   near(out.getDoubleValue("hv"),Quality.hv(run.front,norm),"HV");RunResult.SolutionRecord rep=Quality.representative(run.front,norm);check(Arrays.equals(rep.chromosome,out.getJSONObject("representative").getObject("chromosome",int[].class)),"Representative mismatch");
   Set<String> actual=new HashSet<>(),saved=new HashSet<>();for(RunResult.SolutionRecord s:Quality.front(run.population))actual.add(Arrays.toString(s.chromosome));for(RunResult.SolutionRecord s:run.front)saved.add(Arrays.toString(s.chromosome));check(actual.equals(saved),"Front mismatch");runs++;
  }
  JSONObject result=new JSONObject();result.put("status","success");result.put("runs",runs);result.put("partial",args.length>1);result.put("recomputedPopulationRecords",rows);result.put("metricVersion",SearchRunner.METRICS);FilesIO.write(root.resolve(args.length>1?"report/partial-metric-audit.json":"report/independent-metric-audit.json"),result);System.out.println(result);
 }
}
