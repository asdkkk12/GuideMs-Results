package tuning;

import com.alibaba.fastjson2.*;
import java.nio.file.*;
import java.util.*;

/** Fresh four-arm studies; deliberately independent of historical compatibility modes. */
public final class FourArmAblationCli {
    public static final String VERSION="fresh-four-arm-v1";
    private static void require(boolean value,String message){if(!value)throw new IllegalArgumentException(message);}
    public static void main(String[] args)throws Exception {
        require(args.length==5,"CONFIG CALIBRATION SELECTION ARM SEED");
        Path configPath=Paths.get(args[0]).toAbsolutePath();
        ExperimentConfig cfg=FilesIO.read(configPath,ExperimentConfig.class);cfg.validate();
        require(cfg.systems.size()==1,"One system per study");
        Path input=configPath.getParent().resolve(cfg.systems.get(0).input).normalize();
        String hash=FilesIO.inputHash(input),code=FilesIO.inputHash(Paths.get("src/main/java"));
        JSONObject cal=FilesIO.object(Paths.get(args[1])),selection=FilesIO.object(Paths.get(args[2]));
        JSONObject identity=JSON.parseObject(JSON.toJSONString(cfg));identity.put("implementationHash",code);
        String binding=FilesIO.hash(identity.toJSONString());
        require(hash.equals(cal.getString("inputHash")) && SearchRunner.METRICS.equals(cal.getString("metricVersion")),"Input/metric mismatch");
        require(binding.equals(cal.getString("binding")),"Calibration/config/code binding mismatch");
        require(binding.equals(selection.getString("binding")) && hash.equals(selection.getString("inputHash")) && "success".equals(selection.getString("status")) && "jev".equals(selection.getString("selector")),"Valid fresh JEV selection required");
        require(FilesIO.hash(cal.toJSONString()).equals(selection.getString("evidenceHash")),"Selection/calibration mismatch");
        String arm=args[3];long seed=Long.parseLong(args[4]);
        require(Arrays.asList("full","without-offline","without-probability","without-guidance").contains(arm),"Unknown arm");
        require(cfg.validationSeeds.contains(seed),"Unknown seed");
        Path directory=configPath.getParent().resolve("arms").resolve(arm).resolve("seed-"+seed);
        require(!Files.exists(directory),"Fresh trial directory required");Files.createDirectories(directory);
        ModelLoader.load(input);
        RunConfig c=JSON.parseObject(JSON.toJSONString(cfg.candidate("without-offline".equals(arm)?"C0":selection.getString("choice"))),RunConfig.class);c.seed=seed;c.evaluationBudget=0;
        OnlineControlOptions online=JSON.parseObject(JSON.toJSONString(cfg.onlineControl),OnlineControlOptions.class);online.mode="without-probability".equals(arm)?"off":"jev";online.monitor=true;
        GuidanceOptions guide=JSON.parseObject(JSON.toJSONString(cfg.guidance),GuidanceOptions.class);guide.mode="without-guidance".equals(arm)?"off":"jev";
        Quality.Normalization norm=cal.getObject("normalization",Quality.Normalization.class);
        JSONObject context=new JSONObject();context.put("inputHash",hash);context.put("implementationHash",code);context.put("calibrationSha256",FilesIO.inputHash(Paths.get(args[1])));
        JSONObject manifest=new JSONObject();manifest.putAll(context);manifest.put("arm",arm);manifest.put("seed",seed);manifest.put("config",c);manifest.put("normalization",norm);manifest.put("onlineControl",online);manifest.put("guidance",guide);manifest.put("protocolVersion",VERSION);manifest.put("selectionSha256",FilesIO.inputHash(Paths.get(args[2])));manifest.put("configSha256",FilesIO.inputHash(configPath));
        FilesIO.write(directory.resolve("manifest.json"),manifest);
        long start=System.nanoTime();
        OnlineControlSession control=new OnlineControlSession(online,norm,c,directory.resolve("audit"),context,"jev".equals(online.mode)?new OnlineJevClient(cfg.jev,online.requestTimeoutMillis,System.getenv("TYPESAFE_API_KEY")):null);
        GuidanceSession guides=guide.enabled()?new GuidanceSession(guide,norm,c,directory.resolve("guidance"),context,new GuidanceEvidence(hash),t->GuidanceClients.generate(guide,t),e->GuidanceClients.choose(cfg.jev,e)):null;
        RunResult result=new SearchRunner().run(c,control,guides);result.inputHash=hash;result.taskKey=GuidanceSession.hash(manifest);result.structure=ModelLoader.structure();result.workerMillis=(System.nanoTime()-start)/1e6;
        require(result.completedGenerations==c.generations,"Incomplete run");
        if(arm.equals("without-probability"))require(((Number)result.onlineControl.get("requestCount")).intValue()==0,"Disabled probability called");
        if(arm.equals("without-guidance"))require(result.guidance==null && result.guidanceEvaluations==0,"Disabled guidance called");
        JSONObject out=JSON.parseObject(JSON.toJSONString(Quality.evaluate(result,norm)));out.put("run",result);out.put("arm",arm);out.put("protocolVersion",VERSION);FilesIO.write(directory.resolve("run.json"),out);
        System.out.println(arm+" seed="+seed+" HV="+out.get("hv"));
    }
}
