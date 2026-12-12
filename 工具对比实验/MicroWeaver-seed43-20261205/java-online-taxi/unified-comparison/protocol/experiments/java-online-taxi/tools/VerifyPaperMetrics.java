import GA.DiagramParser;
import Evaluation.PaperMetrics;
import com.alibaba.fastjson.JSON;
import com.alibaba.fastjson.JSONObject;
import java.nio.file.*;
import java.util.*;

/** Reuse the actual UnifyMS evaluator on the adapter's common graph. */
public class VerifyPaperMetrics {
 public static void main(String[] args)throws Exception {
  JSONObject model=JSON.parseObject(Files.readString(Path.of(args[0]))), partitions=JSON.parseObject(Files.readString(Path.of(args[1])));
  JSONObject entities=model.getJSONObject("entities"), operations=model.getJSONObject("operations");
  List<String> services=new ArrayList<>(partitions.keySet()), names=new ArrayList<>(entities.keySet());Collections.sort(services);Collections.sort(names);
  Map<String,Integer> assignment=new HashMap<>();
  for(int s=0;s<services.size();s++)for(Object c:partitions.getJSONArray(services.get(s)))if(assignment.put(c.toString(),s)!=null)throw new IllegalArgumentException("duplicate class");
  int k=services.size(),n=names.size();
  DiagramParser.numofUC=k;DiagramParser.numofEntity=n;
  DiagramParser.instancegetPostoUC=new HashMap<>();DiagramParser.instancegetPostoEntity=new HashMap<>();
  DiagramParser.instancegetUCtoOp=new HashMap<>();DiagramParser.instancegetOPstoEntity=new HashMap<>();DiagramParser.instancegetActortoUC=new HashMap<>();
  DiagramParser.instancegetUCtoE=new ArrayList<>();DiagramParser.instancegetEtoE=new ArrayList<>();
  Map<String,Set<String>> attributes=new HashMap<>();ArrayList<ArrayList<Integer>> uc=new ArrayList<>(),en=new ArrayList<>();
  for(int s=0;s<k;s++){String u="service"+s;DiagramParser.instancegetPostoUC.put(s,u);DiagramParser.instancegetUCtoOp.put(u,new HashSet<>());DiagramParser.instancegetUCtoE.add(new double[n]);uc.add(new ArrayList<>(Arrays.asList(s)));en.add(new ArrayList<>());}
  for(int e=0;e<n;e++){String name=names.get(e);JSONObject row=entities.getJSONObject(name);DiagramParser.instancegetPostoEntity.put(e,name);DiagramParser.instancegetEtoE.add(new double[n]);attributes.put(name,new HashSet<>(row.getJSONArray("attributes").toJavaList(String.class)));en.get(assignment.get(row.getString("class"))).add(e);}
  for(String op:operations.keySet()){JSONObject row=operations.getJSONObject(op);int s=assignment.get(row.getString("class"));Set<String> accessed=new HashSet<>(row.getJSONArray("entities").toJavaList(String.class));DiagramParser.instancegetOPstoEntity.put(op,new HashSet<>(accessed));DiagramParser.instancegetUCtoOp.get("service"+s).add(op);for(String entity:accessed)DiagramParser.instancegetUCtoE.get(s)[names.indexOf(entity)]=1;}
  for(Object pair:model.getJSONArray("entityRelations")){List<?> edge=(List<?>)pair;DiagramParser.instancegetEtoE.get(names.indexOf(edge.get(0)))[names.indexOf(edge.get(1))]=1;}
  PaperMetrics.initialize(attributes,new HashSet<>());double[] result=PaperMetrics.evaluate(uc,en);
  JSONObject out=new JSONObject(true);for(int i=0;i<4;i++)out.put(new String[]{"IFN","CHD","CMQ","Instability"}[i],result[i]);out.put("evaluator",PaperMetrics.VERSION);
  Files.writeString(Path.of(args[2]),out.toJSONString());System.out.println(out.toJSONString());
 }
}
