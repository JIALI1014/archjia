// ArchJIA .NET Framework adapter. All document API calls run in ExternalEvent.Execute.
// Independently implemented; no third-party JSON dependency or original bridge DLL.
using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Collections;
using System.Collections.Generic;
using System.Collections.Concurrent;
using System.Threading;
using System.Net;
using System.Net.Sockets;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Web.Script.Serialization;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;

namespace ArchJIA.Revit
{
    public sealed class BridgeApplication : IExternalApplication
    {
        NativeBridge bridge;
        static void StartupReceipt(string state,Exception error=null)
        {
            try { File.WriteAllText(Path.Combine(Path.GetDirectoryName(typeof(BridgeApplication).Assembly.Location),"startup-"+Process.GetCurrentProcess().Id+".json"),new JavaScriptSerializer().Serialize(new {state=state,process_id=Process.GetCurrentProcess().Id,observed_at=DateTime.UtcNow,error_type=error==null?null:error.GetType().FullName,error=error==null?null:error.Message})); }
            catch { }
        }
        public Result OnStartup(UIControlledApplication application)
        {
            string path=Environment.GetEnvironmentVariable("ARCHJIA_BRIDGE_CONFIG");
            if(String.IsNullOrEmpty(path)) path=Path.Combine(Path.GetDirectoryName(typeof(BridgeApplication).Assembly.Location),"bridge.json");
            StartupReceipt("initializing");
            if(!File.Exists(path)){StartupReceipt("configuration_missing");return Result.Succeeded;}
            try { bridge=new NativeBridge(path);bridge.Attach(ExternalEvent.Create(bridge));bridge.Start();StartupReceipt("listening");return Result.Succeeded; }
            catch(Exception error) { if(bridge!=null)bridge.Dispose();Trace.WriteLine("ArchJIA: "+error.GetType().Name);StartupReceipt("failed",error);return Result.Failed; }
        }
        public Result OnShutdown(UIControlledApplication application) { if(bridge!=null)bridge.Dispose();return Result.Succeeded; }
    }
    sealed class BridgeFailure : Exception
    {
        public readonly string Code;
        public BridgeFailure(string code,string message):base(message){Code=code;}
    }
    sealed class Work
    {
        public readonly Dictionary<string,object> Request;
        public readonly DateTime Deadline;
        public readonly object Gate=new object();
        public readonly ManualResetEvent Done=new ManualResetEvent(false);
        public bool Started,Cancelled;
        public object Reply;
        public Work(Dictionary<string,object> request,int timeout){Request=request;Deadline=DateTime.UtcNow.AddSeconds(timeout);}
    }
    sealed class Warnings : IFailuresPreprocessor
    {
        public readonly List<string> Messages=new List<string>();
        public FailureProcessingResult PreprocessFailures(FailuresAccessor failures)
        {
            bool error=false;
            foreach(FailureMessageAccessor entry in failures.GetFailureMessages())
            {
                Messages.Add(entry.GetDescriptionText());
                if(entry.GetSeverity()==FailureSeverity.Warning)failures.DeleteWarning(entry);else error=true;
            }
            return error?FailureProcessingResult.ProceedWithRollBack:FailureProcessingResult.Continue;
        }
    }
    public sealed class NativeBridge : IExternalEventHandler,IDisposable
    {
        const string Protocol="archjia.bridge/1";
        readonly string token,claimRoot;
        readonly TcpListener listener;
        readonly ConcurrentQueue<Work> queue=new ConcurrentQueue<Work>();
        readonly HashSet<string> seen=new HashSet<string>();
        readonly object seenGate=new object();
        readonly Semaphore slots=new Semaphore(8,8);
        ExternalEvent external;
        volatile bool running;
        int queued;
        static readonly int Pid=Process.GetCurrentProcess().Id;
        static readonly HashSet<string> Reads=new HashSet<string>{"bridge_status","get_document_info","get_scene_info","get_selection","list_element_types"};
        static JavaScriptSerializer Json(){return new JavaScriptSerializer{MaxJsonLength=16*1024*1024,RecursionLimit=128};}
        static Dictionary<string,object> Map(object value){var map=value as Dictionary<string,object>;if(map==null)throw new BridgeFailure("INVALID_ARGUMENT","Expected a JSON object");return map;}
        static object Get(Dictionary<string,object> value,string key,object fallback=null){object item;return value.TryGetValue(key,out item)?item:fallback;}
        static string Text(Dictionary<string,object> map,string key,string fallback=""){object value=Get(map,key,fallback);if(!(value is string))throw new BridgeFailure("INVALID_ARGUMENT",key+" must be a string");return (string)value;}
        static double Number(object value){if(value==null || value is bool || value is string)throw new BridgeFailure("INVALID_ARGUMENT","Expected a finite number");double n=Convert.ToDouble(value);if(Double.IsNaN(n)||Double.IsInfinity(n))throw new BridgeFailure("INVALID_ARGUMENT","Expected a finite number");return n;}
        static object[] ArrayValue(Dictionary<string,object> map,string key){object[] items=Get(map,key) as object[];if(items==null)throw new BridgeFailure("INVALID_ARGUMENT",key+" must be an array");return items;}
        static Dictionary<string,object> Data(params object[] items){var result=new Dictionary<string,object>();for(int i=0;i<items.Length;i+=2)result[(string)items[i]]=items[i+1];return result;}
        static string Hash(string value){using(var hash=SHA256.Create())return BitConverter.ToString(hash.ComputeHash(Encoding.UTF8.GetBytes(value))).Replace("-","").ToLowerInvariant();}
        static bool Same(string a,string b){int mismatch=a.Length^b.Length;for(int i=0;i<Math.Max(a.Length,b.Length);i++)mismatch|=(i<a.Length?a[i]:0)^(i<b.Length?b[i]:0);return mismatch==0;}
        static object Error(string id,string code,string message){return Data("protocol",Protocol,"request_id",id,"ok",false,"error",Data("code",code,"message",message));}
        public NativeBridge(string path)
        {
            var config=Map(Json().DeserializeObject(File.ReadAllText(path,Encoding.UTF8)));
            if(Text(config,"protocol")!=Protocol)throw new BridgeFailure("CONFIG_PROTOCOL","Protocol mismatch");
            var endpoint=Map(Get(Map(Get(config,"endpoints")),"revit"));
            if(Text(endpoint,"host")!="127.0.0.1")throw new BridgeFailure("CONFIG_HOST","Only loopback is allowed");
            int port=Convert.ToInt32(Number(Get(endpoint,"port")));if(port<1024||port>65535)throw new BridgeFailure("CONFIG_PORT","Invalid port");
            string tokenFile=Text(config,"token_file");token=File.ReadAllText(tokenFile,Encoding.UTF8).Trim();
            if(token.Length!=64||token.Any(c=>!Uri.IsHexDigit(c)))throw new BridgeFailure("CONFIG_TOKEN","Expected a private 64 hex token");
            claimRoot=Path.Combine(Path.GetDirectoryName(Path.GetFullPath(tokenFile)),"write-claims","revit");
            listener=new TcpListener(IPAddress.Loopback,port);
        }
        public void Attach(ExternalEvent value){external=value;}
        public void Start(){if(external==null)throw new InvalidOperationException("ExternalEvent is required");listener.Start(8);running=true;var thread=new Thread(Accept);thread.IsBackground=true;thread.Start();}
        void Accept()
        {
            while(running)try { var client=listener.AcceptTcpClient();if(!slots.WaitOne(0)){client.Close();continue;}ThreadPool.QueueUserWorkItem(unused=>Serve(client)); }
            catch(SocketException){if(!running)break;}catch(ObjectDisposedException){break;}
        }
        void Serve(TcpClient client)
        {
            string id=null;object reply=null;
            using(client)try
            {
                client.ReceiveTimeout=5000;client.SendTimeout=5000;
                var stream=client.GetStream();var bytes=new MemoryStream();int n;
                while((n=stream.ReadByte())>=0&&n!=10){bytes.WriteByte((byte)n);if(bytes.Length>1024*1024)throw new BridgeFailure("REQUEST_LIMIT","Request exceeds 1 MiB");}
                if(n!=10)throw new BridgeFailure("INCOMPLETE_REQUEST","Expected newline-terminated request");
                var request=Map(Json().DeserializeObject(new UTF8Encoding(false,true).GetString(bytes.ToArray())));id=Text(request,"request_id");
                if(id.Length<8||id.Length>80||id.Any(c=>!Char.IsLetterOrDigit(c)&&c!='_'&&c!='-'))throw new BridgeFailure("REQUEST_ID","Invalid unique request ID");
                if(Text(request,"protocol")!=Protocol)throw new BridgeFailure("PROTOCOL_MISMATCH","Protocol mismatch");
                if(!Same(Text(request,"token"),token))throw new BridgeFailure("AUTH_FAILED","Authentication failed");
                var args=Map(Get(request,"params"));int timeout=Convert.ToInt32(Number(Get(request,"timeout_seconds",Get(args,"timeout_seconds",60))));
                if(timeout<1||timeout>3600)throw new BridgeFailure("INVALID_TIMEOUT","Timeout must be 1..3600 seconds");
                lock(seenGate){if(seen.Contains(id))throw new BridgeFailure("REQUEST_REPLAY","Request already accepted");if(seen.Count>=10000)throw new BridgeFailure("SESSION_REQUEST_LIMIT","Complete the session before restarting");seen.Add(id);}
                if(Interlocked.Increment(ref queued)>32){Interlocked.Decrement(ref queued);throw new BridgeFailure("HOST_BUSY","Queue is full; execution did not start");}
                var work=new Work(request,timeout);queue.Enqueue(work);
                if(external.Raise()==ExternalEventRequest.Denied){lock(work.Gate)work.Cancelled=true;throw new BridgeFailure("HOST_BUSY","ExternalEvent was denied");}
                if(work.Done.WaitOne(TimeSpan.FromSeconds(timeout)))reply=work.Reply;
                else lock(work.Gate){if(work.Started)reply=Error(id,"UNKNOWN_OUTCOME","Host execution started; inspect outcome and do not replay");else{work.Cancelled=true;reply=Error(id,"EXECUTION_NOT_STARTED","Request expired before execution");}}
            }
            catch(BridgeFailure error){reply=Error(id,error.Code,error.Message);}
            catch(Exception error){reply=Error(id,"INVALID_REQUEST",error.GetType().Name+": "+error.Message);}
            finally
            {
                try { string json=Json().Serialize(reply);if(Encoding.UTF8.GetByteCount(json)>16*1024*1024)json=Json().Serialize(Error(id,"RESPONSE_LIMIT","Execution may have completed; response too large"));byte[] output=Encoding.UTF8.GetBytes(json+"\n");client.GetStream().Write(output,0,output.Length); }catch(Exception){}
                slots.Release();
            }
        }
        static string Key(Document doc){return Hash(Pid+"\0"+doc.GetHashCode()+"\0"+doc.PathName);}
        static string Blocker(Document doc){if(doc.IsReadOnly)return "READ_ONLY";if(doc.IsFamilyDocument)return "FAMILY_DOCUMENT";if(doc.IsLinked)return "LINKED_DOCUMENT";if(doc.IsModifiable)return "TRANSACTION_ACTIVE";if(String.IsNullOrEmpty(doc.PathName)||!Path.IsPathRooted(doc.PathName)||!doc.PathName.EndsWith(".rvt",StringComparison.OrdinalIgnoreCase))return "SAVED_LOCAL_PROJECT_REQUIRED";return null;}
        static Dictionary<string,object> Info(Document doc){return Data("application","revit","process_id",Pid,"document_key",Key(doc),"document_runtime_id",doc.GetHashCode(),"runtime_id",doc.GetHashCode(),"path",doc.PathName,"title",doc.Title,"modified",doc.IsModified,"read_only",doc.IsReadOnly,"is_family_document",doc.IsFamilyDocument,"units","mm","mutation_ready",Blocker(doc)==null,"mutation_blocker",Blocker(doc));}
        void Check(Dictionary<string,object> request,Dictionary<string,object> args,Document doc)
        {
            if(!(Get(args,"confirmed") is bool)||!(bool)Get(args,"confirmed"))throw new BridgeFailure("CONFIRMATION_REQUIRED","confirmed:true is required");
            var expected=Map(Get(request,"expected"));if(Number(Get(expected,"process_id"))!=Pid||Text(expected,"document_key")!=Key(doc))throw new BridgeFailure("TARGET_CHANGED","Active process/document changed");
            if(Get(args,"expected_process_id")!=null&&Number(Get(args,"expected_process_id"))!=Pid||Get(args,"expected_document_runtime_id")!=null&&Number(Get(args,"expected_document_runtime_id"))!=doc.GetHashCode()||Get(args,"expected_document_path")!=null&&Text(args,"expected_document_path")!=doc.PathName)throw new BridgeFailure("TARGET_CHANGED","Explicit document binding changed");
            if(Blocker(doc)!=null)throw new BridgeFailure("DOCUMENT_NOT_WRITABLE",Blocker(doc));
            string task=Text(args,"task_id",Text(request,"request_id"));if(task.Length<8||task.Length>200)throw new BridgeFailure("TASK_ID","Invalid task ID");
            Directory.CreateDirectory(claimRoot);string claim=Path.Combine(claimRoot,Hash(task)+".json");
            try { using(var file=new FileStream(claim,FileMode.CreateNew,FileAccess.Write,FileShare.None)){byte[] data=Encoding.UTF8.GetBytes(Json().Serialize(Data("task_id",task,"process_id",Pid,"document_key",Key(doc),"phase","attempted")));file.Write(data,0,data.Length);file.Flush(true);} }
            catch(IOException){if(File.Exists(claim))throw new BridgeFailure("TASK_ALREADY_ATTEMPTED","Task has an existing write claim; do not replay");throw;}
        }
        public void Execute(UIApplication app)
        {
            Work work;while(queue.TryDequeue(out work))
            {
                Interlocked.Decrement(ref queued);string id=Text(work.Request,"request_id");
                lock(work.Gate){if(work.Cancelled||DateTime.UtcNow>work.Deadline){work.Reply=Error(id,"EXECUTION_NOT_STARTED","Request expired");work.Done.Set();continue;}work.Started=true;}
                try{if(app.ActiveUIDocument==null)throw new BridgeFailure("DOCUMENT_REQUIRED","Open a project first");var args=Map(Get(work.Request,"params"));Document doc=app.ActiveUIDocument.Document;string method=Text(work.Request,"method");if(!Reads.Contains(method))Check(work.Request,args,doc);object value=Dispatch(app,doc,method,args);work.Reply=Data("protocol",Protocol,"request_id",id,"ok",true,"result",value);}
                catch(BridgeFailure error){work.Reply=Error(id,error.Code,error.Message);}
                catch(Exception error){work.Reply=Error(id,"HOST_ERROR",error.GetType().Name+": "+error.Message);}
                work.Done.Set();
            }
        }
        static XYZ Point(object value){object[] array=value as object[];if(array==null||array.Length!=3)throw new BridgeFailure("INVALID_ARGUMENT","Expected a three-vector");return new XYZ(Number(array[0])/304.8,Number(array[1])/304.8,Number(array[2])/304.8);}
        static ElementId Id(Dictionary<string,object> args,string key){return new ElementId(Convert.ToInt32(Number(Get(args,key))));}
        static List<ElementId> Ids(Document doc,Dictionary<string,object> args){var ids=ArrayValue(args,"element_ids").Select(x=>new ElementId(Convert.ToInt32(Number(x)))).ToList();if(ids.Count<1||ids.Count>1000||ids.Any(x=>doc.GetElement(x)==null))throw new BridgeFailure("ELEMENT_NOT_FOUND","Expected existing element IDs");return ids;}
        static object Transactional(Document doc,string title,Func<Dictionary<string,object>> action)
        {
            if(doc.IsReadOnly||doc.IsModifiable||doc.IsFamilyDocument)throw new BridgeFailure("DOCUMENT_NOT_WRITABLE","Project is not writable");
            using(var tx=new Transaction(doc,title))
            {
                if(tx.Start()!=TransactionStatus.Started)throw new BridgeFailure("TRANSACTION_FAILED","Cannot start transaction");
                var warnings=new Warnings();var options=tx.GetFailureHandlingOptions();options.SetFailuresPreprocessor(warnings);options.SetClearAfterRollback(true);tx.SetFailureHandlingOptions(options);
                try{var result=action();if(tx.Commit()!=TransactionStatus.Committed)throw new BridgeFailure("TRANSACTION_FAILED","Transaction rolled back: "+String.Join("; ",warnings.Messages));result["warnings"]=warnings.Messages;return result;}
                catch{if(tx.GetStatus()==TransactionStatus.Started)tx.RollBack();throw;}
            }
        }
        static object Dispatch(UIApplication app,Document doc,string method,Dictionary<string,object> args)
        {
            switch(method)
            {
                case "bridge_status":return Data("protocol",Protocol,"version","0.3.1","process_id",Pid,"host_version",app.Application.VersionNumber,"document_read",true,"document",Info(doc));
                case "get_document_info":case "get_scene_info":return Info(doc);
                case "get_selection":return Data("element_ids",app.ActiveUIDocument.Selection.GetElementIds().Select(x=>x.IntegerValue).ToArray());
                case "list_element_types":
                    var categories=new Dictionary<string,BuiltInCategory>{{"wall",BuiltInCategory.OST_Walls},{"floor",BuiltInCategory.OST_Floors},{"door",BuiltInCategory.OST_Doors},{"window",BuiltInCategory.OST_Windows},{"column",BuiltInCategory.OST_StructuralColumns},{"beam",BuiltInCategory.OST_StructuralFraming}};BuiltInCategory category;if(!categories.TryGetValue(Text(args,"category"),out category))throw new BridgeFailure("CATEGORY_UNSUPPORTED","Unknown category");
                    return Data("types",new FilteredElementCollector(doc).OfCategory(category).WhereElementIsElementType().Select(x=>Data("element_id",x.Id.IntegerValue,"name",x.Name)).ToArray());
                case "create_level":return Transactional(doc,"ArchJIA level",()=>{Level level=Level.Create(doc,Number(Get(args,"elevation_mm"))/304.8);level.Name=Text(args,"name");return Data("element_id",level.Id.IntegerValue,"name",level.Name,"elevation_mm",level.Elevation*304.8);});
                case "create_wall":return Transactional(doc,"ArchJIA wall",()=>{var level=Id(args,"level_id");if(!(doc.GetElement(level) is Level))throw new BridgeFailure("LEVEL_NOT_FOUND","level_id is not a level");ElementId type=Get(args,"wall_type_id")!=null?Id(args,"wall_type_id"):new FilteredElementCollector(doc).OfClass(typeof(WallType)).Cast<WallType>().First(x=>x.Kind==WallKind.Basic).Id;double height=Number(Get(args,"height_mm"))/304.8;if(height<=0)throw new BridgeFailure("INVALID_ARGUMENT","Positive wall height required");Wall wall=Wall.Create(doc,Line.CreateBound(Point(Get(args,"start_mm")),Point(Get(args,"end_mm"))),type,level,height,0,false,Get(args,"structural",false) is bool&&(bool)Get(args,"structural",false));return Data("element_id",wall.Id.IntegerValue);});
                case "create_floor":return Transactional(doc,"ArchJIA floor",()=>{
                    Level level=doc.GetElement(Id(args,"level_id")) as Level;if(level==null)throw new BridgeFailure("LEVEL_NOT_FOUND","level_id is not a level");FloorType type=Get(args,"floor_type_id")!=null?doc.GetElement(Id(args,"floor_type_id")) as FloorType:new FilteredElementCollector(doc).OfClass(typeof(FloorType)).Cast<FloorType>().First(x=>!x.IsFoundationSlab);if(type==null)throw new BridgeFailure("TYPE_NOT_FOUND","floor_type_id is not a floor type");XYZ[] points=ArrayValue(args,"polygon_mm").Select(Point).ToArray();if(points.Length<3||points.Length>10000)throw new BridgeFailure("INVALID_ARGUMENT","Expected 3..10000 floor vertices");var curves=new CurveArray();for(int i=0;i<points.Length;i++)curves.Append(Line.CreateBound(points[i],points[(i+1)%points.Length]));
                    Floor floor;
                    var modern=typeof(Floor).GetMethod("Create",new Type[]{typeof(Document),typeof(IList<CurveLoop>),typeof(ElementId),typeof(ElementId)});
                    if(modern!=null){var loop=new CurveLoop();foreach(Curve curve in curves)loop.Append(curve);floor=(Floor)modern.Invoke(null,new object[]{doc,new List<CurveLoop>{loop},type.Id,level.Id});}
                    else {var old=doc.Create.GetType().GetMethod("NewFloor",new Type[]{typeof(CurveArray),typeof(FloorType),typeof(Level),typeof(bool)});if(old==null)throw new BridgeFailure("SDK_METHOD_UNSUPPORTED","No supported floor API in this SDK");floor=(Floor)old.Invoke(doc.Create,new object[]{curves,type,level,Get(args,"structural",false) is bool&&(bool)Get(args,"structural",false)});}
                    return Data("element_id",floor.Id.IntegerValue);});
                case "move_elements":return Transactional(doc,"ArchJIA move",()=>{var ids=Ids(doc,args);ElementTransformUtils.MoveElements(doc,ids,Point(Get(args,"translation_mm")));return Data("moved_element_ids",ids.Select(x=>x.IntegerValue).ToArray());});
                case "delete_elements":return Transactional(doc,"ArchJIA delete",()=>{var ids=doc.Delete(Ids(doc,args));return Data("deleted_element_ids",ids.Select(x=>x.IntegerValue).ToArray(),"includes_dependent_elements",true);});
                case "export_view":
                    string output=Text(args,"output_path");if(!Path.IsPathRooted(output)||!output.EndsWith(".png",StringComparison.OrdinalIgnoreCase)||File.Exists(output))throw new BridgeFailure("OUTPUT_PATH","Expected a new absolute PNG path");if(!Directory.Exists(Path.GetDirectoryName(output)))throw new BridgeFailure("OUTPUT_DIRECTORY","Create the parent directory first");int width=Convert.ToInt32(Number(Get(args,"width",2000)));if(width<320||width>4096)throw new BridgeFailure("INVALID_ARGUMENT","Width must be 320..4096");
                    string temporary=Path.Combine(Path.GetTempPath(),"ArchJIA-Revit",Guid.NewGuid().ToString("N"));Directory.CreateDirectory(temporary);
                    var image=new ImageExportOptions{FilePath=Path.Combine(temporary,"view"),ExportRange=ExportRange.VisibleRegionOfCurrentView,ZoomType=ZoomFitType.FitToPage,PixelSize=width,HLRandWFViewsFileType=ImageFileType.PNG,ShadowViewsFileType=ImageFileType.PNG};doc.ExportImage(image);string[] files=Directory.GetFiles(temporary,"*.png");if(files.Length!=1||new FileInfo(files[0]).Length<24)throw new BridgeFailure("EXPORT_FAILED","Expected one nonempty PNG");File.Move(files[0],output);return Data("output_path",output,"bytes",new FileInfo(output).Length,"sha256",FileHash(output));
                default:throw new BridgeFailure("METHOD_UNSUPPORTED","Unknown native method");
            }
        }
        static string FileHash(string path){using(var hash=SHA256.Create())using(var input=File.OpenRead(path))return BitConverter.ToString(hash.ComputeHash(input)).Replace("-","").ToLowerInvariant();}
        public string GetName(){return "ArchJIA native bridge";}
        public void Dispose(){running=false;listener.Stop();Work work;while(queue.TryDequeue(out work)){work.Reply=Error(Text(work.Request,"request_id"),"BRIDGE_STOPPED","Bridge stopped before execution");work.Done.Set();}if(external!=null)external.Dispose();}
    }
}
