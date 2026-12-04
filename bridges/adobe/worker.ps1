param([Parameter(Mandatory=$true)][string]$RequestPath)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
$request=Get-Content -LiteralPath $RequestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$submitted=$false
$connected=$false
$application=$request.application
$action=$request.action
$arguments=$request.arguments
function Finish($value) {
    $json=$value | ConvertTo-Json -Depth 20 -Compress
    [Console]::WriteLine($json)
    exit 0
}
function Fail($code,$message) {
    Finish @{ok=$false;code=$code;error=$message;connected=$connected;submitted=$submitted;outcome_requires_review=$submitted}
}
function Digest($value) {
    $hash=[Security.Cryptography.SHA256]::Create()
    try { return (($hash.ComputeHash([Text.Encoding]::UTF8.GetBytes($value)) | ForEach-Object {$_.ToString('x2')}) -join '') }
    finally { $hash.Dispose() }
}
function Bind-Key($value,$processId) {
    if ($null -eq $value.document) {return $null}
    $path=$value.document.path
    if ($null -ne $path) {$path=$path.Replace('/','\').ToLowerInvariant()}
    return Digest ($application+'|'+$processId+'|'+$processStartedUtc+'|'+$value.document.native_identity+'|'+$path)
}
function Invoke-JSX($text) {
    if ($application -eq 'indesign') {
        # idScriptLanguage.idJavascript / ScriptLanguage.JAVASCRIPT
        return $app.DoScript($text,1246973031)
    }
    return $app.DoJavaScript($text)
}

try {
    if ($request.protocol -ne 'archjia.adobe-com/1' -or $application -notin @('photoshop','illustrator','indesign') -or $action -notin @('status','read_document','run_script')) {
        Fail 'INVALID_REQUEST' 'Unsupported Adobe request'
    }
    $names=@{photoshop='Photoshop';illustrator='Illustrator';indesign='InDesign'}
    $progids=@{photoshop='Photoshop.Application';illustrator='Illustrator.Application';indesign='InDesign.Application'}
    $candidates=@(Get-Process -Name $names[$application] -ErrorAction SilentlyContinue)
    $registered=@()
    foreach ($key in @(Get-ChildItem 'Registry::HKEY_CLASSES_ROOT' -ErrorAction SilentlyContinue | Where-Object {$_.PSChildName -match ('^'+[regex]::Escape($progids[$application])+'(?:\.[0-9.]+)?$')})) {
        $registered+=$key.PSChildName
    }
    if ($candidates.Count -ne 1) {
        Finish @{ok=$false;code=$(if ($candidates.Count -eq 0) {'APPLICATION_NOT_RUNNING'} else {'AMBIGUOUS_PROCESS'});connected=$false;
                 registered_progids=$registered;running_process_ids=@($candidates | ForEach-Object {$_.Id});
                 error='Open the intended Adobe application normally. Exactly one matching process is required for unambiguous COM attachment.';
                 submitted=$false;outcome_requires_review=$false}
    }
    $processId=[int]$candidates[0].Id
    $processStartedUtc=$candidates[0].StartTime.ToUniversalTime().ToString('o')
    $app=$null
    # GetActiveObject only: never activates or creates another Adobe instance.
    foreach ($progid in @($progids[$application])+@($registered | Sort-Object -Descending)) {
        try {$app=[Runtime.InteropServices.Marshal]::GetActiveObject($progid);break} catch {}
    }
    if ($null -eq $app) {Fail 'COM_NOT_AVAILABLE' 'The existing Adobe process is not available through its registered COM interface. Check version, permissions and scripting support.'}
    $connected=$true
    $prefix=''
    if ($application -in @('illustrator','indesign')) {$prefix="#targetengine `"archjia_native`"`n"}
    $common=@'
(function(){
var kind=__KIND__;
function q(s){return '"'+String(s).replace(/\\/g,'\\\\').replace(/"/g,'\\"').replace(/\r/g,'\\r').replace(/\n/g,'\\n').replace(/\t/g,'\\t').replace(/[\x00-\x1f]/g,function(c){var h=c.charCodeAt(0).toString(16);return '\\u'+('0000'+h).slice(-4);})+'"';}
function json(v,depth){
 if(depth>8)return 'null'; if(v===null||v===undefined)return 'null';
 var t=typeof v;if(t==='string')return q(v);if(t==='boolean')return v?'true':'false';if(t==='number')return isFinite(v)?String(v):'null';
 var a=[],i,k;if(v instanceof Array){for(i=0;i<Math.min(v.length,256);i++)a.push(json(v[i],depth+1));return '['+a.join(',')+']';}
 for(k in v){if(v.hasOwnProperty(k)){try{a.push(q(k)+':'+json(v[k],depth+1));}catch(ignore){}}}return '{'+a.join(',')+'}';
}
function value(f,otherwise){try{return f();}catch(ignore){return otherwise;}}
function info(){
 var result={application:kind,version:String(app.version),document:null};
 if(!app.documents.length)return result;
 var d=app.activeDocument, ident, path=null;
 {
  if(!$.global.__ArchJIAAdobeDocuments)$.global.__ArchJIAAdobeDocuments=[];
  var rows=$.global.__ArchJIAAdobeDocuments,kept=[],found=null;
  for(var i=0;i<rows.length;i++){
   if(value((function(row){return function(){return row.doc.name!==undefined;};})(rows[i]),false)){
    kept.push(rows[i]);if(rows[i].doc==d)found=rows[i];
   }
  }
  if(!found){found={doc:d,nonce:String(new Date().getTime())+'-'+String(Math.random()).slice(2)};kept.push(found);}
  if(kept.length>128)throw Error('Too many document identities in this script engine');
  $.global.__ArchJIAAdobeDocuments=kept;ident=kind+'-session:'+found.nonce;
  if(kind!=='illustrator'){if(!d.id)throw Error('Native document ID is unavailable');ident=kind+':'+String(d.id)+':'+found.nonce;}
 }
 path=value(function(){return d.fullName.fsName;},null);
 var row={native_identity:ident,name:String(d.name),path:path,modified:value(function(){return kind==='indesign'?d.modified:!d.saved;},null)};
 if(kind==='photoshop'){
  row.width_px=Number(d.width.as('px'));row.height_px=Number(d.height.as('px'));row.resolution_ppi=Number(d.resolution);
  row.mode=String(d.mode);row.layer_count=d.layers.length;
 }else if(kind==='illustrator'){
  row.width_points=Number(d.width);row.height_points=Number(d.height);row.artboard_count=d.artboards.length;row.layer_count=d.layers.length;
  row.page_item_count=d.pageItems.length;row.ruler_units=String(d.rulerUnits);
 }else{
  row.page_count=d.pages.length;row.link_count=d.links.length;
  row.page_width_native_units=Number(d.documentPreferences.pageWidth);row.page_height_native_units=Number(d.documentPreferences.pageHeight);
  row.horizontal_measurement_units=String(d.viewPreferences.horizontalMeasurementUnits);row.vertical_measurement_units=String(d.viewPreferences.verticalMeasurementUnits);
 }
 var layerNames=[];for(var n=0;n<Math.min(d.layers.length,64);n++)layerNames.push(String(d.layers[n].name));row.layer_names=layerNames;
 result.document=row;return result;
}
__TAIL__
})();
'@
    $common=$common.Replace('__KIND__',($application | ConvertTo-Json -Compress))
    $readText=$common.Replace('__TAIL__','return json(info(),0);')
    $raw=Invoke-JSX ($prefix+$readText)
    $before=([string]$raw | ConvertFrom-Json)
    if ($before.application -ne $application -or -not $before.version) {Fail 'NATIVE_REPLY_INVALID' 'The native Adobe script did not return application information'}
    $still=@(Get-Process -Name $names[$application] -ErrorAction SilentlyContinue)
    if ($still.Count -ne 1 -or $still[0].Id -ne $processId -or $still[0].StartTime.ToUniversalTime().ToString('o') -cne $processStartedUtc) {Fail 'PROCESS_CHANGED' 'The Adobe process changed while reading the current document'}
    $key=Bind-Key $before $processId
    $binding=@{process_id=$processId;document_key=$key;identity_scheme='archjia-adobe-document/1';
               process_binding='unique-running-executable-and-active-COM';process_started_utc=$processStartedUtc;document=$before.document;version=$before.version}
    if ($action -in @('status','read_document')) {
        Finish @{ok=$true;connected=$true;document_ready=($null -ne $before.document);registered_progids=$registered;
                 application=$application;process_id=$processId;document_key=$key;identity_scheme=$binding.identity_scheme;
                 process_binding=$binding.process_binding;process_started_utc=$processStartedUtc;document=$before.document;version=$before.version;submitted=$false;outcome_requires_review=$false}
    }
    if ($arguments.confirmed -ne $true) {Fail 'CONFIRMATION_REQUIRED' 'Native script execution needs confirmed user intent'}
    if ($null -eq $before.document) {Fail 'DOCUMENT_REQUIRED' 'Open the intended current document before running a reviewed script'}
    if ($arguments.expected_process_id -ne $processId -or $arguments.expected_document_key -cne $key) {Fail 'DOCUMENT_CHANGED' 'Read the current Adobe process and document again; the previous binding is stale'}
    $scriptPath=[string]$arguments.script_path
    $scriptInfo=Get-Item -LiteralPath $scriptPath
    if ($scriptInfo.Length -gt 1048576 -or $scriptInfo.Length -le 0) {Fail 'SCRIPT_INVALID' 'JSX script size is invalid'}
    if ((Get-FileHash -LiteralPath $scriptPath -Algorithm SHA256).Hash.ToLowerInvariant() -cne $arguments.script_sha256) {Fail 'SCRIPT_CHANGED' 'Reviewed script bytes changed before native execution'}
    $code=[IO.File]::ReadAllText($scriptPath,[Text.Encoding]::UTF8)
    if (($code -split '\r?\n')[0] -cne '// Generated by ArchJIA') {Fail 'SCRIPT_HEADER_REQUIRED' 'Reviewed JSX header is missing'}
    $expectedIdentity=$before.document.native_identity | ConvertTo-Json -Compress
    $expectedPath=$before.document.path | ConvertTo-Json -Compress
    $scriptLiteral=$code | ConvertTo-Json -Compress -Depth 2
    $tail=@'
var current=info();
if(!current.document||current.document.native_identity!==__EXPECTED_ID__||current.document.path!==__EXPECTED_PATH__){
 return json({ok:false,code:'DOCUMENT_CHANGED',error:'Current document changed before eval',script_started:false,before:current},0);
}
var answer;
try{
 answer=eval(__SCRIPT__);
 return json({ok:true,script_started:true,before:current,after:info(),script_result:answer},0);
}catch(error){
 return json({ok:false,code:'NATIVE_SCRIPT_FAILED',error:String(error),script_started:true,before:current,after:value(function(){return info();},null)},0);
}
'@
    $tail=$tail.Replace('__EXPECTED_ID__',$expectedIdentity).Replace('__EXPECTED_PATH__',$expectedPath).Replace('__SCRIPT__',$scriptLiteral)
    $wrapper=$common.Replace('__TAIL__',$tail)
    @{protocol='archjia.adobe-com/1';application=$application;process_id=$processId;document_key=$key;script_sha256=$arguments.script_sha256} |
        ConvertTo-Json -Compress | Set-Content -LiteralPath (Join-Path $request.job_path 'submission.json') -Encoding UTF8
    $submitted=$true
    $raw=Invoke-JSX ($prefix+$wrapper)
    $result=([string]$raw | ConvertFrom-Json)
    if ($null -ne $result.script_result -and $result.script_result -is [string]) {
        try {$result.script_result=($result.script_result | ConvertFrom-Json)} catch {}
    }
    if ($null -ne $result.after) {$result.after | Add-Member -NotePropertyName document_key -NotePropertyValue (Bind-Key $result.after $processId)}
    $result | Add-Member -NotePropertyName connected -NotePropertyValue $true
    $result | Add-Member -NotePropertyName process_id -NotePropertyValue $processId
    $result | Add-Member -NotePropertyName document_key -NotePropertyValue $key
    $result | Add-Member -NotePropertyName submitted -NotePropertyValue $true
    $result | Add-Member -NotePropertyName outcome_requires_review -NotePropertyValue (($result.ok -ne $true) -and ($result.script_started -ne $false))
    Finish $result
} catch {
    Fail 'ADOBE_COM_ERROR' $_.Exception.Message
}
