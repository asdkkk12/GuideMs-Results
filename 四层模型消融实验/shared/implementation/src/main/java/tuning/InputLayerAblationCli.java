package tuning;

import GA.PopulationSizing;
import com.alibaba.fastjson2.*;
import com.debacharya.nsgaii.Service;
import com.debacharya.nsgaii.datastructure.Chromosome;
import java.nio.file.*;
import java.util.*;

/** One isolated JVM per input-layer trial. Full-model evaluation happens only after selection. */
public final class InputLayerAblationCli {
    public static final String VERSION="four-input-layer-nsga2-v1";
    public static void main(String[] args)throws Exception {
        if(args.length!=8)throw new IllegalArgumentException("INPUT ARM SEED N G NORMALIZATION|- OUTPUT CALIBRATION");
        Path input=Paths.get(args[0]).toAbsolutePath(),out=Paths.get(args[6]);String arm=args[1];
        long seed=Long.parseLong(args[2]);int n=Integer.parseInt(args[3]),g=Integer.parseInt(args[4]);
        boolean calibration=Boolean.parseBoolean(args[7]);
        if(calibration!=(seed==11))throw new IllegalArgumentException("Calibration uses seed 11; formal seeds are distinct");
        if(Files.exists(out.resolve("run.json")))throw new IllegalArgumentException("Existing trial result: "+out);
        long start=System.nanoTime();ModelLoader.load(input);
        PopulationSizing.Result sizing=PopulationSizing.calculate();
        if(n!=sizing.N)throw new IllegalArgumentException("All arms must use the full-input formula size: "+sizing.N);
        String inputHash=FilesIO.inputHash(input);JSONObject fullStructure=JSON.parseObject(JSON.toJSONString(ModelLoader.structure()));
        JSONObject mask=InputLayerMask.apply(arm);FilesIO.write(out.resolve("search-model.json"),mask);
        RunConfig config=new RunConfig("input-layer-"+arm,n,g,.7,.5);config.populationSizing="legacy-fixed";config.seed=seed;
        RunResult search=new SearchRunner().run(config);
        Quality.Normalization normalization;
        if(calibration) {
            if(!"-".equals(args[5]))throw new IllegalArgumentException("Calibration cannot read a formal normalization");
            normalization=Quality.fit(Collections.singletonList(search));
            JSONObject norm=new JSONObject();norm.put("arm",arm);norm.put("inputHash",inputHash);norm.put("calibrationSeed",seed);
            norm.put("config",config);norm.put("normalization",normalization);norm.put("protocolVersion",VERSION);
            norm.put("implementationHash",FilesIO.inputHash(Paths.get("src/main/java")));
            FilesIO.write(out.resolve("normalization.json"),norm);
        } else {
            JSONObject frozen=FilesIO.object(Paths.get(args[5]));
            if(!arm.equals(frozen.getString("arm")) || !inputHash.equals(frozen.getString("inputHash")) ||
               !VERSION.equals(frozen.getString("protocolVersion")) || frozen.getLongValue("calibrationSeed")!=11 ||
               !FilesIO.inputHash(Paths.get("src/main/java")).equals(frozen.getString("implementationHash")))
                throw new IllegalArgumentException("Calibration binding mismatch");
            RunConfig original=frozen.getObject("config",RunConfig.class);
            if(!ExperimentConfig.sameParameters(original,config))throw new IllegalArgumentException("Calibration parameters differ");
            normalization=frozen.getObject("normalization",Quality.Normalization.class);
        }
        // Freeze representative BEFORE restoring the full model; no evaluation-side selection.
        RunResult.SolutionRecord selected=Quality.representative(search.front,normalization);
        if(selected==null)throw new IllegalStateException("No search representative");
        int[] chosen=selected.chromosome.clone();
        JSONObject result=new JSONObject();result.put("protocolVersion",VERSION);result.put("arm",arm);result.put("seed",seed);
        result.put("calibration",calibration);result.put("config",config);result.put("inputHash",inputHash);
        result.put("implementationHash",FilesIO.inputHash(Paths.get("src/main/java")));
        result.put("populationBasis",sizing);result.put("populationPolicy","fixed across arms from full-input PDF formula");
        result.put("searchModelSha256",FilesIO.hash(mask.toJSONString()));result.put("search",search);
        result.put("representativeSelection","minimum masked-metric normalized Euclidean distance; per-arm seed-11 calibration; lexicographic tie break");
        result.put("maskedRepresentative",selected);result.put("searchNormalization",normalization);
        result.put("selectionCompletedBeforeFullEvaluation",true);
        ModelLoader.load(input);
        if(!inputHash.equals(FilesIO.inputHash(input)))throw new IllegalStateException("Input changed during trial");
        Chromosome evaluated=SearchRunner.chromosome(chosen);Service.calculateObjectiveValues(evaluated,SearchRunner.objectives());
        RunResult.SolutionRecord full=SearchRunner.record(evaluated);
        if(!Arrays.equals(chosen,full.chromosome))throw new IllegalStateException("Evaluation changed partition");
        for(double v:full.metrics)if(!Double.isFinite(v))throw new IllegalStateException("Non-finite full-model metric");
        result.put("representative",full);result.put("evaluationModel",fullStructure);result.put("metricVersion",SearchRunner.METRICS);
        result.put("originalForcedGroupsValid",GuidanceEvidence.groupsValid(chosen));
        int violations=0;
        for(List<Integer> group:GA.DiagramParser.instancegetRelatedEntity) {
            boolean split=false;for(int entity:group)if(chosen[GA.DiagramParser.numofUC+entity]!=chosen[GA.DiagramParser.numofUC+group.get(0)])split=true;
            if(split)violations++;
        }
        result.put("originalForcedGroupViolations",violations);
        result.put("wallMillis",(System.nanoTime()-start)/1e6);result.put("status","success");
        FilesIO.write(out.resolve("run.json"),result);
        System.out.println(arm+" seed="+seed+" metrics="+Arrays.toString(full.metrics));
    }
}
