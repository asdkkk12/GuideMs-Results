package tuning;

import GA.DiagramParser;
import Evaluation.PaperMetrics;
import com.alibaba.fastjson2.*;
import java.util.*;

/** Information ablation: stable anonymous decision slots, no deleted partition variables. */
public final class InputLayerMask {
    public static final String VERSION="input-layer-mask-v1";
    public static final List<String> ARMS=Collections.unmodifiableList(Arrays.asList(
        "full","without-usecases","without-entities","without-operations","without-actors"));
    private InputLayerMask() {}

    public static JSONObject apply(String arm) {
        if(!ARMS.contains(arm))throw new IllegalArgumentException("Unknown input ablation: "+arm);
        JSONObject metadata=JSON.parseObject(JSON.toJSONString(MetricMetadata.snapshot()));
        Map<String,Set<String>> attributes=new TreeMap<>();
        metadata.getJSONObject("entityAttributeNames").forEach((name,values)->
            attributes.put(name,new TreeSet<>(((JSONArray)values).toJavaList(String.class))));
        Set<String> relations=new TreeSet<>(metadata.getJSONArray("useCaseScenarioPairs").toJavaList(String.class));
        int u=DiagramParser.numofUC,e=DiagramParser.numofEntity;

        if("without-usecases".equals(arm)) {
            DiagramParser.instancegetPostoUC=new HashMap<>();DiagramParser.instancegetUCPos=new HashMap<>();
            for(int i=0;i<u;i++){String name="anonymous_uc_"+i;DiagramParser.instancegetPostoUC.put(i,name);DiagramParser.instancegetUCPos.put(name,i);}
            DiagramParser.instancegetUCtoOp=emptyUseCaseMap();
            DiagramParser.instancegetActortoUC=new HashMap<>();relations.clear();clearUseCaseEntity();
        } else if("without-entities".equals(arm)) {
            DiagramParser.instancegetPostoEntity=new HashMap<>();DiagramParser.instancegetEntityPos=new HashMap<>();
            attributes.clear();
            for(int i=0;i<e;i++){String name="anonymous_entity_"+i;DiagramParser.instancegetPostoEntity.put(i,name);DiagramParser.instancegetEntityPos.put(name,i);attributes.put(name,new TreeSet<>());}
            DiagramParser.entities=new HashSet<>(attributes.keySet());
            DiagramParser.instancegetEtoE=zeros(e,e);DiagramParser.instancegetRelatedEntity=new ArrayList<>();
            HashMap<String,HashSet<String>> ops=new HashMap<>();
            for(String op:DiagramParser.instancegetOPstoEntity.keySet())ops.put(op,new HashSet<>());
            DiagramParser.instancegetOPstoEntity=ops;clearUseCaseEntity();
        } else if("without-operations".equals(arm)) {
            DiagramParser.instancegetUCtoOp=emptyUseCaseMap();DiagramParser.instancegetOPstoEntity=new HashMap<>();
            // UC–entity access was derived through operations: retaining it would leak the removed layer.
            clearUseCaseEntity();
        } else if("without-actors".equals(arm)) {
            DiagramParser.instancegetActortoUC=new HashMap<>();
        }
        // Prevent an original derived matrix from retaining a masked dependency.
        DiagramParser.DataSet=zeros(u,u);
        for(int i=0;i<u;i++)for(int j=0;j<u;j++) {
            double dot=0,a=0,b=0;
            for(int k=0;k<e;k++){double x=DiagramParser.instancegetUCtoE.get(i)[k],y=DiagramParser.instancegetUCtoE.get(j)[k];dot+=x*y;a+=x*x;b+=y*y;}
            double value=a==0||b==0?0:.5*dot/Math.sqrt(a*b);
            String x=DiagramParser.instancegetPostoUC.get(i),y=DiagramParser.instancegetPostoUC.get(j);
            for(Set<String> calls:DiagramParser.instancegetActortoUC.values())if(calls.contains(x)&&calls.contains(y)){value+=.2;break;}
            if(relations.contains(PaperMetrics.pair(x,y)))value+=.3;
            DiagramParser.DataSet.get(i)[j]=value;
        }
        PaperMetrics.initialize(attributes,relations);
        JSONObject evidence=new JSONObject();evidence.put("version",VERSION);evidence.put("arm",arm);
        evidence.put("decisionUseCaseSlots",u);evidence.put("decisionEntitySlots",e);
        evidence.put("useCases",DiagramParser.instancegetPostoUC);evidence.put("entities",DiagramParser.instancegetPostoEntity);
        evidence.put("actorUseCases",DiagramParser.instancegetActortoUC);evidence.put("useCaseOperations",DiagramParser.instancegetUCtoOp);
        evidence.put("operationEntities",DiagramParser.instancegetOPstoEntity);evidence.put("useCaseEntities",DiagramParser.instancegetUCtoEntity);
        evidence.put("useCaseEntityMatrix",DiagramParser.instancegetUCtoE);evidence.put("entityEntityMatrix",DiagramParser.instancegetEtoE);
        evidence.put("forcedEntityGroups",DiagramParser.instancegetRelatedEntity);evidence.put("entityAttributes",attributes);
        evidence.put("scenarioPairs",relations);evidence.put("derivedUseCaseSimilarity",DiagramParser.DataSet);
        evidence.put("limitations","Anonymous decision-slot counts are retained; this is information masking, not node deletion.");
        return JSON.parseObject(evidence.toJSONString());
    }
    private static void clearUseCaseEntity(){DiagramParser.instancegetUCtoEntity=emptyUseCaseMap();DiagramParser.instancegetUCtoE=zeros(DiagramParser.numofUC,DiagramParser.numofEntity);}
    private static HashMap<String,HashSet<String>> emptyUseCaseMap(){HashMap<String,HashSet<String>> out=new HashMap<>();for(String name:DiagramParser.instancegetPostoUC.values())out.put(name,new HashSet<>());return out;}
    private static ArrayList<double[]> zeros(int rows,int columns){ArrayList<double[]> out=new ArrayList<>();for(int i=0;i<rows;i++)out.add(new double[columns]);return out;}
}
