// ArchJIA native adapter for matching Revit 2025-2027 SDKs and .NET 8/10.
// SDK work is confined to IExternalEventHandler.Execute on Revit's UI thread.
using System.Collections.Concurrent;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;

namespace ArchJIA.Revit;

public sealed class BridgeApplication : IExternalApplication
{
    private NativeBridge? bridge;
    private static void StartupReceipt(string state,Exception? error=null)
    {
        try { File.WriteAllText(Path.Combine(Path.GetDirectoryName(typeof(BridgeApplication).Assembly.Location)!,"startup-"+Environment.ProcessId+".json"),JsonSerializer.Serialize(new {state,process_id=Environment.ProcessId,observed_at=DateTime.UtcNow,error_type=error?.GetType().FullName,error=error?.Message})); }
        catch { /* Diagnostics must not change startup behavior. */ }
    }
    public Result OnStartup(UIControlledApplication application)
    {
        // Explicit environment configuration prevents hijacking an unrelated
        // installation. No settings or document is changed by OnStartup.
        string? path = Environment.GetEnvironmentVariable("ARCHJIA_BRIDGE_CONFIG");
        if (string.IsNullOrWhiteSpace(path)) path=Path.Combine(Path.GetDirectoryName(typeof(BridgeApplication).Assembly.Location)!,"bridge.json");
        StartupReceipt("initializing");
        if (!File.Exists(path)) { StartupReceipt("configuration_missing");return Result.Succeeded; }
        try
        {
            bridge = new NativeBridge(path);
            bridge.Attach(ExternalEvent.Create(bridge));
            bridge.Start();
            StartupReceipt("listening");
            return Result.Succeeded;
        }
        catch (Exception ex)
        {
            bridge?.Dispose();
            Trace.WriteLine("ArchJIA bridge start failed: " + ex.GetType().Name);
            StartupReceipt("failed",ex);
            return Result.Failed;
        }
    }
    public Result OnShutdown(UIControlledApplication application)
    {
        bridge?.Dispose();
        return Result.Succeeded;
    }
}

internal sealed class BridgeFailure(string code, string message) : Exception(message)
{
    public string Code { get; } = code;
}

internal sealed class Pending(JsonElement request, DateTime deadline)
{
    public readonly JsonElement Request = request;
    public readonly DateTime Deadline = deadline;
    public readonly object Gate = new();
    public bool Started;
    public bool Cancelled;
    public readonly TaskCompletionSource<object> Receipt = new(TaskCreationOptions.RunContinuationsAsynchronously);
}

public sealed class NativeBridge : IExternalEventHandler, IDisposable
{
    const string Protocol = "archjia.bridge/1";
    readonly string token;
    readonly string claimRoot;
    readonly int port;
    readonly ConcurrentQueue<Pending> pending = new();
    readonly HashSet<string> seen = new();
    readonly object seenGate = new();
    readonly SemaphoreSlim clients = new(8, 8);
    readonly CancellationTokenSource cancellation = new();
    readonly TcpListener listener;
    ExternalEvent? externalEvent;
    int pendingCount;
    bool disposed;
    static readonly HashSet<string> ReadMethods = ["bridge_status", "get_document_info", "get_scene_info", "get_selection", "list_element_types"];

    public NativeBridge(string configurationPath)
    {
        using JsonDocument document = JsonDocument.Parse(File.ReadAllBytes(configurationPath));
        JsonElement cfg = document.RootElement;
        if (String(cfg,"protocol") != Protocol) throw new BridgeFailure("CONFIG_PROTOCOL", "Unsupported bridge protocol.");
        JsonElement endpoint = cfg.GetProperty("endpoints").GetProperty("revit");
        if (String(endpoint,"host") != "127.0.0.1") throw new BridgeFailure("CONFIG_HOST", "Only IPv4 loopback is allowed.");
        port = endpoint.GetProperty("port").GetInt32();
        if (port < 1024 || port > 65535) throw new BridgeFailure("CONFIG_PORT", "Invalid port.");
        string tokenPath=String(cfg,"token_file");
        token = File.ReadAllText(tokenPath).Trim();
        claimRoot=Path.Combine(Path.GetDirectoryName(Path.GetFullPath(tokenPath))!,"write-claims","revit");
        if (token.Length != 64 || token.Any(ch => !(ch >= '0' && ch <= '9') && !(ch >= 'a' && ch <= 'f')))
            throw new BridgeFailure("CONFIG_TOKEN", "A dedicated 256-bit hexadecimal token is required.");
        listener = new TcpListener(IPAddress.Loopback, port);
    }
    public void Attach(ExternalEvent value) => externalEvent = value;
    public void Start()
    {
        if (externalEvent is null) throw new InvalidOperationException("Create the Revit ExternalEvent first.");
        listener.Start(8);
        _ = AcceptLoop();
    }
    async Task AcceptLoop()
    {
        while (!cancellation.IsCancellationRequested)
        {
            try
            {
                TcpClient client = await listener.AcceptTcpClientAsync(cancellation.Token);
                if (!clients.Wait(0)) { client.Dispose(); continue; }
                _ = Serve(client);
            }
            catch (OperationCanceledException) { break; }
            catch (ObjectDisposedException) { break; }
            catch (SocketException) { if (cancellation.IsCancellationRequested) break; }
        }
    }
    static object Error(string? id, string code, string message) => new { protocol=Protocol, request_id=id, ok=false, error=new { code, message } };
    async Task Serve(TcpClient client)
    {
        string? id = null;
        object response;
        using (client)
        {
            NetworkStream stream = client.GetStream();
            try
            {
                using var inputTimeout = CancellationTokenSource.CreateLinkedTokenSource(cancellation.Token);
                inputTimeout.CancelAfter(TimeSpan.FromSeconds(5));
                using var bytes = new MemoryStream();
                byte[] buffer = new byte[4096];
                bool done = false;
                while (!done)
                {
                    int count = await stream.ReadAsync(buffer,inputTimeout.Token);
                    if (count == 0) throw new BridgeFailure("INCOMPLETE_REQUEST", "Expected one newline-terminated JSON request.");
                    int newline = Array.IndexOf(buffer,(byte)10,0,count);
                    int length = newline < 0 ? count : newline;
                    bytes.Write(buffer,0,length);
                    if (bytes.Length > 1024*1024) throw new BridgeFailure("REQUEST_LIMIT", "Request exceeds 1 MiB.");
                    if (newline >= 0)
                    {
                        if (buffer.Skip(newline+1).Take(count-newline-1).Any(ch => !char.IsWhiteSpace((char)ch)))
                            throw new BridgeFailure("SINGLE_REQUEST_ONLY", "Send one request per TCP connection.");
                        done = true;
                    }
                }
                using JsonDocument parsed = JsonDocument.Parse(bytes.ToArray());
                JsonElement request = parsed.RootElement.Clone();
                id = String(request,"request_id");
                if (String(request,"protocol") != Protocol) throw new BridgeFailure("PROTOCOL_MISMATCH", "Expected archjia.bridge/1.");
                if (id.Length < 8 || id.Length > 80 || id.Any(ch => !char.IsAsciiLetterOrDigit(ch) && ch != '-' && ch != '_'))
                    throw new BridgeFailure("REQUEST_ID", "Invalid unique request ID.");
                byte[] actual = Encoding.UTF8.GetBytes(String(request,"token"));
                if (!CryptographicOperations.FixedTimeEquals(actual,Encoding.UTF8.GetBytes(token)))
                    throw new BridgeFailure("AUTH_FAILED", "Bridge authentication failed.");
                if (request.GetProperty("params").ValueKind != JsonValueKind.Object)
                    throw new BridgeFailure("INVALID_ARGUMENT", "params must be an object.");
                double timeout = request.TryGetProperty("timeout_seconds",out var value) ? value.GetDouble() : 60;
                if (!double.IsFinite(timeout) || timeout < 1 || timeout > 3600) throw new BridgeFailure("INVALID_ARGUMENT", "timeout_seconds must be 1 to 3600.");
                lock (seenGate)
                {
                    if (seen.Contains(id)) throw new BridgeFailure("REQUEST_REPLAY", "Accepted requests cannot be replayed.");
                    if (seen.Count >= 10000) throw new BridgeFailure("SESSION_REQUEST_LIMIT", "Restart the bridge after completing the current session.");
                    seen.Add(id);
                }
                if (Interlocked.Increment(ref pendingCount) > 32)
                {
                    Interlocked.Decrement(ref pendingCount);
                    throw new BridgeFailure("HOST_BUSY", "Host queue is full; execution did not start.");
                }
                var task = new Pending(request,DateTime.UtcNow.AddSeconds(timeout));
                pending.Enqueue(task);
                ExternalEventRequest raised = externalEvent!.Raise();
                if (raised == ExternalEventRequest.Denied)
                {
                    lock (task.Gate) task.Cancelled = true;
                    throw new BridgeFailure("HOST_BUSY", "Revit denied this external event; execution did not start.");
                }
                if (await Task.WhenAny(task.Receipt.Task,Task.Delay(TimeSpan.FromSeconds(timeout),cancellation.Token)) == task.Receipt.Task)
                    response = await task.Receipt.Task;
                else
                {
                    lock (task.Gate)
                    {
                        if (task.Started) response = Error(id,"UNKNOWN_OUTCOME","Host execution started but no receipt arrived. Inspect the document; do not replay.");
                        else { task.Cancelled = true; response = Error(id,"EXECUTION_NOT_STARTED","Request expired before host execution."); }
                    }
                }
            }
            catch (BridgeFailure ex) { response = Error(id,ex.Code,ex.Message); }
            catch (Exception) { response = Error(id,"INVALID_REQUEST","Unable to parse or process request."); }
            try
            {
                byte[] output = JsonSerializer.SerializeToUtf8Bytes(response);
                if (output.Length > 16*1024*1024) output = JsonSerializer.SerializeToUtf8Bytes(Error(id,"RESPONSE_LIMIT","Execution may have completed; result exceeded the transport limit."));
                using var outputTimeout = new CancellationTokenSource(TimeSpan.FromSeconds(5));
                await stream.WriteAsync(output,outputTimeout.Token);
                await stream.WriteAsync(new byte[]{10},outputTimeout.Token);
            }
            catch (Exception) { /* Lost receipt never authorizes replay. */ }
            finally { clients.Release(); }
        }
    }
    public void Execute(UIApplication application)
    {
        while (pending.TryDequeue(out Pending? task))
        {
            Interlocked.Decrement(ref pendingCount);
            string id = String(task.Request,"request_id");
            lock (task.Gate)
            {
                if (task.Cancelled || DateTime.UtcNow > task.Deadline)
                {
                    task.Receipt.TrySetResult(Error(id,"EXECUTION_NOT_STARTED","Request expired before host execution."));
                    continue;
                }
                task.Started = true;
            }
            try
            {
                UIDocument uidoc = application.ActiveUIDocument ?? throw new BridgeFailure("DOCUMENT_REQUIRED","Open a Revit document first.");
                Document doc = uidoc.Document;
                string method = String(task.Request,"method");
                JsonElement args = task.Request.GetProperty("params");
                if (!ReadMethods.Contains(method)) { CheckTarget(task.Request,args,doc);ClaimWrite(task.Request,args,doc); }
                object result = Dispatch(application,uidoc,doc,method,args);
                task.Receipt.TrySetResult(new { protocol=Protocol, request_id=id, ok=true, result });
            }
            catch (BridgeFailure ex) { task.Receipt.TrySetResult(Error(id,ex.Code,ex.Message)); }
            catch (Exception ex) { task.Receipt.TrySetResult(Error(id,"HOST_ERROR",ex.GetType().Name + ": " + ex.Message)); }
        }
    }
    public string GetName() => "ArchJIA native bridge";
    static string String(JsonElement obj,string key) => obj.GetProperty(key).GetString() ?? "";
    static long RuntimeId(Document doc) => doc.GetHashCode();
    static string Key(Document doc) => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes($"{Environment.ProcessId}\0{RuntimeId(doc)}\0{doc.PathName}"))).ToLowerInvariant();
    static object Info(Document doc) => new { application="revit", process_id=Environment.ProcessId, document_key=Key(doc),
        document_runtime_id=RuntimeId(doc), runtime_id=RuntimeId(doc), title=doc.Title, path=doc.PathName, modified=doc.IsModified,
        read_only=doc.IsReadOnly, is_family_document=doc.IsFamilyDocument, units="mm",
        mutation_ready=Blocker(doc) is null,mutation_blocker=Blocker(doc) };
    static string? Blocker(Document doc) => doc.IsReadOnly?"READ_ONLY":doc.IsFamilyDocument?"FAMILY_DOCUMENT":doc.IsLinked?"LINKED_DOCUMENT":doc.IsModifiable?"TRANSACTION_ACTIVE":string.IsNullOrEmpty(doc.PathName)||!Path.IsPathFullyQualified(doc.PathName)||!doc.PathName.EndsWith(".rvt",StringComparison.OrdinalIgnoreCase)?"SAVED_LOCAL_PROJECT_REQUIRED":null;
    static void CheckTarget(JsonElement request,JsonElement args,Document doc)
    {
        if (!args.TryGetProperty("confirmed",out var confirmed) || confirmed.ValueKind != JsonValueKind.True)
            throw new BridgeFailure("CONFIRMATION_REQUIRED","confirmed=true is required.");
        if (!request.TryGetProperty("expected",out var expected) || expected.GetProperty("process_id").GetInt32()!=Environment.ProcessId || String(expected,"document_key")!=Key(doc))
            throw new BridgeFailure("TARGET_CHANGED","The process or active document does not match the target.");
        if (args.TryGetProperty("expected_process_id",out var pid) && pid.GetInt32()!=Environment.ProcessId ||
            args.TryGetProperty("expected_document_runtime_id",out var runtime) && runtime.GetInt64()!=RuntimeId(doc) ||
            args.TryGetProperty("expected_document_path",out var path) && path.GetString()!=doc.PathName)
            throw new BridgeFailure("TARGET_CHANGED","The explicit Revit document target changed.");
        if (Blocker(doc) is string blocker) throw new BridgeFailure("DOCUMENT_NOT_WRITABLE",blocker);
    }
    void ClaimWrite(JsonElement request,JsonElement args,Document doc)
    {
        string task=args.TryGetProperty("task_id",out var supplied)?supplied.GetString()??"":String(request,"request_id");
        if(task.Length<8||task.Length>200)throw new BridgeFailure("TASK_ID","A unique task ID of 8..200 characters is required.");
        Directory.CreateDirectory(claimRoot);
        string path=Path.Combine(claimRoot,Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(task)))+".json");
        try
        {
            using var output=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None);
            byte[] data=JsonSerializer.SerializeToUtf8Bytes(new { task_id=task,process_id=Environment.ProcessId,document_key=Key(doc),phase="attempted" });
            output.Write(data);output.Flush(true);
        }
        catch(IOException) { if(File.Exists(path))throw new BridgeFailure("TASK_ALREADY_ATTEMPTED","Write task already has a claim; inspect outcome instead of replaying.");throw; }
    }
    static double Mm(JsonElement args,string key)
    {
        double value=args.GetProperty(key).GetDouble();
        if (!double.IsFinite(value)) throw new BridgeFailure("INVALID_ARGUMENT","A finite millimetre value is required.");
        return value/304.8;
    }
    static XYZ Point(JsonElement value)
    {
        double[] xyz=value.EnumerateArray().Select(item=>item.GetDouble()).ToArray();
        if (xyz.Length!=3 || xyz.Any(item=>!double.IsFinite(item))) throw new BridgeFailure("INVALID_ARGUMENT","A finite three-vector is required.");
        return new XYZ(xyz[0]/304.8,xyz[1]/304.8,xyz[2]/304.8);
    }
    static ElementId Id(JsonElement args,string key)=>new(args.GetProperty(key).GetInt64());
    static object InTransaction(Document doc,string label,Func<object> action)
    {
        if (doc.IsReadOnly || doc.IsModifiable || doc.IsFamilyDocument) throw new BridgeFailure("DOCUMENT_NOT_WRITABLE","Use an editable project without an active transaction.");
        using var transaction=new Transaction(doc,label);
        if (transaction.Start()!=TransactionStatus.Started) throw new BridgeFailure("TRANSACTION_FAILED","Revit did not start the transaction.");
        var warnings=new FailureCollector();
        var options=transaction.GetFailureHandlingOptions();options.SetFailuresPreprocessor(warnings);options.SetClearAfterRollback(true);transaction.SetFailureHandlingOptions(options);
        try
        {
            object result=action();
            if (transaction.Commit()!=TransactionStatus.Committed) throw new BridgeFailure("TRANSACTION_FAILED","Revit did not commit the transaction.");
            var data=JsonSerializer.SerializeToElement(result).EnumerateObject().ToDictionary(item=>item.Name,item=>(object)item.Value.Clone());
            data["warnings"]=warnings.Messages;
            return data;
        }
        catch { if (transaction.GetStatus()==TransactionStatus.Started) transaction.RollBack(); throw; }
    }
    static object Dispatch(UIApplication app,UIDocument uidoc,Document doc,string method,JsonElement args)
    {
        switch (method)
        {
            case "bridge_status": return new { protocol=Protocol, version="0.3.0", connected=true, document_read=true,
                host_version=app.Application.VersionNumber, document=Info(doc), process_id=Environment.ProcessId, document_key=Key(doc),
                supported_methods=new[]{"bridge_status","get_document_info","get_scene_info","get_selection","list_element_types","create_level","create_wall","create_floor","move_elements","delete_elements","export_view"} };
            case "get_document_info": case "get_scene_info": return Info(doc);
            case "get_selection": return new { element_ids=uidoc.Selection.GetElementIds().Select(id=>id.Value).ToArray() };
            case "list_element_types":
                var categories=new Dictionary<string,BuiltInCategory>{{"wall",BuiltInCategory.OST_Walls},{"floor",BuiltInCategory.OST_Floors},{"door",BuiltInCategory.OST_Doors},{"window",BuiltInCategory.OST_Windows},{"column",BuiltInCategory.OST_StructuralColumns},{"beam",BuiltInCategory.OST_StructuralFraming}};
                if (!categories.TryGetValue(String(args,"category"),out var category)) throw new BridgeFailure("INVALID_ARGUMENT","Unsupported element category.");
                return new { types=new FilteredElementCollector(doc).OfCategory(category).WhereElementIsElementType().Select(item=>new { element_id=item.Id.Value,name=item.Name }).ToArray() };
            case "create_level": return InTransaction(doc,"ArchJIA create level",()=> {
                Level level=Level.Create(doc,Mm(args,"elevation_mm")); level.Name=String(args,"name"); return new { element_id=level.Id.Value,name=level.Name,elevation_mm=level.Elevation*304.8 }; });
            case "create_wall": return InTransaction(doc,"ArchJIA create wall",()=> {
                ElementId level=Id(args,"level_id"); if(doc.GetElement(level) is not Level) throw new BridgeFailure("LEVEL_NOT_FOUND","level_id is not a project level.");
                ElementId type=args.TryGetProperty("wall_type_id",out var t)?new ElementId(t.GetInt64()):new FilteredElementCollector(doc).OfClass(typeof(WallType)).Cast<WallType>().First(item=>item.Kind==WallKind.Basic).Id;
                double height=Mm(args,"height_mm"); if(height<=0) throw new BridgeFailure("INVALID_ARGUMENT","Wall height must be positive.");
                Wall wall=Wall.Create(doc,Line.CreateBound(Point(args.GetProperty("start_mm")),Point(args.GetProperty("end_mm"))),type,level,height,0,false,args.TryGetProperty("structural",out var s)&&s.GetBoolean());
                return new { element_id=wall.Id.Value }; });
            case "create_floor": return InTransaction(doc,"ArchJIA create floor",()=> {
                ElementId level=Id(args,"level_id"); if(doc.GetElement(level) is not Level) throw new BridgeFailure("LEVEL_NOT_FOUND","level_id is not a project level.");
                ElementId type=args.TryGetProperty("floor_type_id",out var t)?new ElementId(t.GetInt64()):new FilteredElementCollector(doc).OfClass(typeof(FloorType)).Cast<FloorType>().First(item=>!item.IsFoundationSlab).Id;
                XYZ[] points=args.GetProperty("polygon_mm").EnumerateArray().Select(Point).ToArray();
                if(points.Length<3 || points.Length>10000) throw new BridgeFailure("INVALID_ARGUMENT","Floor polygon requires 3 to 10000 points.");
                CurveLoop loop=new(); for(int i=0;i<points.Length;i++) loop.Append(Line.CreateBound(points[i],points[(i+1)%points.Length]));
                Floor floor=Floor.Create(doc,new List<CurveLoop>{loop},type,level); return new { element_id=floor.Id.Value }; });
            case "move_elements": return InTransaction(doc,"ArchJIA move elements",()=> {
                List<ElementId> ids=TargetIds(doc,args); ElementTransformUtils.MoveElements(doc,ids,Point(args.GetProperty("translation_mm"))); return new { moved_element_ids=ids.Select(id=>id.Value).ToArray() }; });
            case "delete_elements": return InTransaction(doc,"ArchJIA delete elements",()=> {
                ICollection<ElementId> deleted=doc.Delete(TargetIds(doc,args)); return new { deleted_element_ids=deleted.Select(id=>id.Value).ToArray(), includes_dependent_elements=true }; });
            case "export_view":
                string output=String(args,"output_path");
                if(!Path.IsPathFullyQualified(output) || !output.EndsWith(".png",StringComparison.OrdinalIgnoreCase) || !Directory.Exists(Path.GetDirectoryName(output)))
                    throw new BridgeFailure("OUTPUT_PATH","Supply an absolute new PNG path in an existing directory.");
                if(File.Exists(output)) throw new BridgeFailure("OUTPUT_EXISTS","Choose a new PNG path; existing files are preserved.");
                string directory=Path.Combine(Path.GetTempPath(),"ArchJIA-Revit",Guid.NewGuid().ToString("N"));Directory.CreateDirectory(directory);
                string prefix="view";
                int width=args.TryGetProperty("width",out var w)?w.GetInt32():2000;
                if(width<320 || width>4096) throw new BridgeFailure("INVALID_ARGUMENT","Width must be 320 to 4096.");
                ImageExportOptions options=new(){FilePath=Path.Combine(directory,prefix),ExportRange=ExportRange.VisibleRegionOfCurrentView,
                    ZoomType=ZoomFitType.FitToPage,PixelSize=width,HLRandWFViewsFileType=ImageFileType.PNG,ShadowViewsFileType=ImageFileType.PNG};
                doc.ExportImage(options);
                string[] files=Directory.GetFiles(directory,prefix+"*.png");
                if(files.Length!=1 || new FileInfo(files[0]).Length<24) throw new BridgeFailure("EXPORT_FAILED","Revit did not produce exactly one nonempty PNG.");
                File.Move(files[0],output);
                return new { output_path=output,bytes=new FileInfo(output).Length,sha256=Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(output))).ToLowerInvariant() };
            default: throw new BridgeFailure("METHOD_UNSUPPORTED","This Revit method is not implemented by the native adapter.");
        }
    }
    static List<ElementId> TargetIds(Document doc,JsonElement args)
    {
        List<ElementId> ids=args.GetProperty("element_ids").EnumerateArray().Select(item=>new ElementId(item.GetInt64())).ToList();
        if(ids.Count<1 || ids.Count>1000 || ids.Any(id=>doc.GetElement(id) is null)) throw new BridgeFailure("ELEMENT_NOT_FOUND","Provide 1 to 1000 existing element IDs.");
        return ids;
    }
    public void Dispose()
    {
        if(disposed)return; disposed=true; cancellation.Cancel(); listener.Stop();
        while(pending.TryDequeue(out Pending? task)) task.Receipt.TrySetResult(Error(String(task.Request,"request_id"),"BRIDGE_STOPPED","Bridge stopped before execution."));
        externalEvent?.Dispose();
    }
}

internal sealed class FailureCollector : IFailuresPreprocessor
{
    public readonly List<string> Messages=new();
    public FailureProcessingResult PreprocessFailures(FailuresAccessor failures)
    {
        bool error=false;
        foreach(var entry in failures.GetFailureMessages())
        {
            Messages.Add(entry.GetDescriptionText());
            if(entry.GetSeverity()==FailureSeverity.Warning)failures.DeleteWarning(entry);else error=true;
        }
        return error?FailureProcessingResult.ProceedWithRollBack:FailureProcessingResult.Continue;
    }
}
