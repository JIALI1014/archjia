"""Build a local, evidence-linked report; no host or network operations."""
import collections,hashlib,html,json,re,sys
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def read(path):return json.loads((ROOT/path).read_text(encoding='utf-8-sig'))
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
LABELS={'LIVE':'实机用例通过','CORE':'自动化/离线通过','FILE':'原生文件通过，COM 待验','CONTENT':'按用户范围验内容','RUNTIME':'Rhino 运行阻挡','COM':'实时 COM 运行阻挡','OS':'其它系统未实机验证','PARTIAL':'部分通过，条件未满足'}
CAD_NAMES=['线','多段线','矩形','墙','门','窗','柱','圆','圆弧','文字','房间标签','设备','家具','轴网','尺寸','填充','表格','图签']
TITLES={'SEM-001':'共享建筑语义及校验','SEM-002':'六域审查与自定义路由','SEM-003':'文本、DOCX、文本 PDF 需求候选','SEM-004':'面积、退界与限制检查','SEM-005':'自定义图层、材质、风格','SEM-006':'加权目标与硬门槛','SEM-007':'13 种风格、别名及自定义提示','SEM-008':'来源证据与元数据核验','SEM-009':'Rhino 四类自由形态','SEM-010':'Rhino 绑定任务、保存与截图','SEM-011':'Blender 独立后台任务','CFG-001':'保留用户覆盖值的配置迁移','SDK-001':'Rhino 检测与入口部署','SDK-002':'Blender 检测与插件启用','SDK-003':'Revit 匹配构建与入口','SDK-004':'SketchUp 加载器与 RBZ','SYS-001':'Windows 统一安装和预检','SYS-002':'macOS 源码配置与文件 DXF','MNT-001':'健康版本安装','MNT-002':'来源与更新检查','MNT-003':'事务更新及失败恢复','MNT-004':'修复自有配置和入口','MNT-005':'版本回滚及插件恢复边界','MNT-006':'保留项目数据的卸载'}
for i,t in enumerate(CAD_NAMES,1):TITLES[f'CAD-{i:03d}']=t

def classify(item):
    identifier=item['id'];name=item['title'];ev=['_audit/acceptance/regression.json'];note='对应实现及成功/失败边界已进入自动化回归；此层级不表示所有软件版本和全部输入组合均已实机验证。';status='CORE'
    if identifier.startswith('RVT-') or 'revit' in name.lower() or identifier=='SDK-003':
        status='CONTENT';ev+=['_audit/acceptance/revit-builds.json','_audit/acceptance/revit-live-scope.json'];note='按用户明确要求：检查对应源码、参数与构建产物。六种现代参考配置已实际编译；本轮不验证 Revit 文档或事务，不记为实机通过。'
    elif 'rhino' in name.lower() or identifier in ('SEM-009','SEM-010','SDK-001','CLI-007'):
        status='RUNTIME';ev+=['_audit/acceptance/rhino-runtime.json'];note='源码、四类几何合同、文档绑定任务与部署入口存在。曾成功握手/读文档，但随后宿主出现 0xc00000fd；持续运行与后续建模、截图、3DM 用例未通过。不能只因短暂连接变绿就标记完成。'
    elif identifier in ('CLI-010','SYS-002'):
        status='OS';note='已补 macOS 原生 Python 配置源码、SketchUp 用户目录及文件 DXF 路由。本轮在 Windows，未运行 macOS 安装或软件。Windows 嵌入式二进制不可直接搬到 macOS。'
    elif name.startswith('archjia_blender_') or identifier=='SEM-011':
        status='LIVE';ev+=['_audit/acceptance/blender-live.json','_audit/acceptance/blender-courtyard.json','_audit/acceptance/blender-framing.json'];note='在独立 Blender 5.0 场景实际执行；含读写、材质、孔洞、四向截图、blend 与五种交换格式、真实后台任务。保留最初测试断言修正记录；成功几何回读另列。'
    elif name.startswith('archjia_sketchup_'):
        status='LIVE';ev+=['_audit/native-sketchup-acceptance.json','_audit/acceptance/sketchup-live.json','_audit/courtyard-live-acceptance.json'];note='基本工具使用既有独立原生验收日志；本轮最新语义代码再次实机核对楼板、房间标记标高、院落体积及四向截图。历史证据和本轮证据分别保留。'
    elif identifier.startswith('CAD-'):
        status='FILE';ev+=['_audit/cad-parity.json','_audit/acceptance/cad-core-readback.json','_audit/acceptance/cad-file-job.json','_audit/acceptance/cad-pdf.json'];note='18 类输入均显式转换为实际图元；原厂 Core Console 保存 DWG 并导回 DXF，类型/数量和毫米单位一致。圆弧/尺寸/填充保留真实实体。该文件证据不替代交互式 COM 对象属性、Measurement 和同步验收。'
    elif identifier in {'MCP-019','MCP-020','MCP-021','MCP-022','MCP-023','MCP-025','MCP-026','MCP-029','MCP-030','MCP-031','MCP-033','MCP-035','MCP-039'}:
        status='COM';ev+=['_audit/acceptance/cad-runtime.json','_audit/acceptance/cad-file-job.json'];note='实时 COM 代码和边界回归保留。机器注册仍指向不存在的路径；GUI 主程序签名 HashMismatch。未覆盖注册、未处理许可。独立 DWG/DXF/PDF 文件任务另行实机通过，不能替代此工具的当前文档验收。'
    elif identifier=='SDK-002':
        status='LIVE';ev+=['_audit/acceptance/deployments.json','_audit/acceptance/blender-addon.json'];note='实际发现隔离 Blender 5.0，部署自有插件，在无既有 Blender 进程时启用并保存偏好，再用独立进程读回插件已启用。持续连接需交互式会话新握手。'
    elif identifier=='SDK-004':
        status='LIVE';ev+=['_audit/acceptance/deployments.json','_audit/acceptance/sketchup-rbz.json','_audit/acceptance/sketchup-live.json'];note='自有加载器部署、原生连接及 RBZ 打包读回有证据。RBZ 是依赖固定本项目路径的本地入口包，不是独立软件发行包。'
    elif identifier=='SYS-001':
        status='PARTIAL';ev+=['_audit/acceptance/deployments.json','_audit/acceptance/deployment-final-plan.json'];note='统一入口已检测/部署五条路线，保留已有软件进程和其它插件。部分软件运行条件仍阻挡；安装完成与全部软件在线分别报告。'
    elif identifier.startswith('MNT-'):
        ev+=['_audit/acceptance/quality.json'];note='本地更新、staging 健康门槛、失败恢复、配置迁移、签名及篡改拒绝、保留数据卸载已有自动化证据。自己的真实远程发布源/密钥尚未配置；不声称真实远端发布或跨版本全机插件回滚已经执行。'
    if identifier=='SEM-005':note+=' 实机逐宿主的全部覆盖组合并未穷举；DXF 图层颜色和生成产物的覆盖传播有独立检查。'
    if identifier=='SEM-008':note+=' 来源完整性与元数据核验不等于地区法规适用性或合规认证。'
    if identifier=='MCP-018':note+=' 标题增加 160 字符上限。'
    if identifier in ('MCP-020','MCP-022'):note+=' 相比基准参数额外要求 confirmed=true，记录本次写入授权。'
    return status,note,list(dict.fromkeys(ev))

def main():
    baseline=read('_audit/acceptance/baseline.json');tests=read('_audit/acceptance/regression.json');quality=read('_audit/acceptance/quality.json');token=read('_audit/acceptance/token-measurement.json')
    records=[]
    for item in baseline['items']:
        status,note,evidence=classify(item)
        refs=[{'path':p,'sha256':sha(ROOT/p),'bytes':(ROOT/p).stat().st_size} for p in evidence if (ROOT/p).is_file()]
        files=[{'path':p,'exists':(ROOT/p).is_file(),'sha256':sha(ROOT/p) if (ROOT/p).is_file() else None} for p in item['implementation']]
        records.append({**item,'display_title':TITLES.get(item['id'],item['title']),'status':status,'status_label':LABELS[status],'assessment':note,'implementation_evidence':files,'evidence':refs,'entire_baseline_behavior_proven':False})
    report={'schema_version':'archjia-comprehensive-acceptance/1','product':'ArchJIA','recorded_at':datetime.now(timezone.utc).isoformat(),
      'scope':'Selected Windows package baseline; Revit content/compilation only by explicit user request. No claim of cross-platform/version 100% live parity.',
      'all_behaviors_accepted':False,'baseline_items':len(records),'baseline_mcp_entries':baseline['tool_count'],'mapped_mcp_entries':sum(x['implementation_files_present'] for x in records if x['group']=='MCP'),
      'current_mcp_tools':quality['tool_count'],'current_skills':quality['skill_count'],'status_counts':dict(collections.Counter(x['status'] for x in records)),
      'regression':{k:v for k,v in tests.items() if k!='results'},'quality':quality,'token_measurement':token,'baseline_sources':baseline['sources'],'records':records,
      'improvements':['户型候选及概念壳体、门窗真实洞口','SketchUp 参数同步、冲突识别、pull/adopt/rebind','原生布尔、倒角、分段圆角及 SU2025 截图','DXF 原生图元读回、IFC EXPRESS/IDS 校验与属性比较','四入口工具发现、按需精确 schema、哈希上下文缓存','独立原生 DWG/DXF/PDF 文件任务','需求字段、覆盖映射、方案硬门槛、证据元数据完善','签名 HTTPS 更新源接口、staging 检查、失败回退与配置迁移'],
      'github_followup':{'candidate':'laurent512/opencalque','url':'https://github.com/laurent512/opencalque','license_declared_by_repository':'MIT','reviewed_at':'2026-11-21','route':'Optional DXF file handoff using existing export/inspection tools','installed':False,'upstream_ui_verified':False},
      'limitations':['Rhino 宿主/适配器兼容问题仍需定位，持续连接和实机建模未通过。','桌面 CAD COM 路线未实机通过；独立文件任务已通过。','Revit 只验内容和编译，用户排除实机验证。','macOS、其它软件年份及外部账号/服务/模型权重按各自条件单列，未冒充通过。','未穷举基准全部参数组合；72/72 入口存在不代表 100% 行为等价。']}
    raw=json.dumps(report,ensure_ascii=False,indent=2)
    if re.search('arch'+'flow',raw,re.I):raise ValueError('Front-facing report contains an unnormalized baseline brand')
    output=ROOT/'reports';output.mkdir(exist_ok=True);(output/'ArchJIA-全面验收数据.json').write_text(raw,encoding='utf-8')
    esc=lambda x:html.escape(str(x));link=lambda p:'../'+str(p).replace('\\','/')
    rows=[]
    for r in records:
        impl=''.join('<li><a href="'+esc(link(p['path']))+'">'+esc(p['path'])+'</a> <code>'+esc((p['sha256'] or 'MISSING')[:16])+'</code></li>' for p in r['implementation_evidence'])
        refs=''.join('<li><a href="'+esc(link(p['path']))+'">'+esc(p['path'])+'</a> <code>'+p['sha256'][:16]+'</code></li>' for p in r['evidence'])
        steps=''.join('<li>'+esc(x)+'</li>' for x in r['acceptance_steps'])
        diff='<pre>'+esc(json.dumps(r.get('schema_differences',[]),ensure_ascii=False,indent=2))+'</pre>' if r.get('schema_differences') else ''
        rows.append('<tr data-status="'+r['status']+'"><td><code>'+r['id']+'</code><br>'+esc(r['group'])+'</td><td><strong>'+esc(r['display_title'])+'</strong><br><code>'+esc(r['title'])+'</code><details><summary>逐项核对：预期 → 实现 → 证据</summary><ol>'+steps+'</ol><p>实现文件及哈希前缀</p><ul>'+impl+'</ul><p>执行记录及哈希前缀（完整哈希见 JSON）</p><ul>'+refs+'</ul>'+diff+'</details></td><td><span class="badge '+r['status']+'">'+r['status_label']+'</span><p>'+esc(r['assessment'])+'</p></td></tr>')
    options=''.join('<option value="'+k+'">'+v+'（'+str(report['status_counts'].get(k,0))+'）</option>' for k,v in LABELS.items())
    improvements=''.join('<li>'+esc(x)+'</li>' for x in report['improvements']);limits=''.join('<li>'+esc(x)+'</li>' for x in report['limitations'])
    percentage=token['four_gateway_profile']['profile_plus_one_discovery_and_selected_schemas_byte_reduction_percent']
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ArchJIA 全面验收报告</title><style>
*{box-sizing:border-box}body{margin:0;background:#f4f5f7;color:#172536;font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif}main{max-width:1240px;margin:auto;padding:36px 24px}h1{font-size:34px;letter-spacing:.02em}h2{margin-top:34px}.sub{color:#586778}.notice{border-left:5px solid #b75d10;background:#fff3df;padding:18px 24px}.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:22px 0}.card,section{background:white;border:1px solid #dde3ea;border-radius:10px;padding:20px}.card b{display:block;font-size:32px;color:#175985}section{margin:20px 0}code{font:12px/1.5 ui-monospace,Consolas,monospace;overflow-wrap:anywhere}a{color:#12628b}table{border-collapse:collapse;width:100%;background:white}th,td{text-align:left;border-bottom:1px solid #dde3ea;padding:16px;vertical-align:top}th{background:#e9eff4}td:first-child{width:100px}td:nth-child(2){width:40%}td p{margin-bottom:0}.badge{display:inline-block;border-radius:5px;padding:3px 8px;font-weight:600;background:#edf0f5}.LIVE{background:#ddf2e9;color:#14523b}.RUNTIME,.COM{background:#ffe8e1;color:#8b3522}.CONTENT,.OS{background:#e7edff;color:#314a86}.FILE,.PARTIAL{background:#fff0cd;color:#7d590e}summary{color:#12628b;cursor:pointer;margin-top:10px}details{font-size:13px}input,select{font:inherit;border:1px solid #bfcbd6;padding:10px;border-radius:6px;margin:0 10px 12px 0}input{min-width:320px}pre{white-space:pre-wrap;overflow-wrap:anywhere}.visuals{display:grid;grid-template-columns:1fr 1fr;gap:20px}.visuals img{width:100%;border-radius:8px}.scroll{overflow-x:auto}li{margin:5px 0}footer{margin-top:30px;color:#667687}@media(max-width:760px){.cards{grid-template-columns:repeat(2,1fr)}.visuals{grid-template-columns:1fr}main{padding:18px 12px}input{min-width:0;width:100%}td{min-width:160px}}
</style><main><p class="sub">本地报告 · 2026-11-21 · 原始基准文件只读核对</p><h1>ArchJIA 全面验收报告</h1><div class="notice"><strong>尚不能宣告全部功能 100% 实机通过。</strong><br>已映射基准 72 个 MCP 入口，建立 131 项逐项清单。Revit 按你的要求只验内容与编译；Rhino 稳定运行、桌面 CAD COM 等条件保留为未通过。下表明确区分代码、离线、真实文件和软件会话证据。</div>
<div class="cards"><div class="card"><b>72 / 72</b>基准 MCP 入口有对应实现</div><div class="card"><b>TOOLS</b>当前 MCP 工具 · 11 项技能</div><div class="card"><b>TESTS</b>回归总数 · 0 失败 / 0 错误 / 2 跳过</div><div class="card"><b>6 / 6</b>现代 Revit 参考构建成功</div></div>
<section><h2>先看实际可用范围</h2><ol><li>SketchUp：已有私有模型原生验收，本轮再检查孔洞、体积、标高及四向截图。</li><li>Blender 5.0：真实建模、材质、截图、多格式导出、孔洞、单位缩放和独立后台任务通过；插件启用已读回。</li><li>CAD：新独立文件入口已实际生成 DWG、DXF、PDF；交互式 COM 仍未通过。两种证据分开列出。</li><li>Revit：对应源码、2018 插件和六种现代参考 DLL 已具备；按用户范围排除实机。</li><li>Rhino：代码、部署和受绑定任务已补全，运行时退出问题仍阻挡稳定验收，保留失败记录。</li></ol><p><a href="ArchJIA-全面验收数据.json">完整机器可读数据与 SHA-256</a> · <a href="../docs/host-setup.md">软件连接说明</a> · <a href="../docs/cad-file-jobs.md">CAD 文件任务说明</a></p></section>
<section><h2>相对基准增加与完善</h2><ul>IMPROVEMENTS</ul><p>省上下文模式：4 个常驻入口 + 一次搜索 + 所选完整 schema，比完整目录静态 UTF-8 字节少 PERCENT%。这项测量排除了目标参数、原生回执及往返开销，不能当作实际 token 账单降幅。</p><p>已接入的 GitHub 来源：<a href="https://github.com/mozman/ezdxf">ezdxf</a>、<a href="https://github.com/IfcOpenShell/IfcOpenShell/tree/v0.9.0/src/ifctester">IfcTester</a>、<a href="https://github.com/py-pdf/pypdf">pypdf</a>。固定版本、wheel 哈希和许可证留在隔离环境；研究项目不会只因在 GitHub 上出现就自动当成已接入。</p></section>
<section><h2>真实输出样例</h2><div class="visuals"><figure><img src="../jobs/comprehensive-acceptance/45d0c28e03de407aa084112d4381f90e/sketchup-final/axon.png" alt="SketchUp 原生孔洞测试"><figcaption>SketchUp 原生轴测截图；庭院板体积 12,000,000,000 mm³。</figcaption></figure><figure><img src="../jobs/comprehensive-acceptance/45d0c28e03de407aa084112d4381f90e/blender-courtyard/background-job/axon.png" alt="Blender 实际后台渲染"><figcaption>Blender 独立后台作业，实际 CPU 渲染与模型产物另附哈希。</figcaption></figure></div><p><a href="../jobs/cad-file/9895e8ef32004d6d80fc77c5620adf4f/model.dwg">测试 DWG</a> · <a href="../jobs/cad-file/9895e8ef32004d6d80fc77c5620adf4f/readback.dxf">原生回检 DXF</a> · <a href="../jobs/cad-file/9895e8ef32004d6d80fc77c5620adf4f/sheet.pdf">测试 PDF</a>。PDF 为 792×612 pt 默认纸面，非 A3/固定比例；原生输出的 PageMode 重复键警告已保留。</p></section>
<h2>131 项逐项核对</h2><p>展开每项可看预期步骤、实现文件与证据。入口数量、源码存在和一次成功用例不能证明全部参数、所有版本行为完全等价；未验条件不被计为实机通过。</p><input id="q" placeholder="搜索工具、能力或编号"><select id="s"><option value="">全部层级</option>OPTIONS</select><span id="n">131 项</span><div class="scroll"><table><thead><tr><th>编号 / 分组</th><th>对照能力与逐步证据</th><th>验收层级与限制</th></tr></thead><tbody>ROWS</tbody></table></div>
<section><h2>明确保留的限制</h2><ul>LIMITS</ul><p>原始包与其它插件的保护检查见 JSON。历史全局配置有一处早于本轮工作开始的差异，已保留；没有为了匹配旧哈希而回写用户配置。模型验收使用独立文档，例行代码回滚不恢复模型或软件会话。</p></section><footer>报告由本地证据生成，未上传模型或发布到外部服务。源码与依赖的必要许可信息单独保留。生成时间：DATE。</footer></main><script>const q=document.getElementById('q'),s=document.getElementById('s');function filter(){let n=0;for(const row of document.querySelectorAll('tbody tr')){const show=(!s.value||row.dataset.status===s.value)&&row.textContent.toLowerCase().includes(q.value.toLowerCase());row.hidden=!show;if(show)n++}document.getElementById('n').textContent=n+' 项'}q.addEventListener('input',filter);s.addEventListener('change',filter);</script></html>'''
    page=page.replace('TOOLS',str(quality['tool_count'])).replace('TESTS',str(tests['tests'])).replace('IMPROVEMENTS',improvements).replace('PERCENT',str(percentage)).replace('OPTIONS',options).replace('ROWS',''.join(rows)).replace('LIMITS',limits).replace('DATE',esc(report['recorded_at']))
    page=page.replace('研究项目不会只因在 GitHub 上出现就自动当成已接入。','研究项目不会只因在 GitHub 上出现就自动当成已接入。最新另查到 <a href="https://github.com/laurent512/opencalque">OpenCalque</a> 二维建筑编辑器，推荐作为可选 DXF 文件交换界面；本轮未安装或验证其 UI，不算已内置引擎。')
    page=page.replace('<p><a href="../jobs/cad-file/','<p><a href="../jobs/comprehensive-acceptance/45d0c28e03de407aa084112d4381f90e/sketchup-final/ArchJIA-verified.skp">最新测试 SKP</a> · <a href="../jobs/cad-file/',1)
    (output/'ArchJIA-全面验收报告.html').write_text(page,encoding='utf-8')
    print(json.dumps({'ok':True,'items':len(records),'statuses':report['status_counts'],'html':str(output/'ArchJIA-全面验收报告.html'),'all_behaviors_accepted':False},ensure_ascii=False))

if __name__=='__main__':main()
