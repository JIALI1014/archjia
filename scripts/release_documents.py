"""Public release facts generated from the selected catalog and test freeze."""
import copy,html,json

def generate(version,flavor,inventory,evidence,previous=None):
 esc=html.escape;tests=(evidence or {}).get('code_tests',{});count=tests.get('tests');skipped=tests.get('skipped')
 data=copy.deepcopy(previous or {});data.update(schema_version='archjia-public-release-review/2',product='ArchJIA',release_name='ArchJIA 新手小白配置包',version=version,date='2026-12-13',flavor=flavor,current_tools=inventory['tool_count'],skill_count=inventory['skill_count'],automated_tests={**tests,'status':'随构建验证源码冻结；最终归档另有字节验收'},all_behaviors_accepted=False,current_live_connections_certified=False)
 stage3=[
  ('C25','可选托管安装','完整版本槽、稳定配置/任务/凭据；项目登记和用户配置导出独立选择。未设置NTFS只读ACL，未声称AI客户端已加载。'),
  ('C27','代码与运行时联合回退','同一槽选择代码、Python、Node及本地库；健康失败回退旧槽。每次切换宿主写入重新待验，文件切换不恢复模型或宿主内存。'),
  ('C28','自有组件恢复','首次基线、升级检查点、提交/恢复失败标记及组收据。组恢复不是跨组件原子事务，未知状态保持待处理。'),
  ('C29','完整移除预览','清单/哈希绑定、外置备份、自有组件恢复后逐项移除；未知、修改文件和模型保留。运行中listener内存凭据不会因删除磁盘文件自动失效。'),
  ('C30','受信源与签名工具','RSA-SHA256离线签名/验签、主机/大小/哈希约束、轮换吊销和序号防回放。没有真实自有HTTPS运营或发行者身份认证证据。'),
  ('C31','可执行发行契约','必需文件、版本、协议、配置/ABI、源码验收和私有材料扫描。当前只发行开发者预览，不能用自填字段晋升正式版。'),
  ('C33','统一构建与可复现','目录、版本、技能和工具计数由选定内容生成；固定封装参数，双构建比较在外部收据记录。'),
  ('C34','core/full/可选组件','core只带基础代码和Python；interop、engineering、scene、render独立分包。工程包依赖interop，缺模块明确降级。'),
  ('C07','现成SketchUp附件','assets/plugins/archjia_bridge.rbz与自动部署使用同一成员清单；实际成员数及散列由本轮构建记录，包含局部工作台模块与面板资源。不含token或固定工程根。未做本轮扩展管理器GUI新配置手工导入实测。')]
 data['stage3_acceptance']=[{'id':i,'name':n,'scope':s,'release_status':'IMPLEMENTED_PREVIEW','native_all_versions_verified':False} for i,n,s in stage3]
 if 'recipient_script_tests' in data:data['historical_stage2_recipient_tests']=data.pop('recipient_script_tests')
 data['features']=[{'name':name,'implementation':scope,'scope':'维护/发行实现范围；没有据此声明全版本实机通过。'} for _,name,scope in stage3]
 data['signature_and_operations']={'production_https_feed':'NOT_CONFIGURED','publisher_identity':'NOT_INDEPENDENTLY_VERIFIED','archjia_authenticode':'UNSIGNED','official_rbz_signature':'UNSIGNED','offline_signature_tests_are_production_identity':False}
 data['implementation_inventory_scope']='内容/接口清单不等于全部原生行为通过；当前工具和技能数量来自该构建的实际目录。验收数量不与原生或定向检查相加。'
 for row in data.get('items',[]):
  row.pop('all_implementation_included',None)
  row['acceptance_scope']='对应实现接口随core/full提供；可选引擎依赖按分包另查，不代表运行或全部行为通过。'
 data['known_differences']=['独立第二台干净Windows尚未实测；同机隔离不替代。','原版/新版全部参数、厂商、版本、部署组合的原生A/B尚未覆盖。','Revit开发机实机按用户要求排除；收件人的宿主、版本、文档和具体写入行为逐项另验。','CAD优先的阶段调度不等于任意软件之间的实时双向BIM同步；D5实际连接与接收变化须有当前会话证据。','完整移除保留未知/修改文件、稳定数据与模型；物理文件移除不撤销运行中的桥接内存。','Authenticode、SketchUp官方RBZ签名和自有真实HTTPS运营均无生产证明。','受支持联合槽契约为Windows x64、CPython 3.13 ABI；其它ABI或平台要单独适配与验收。']
 data['recipient_delivery']={'acceptance_package_prepared':True,'clean_windows_verified':False,'independent_machine_verified':False,'ai_client_loaded_verified':False,'full_delivery_acceptance_passed':False}
 data['package_freeze']={'status':'由统一构建封存；最终清单、ZIP、双构建及收件验收见外部报告','self_manifest_hash_embedded':False}
 data['recipient_readiness']='部署完成、AI客户端加载和认证工作文档可建模是三个状态，必须分别核对。'
 rows=''.join('<tr><td>'+esc(i)+'</td><td>'+esc(n)+'</td><td>'+esc(s)+'</td></tr>' for i,n,s in stage3)
 itemrows=''.join('<tr><td>'+esc(str(r.get('id','')))+'</td><td>'+esc(str(r.get('name','')))+'</td><td>'+esc(str(r.get('acceptance_scope','实现内容清单，原生行为另验')))+'</td></tr>' for r in data.get('items',[]))
 style='body{font:16px/1.7 system-ui,sans-serif;max-width:1150px;margin:32px auto;padding:0 24px;color:#173044}table{border-collapse:collapse;width:100%;margin:24px 0}td,th{border:1px solid #ccd6df;padding:12px;text-align:left;vertical-align:top}th{background:#eef4f8}code{overflow-wrap:anywhere}a{color:#156a9a}'
 summary='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ArchJIA 发布审查摘要</title><style>'+style+'</style><h1>ArchJIA '+esc(version)+' · '+esc(flavor)+'</h1><p>当前目录：'+str(inventory['tool_count'])+'个工具、'+str(inventory['skill_count'])+'项技能。代码验收：'+str(count)+'项，跳过'+str(skipped)+'项；最终归档完整性和同机验收单独记录。</p><p>'+esc(data['implementation_inventory_scope'])+'</p><h2>第三阶段维护与发行</h2><table><tr><th>编号</th><th>项目</th><th>范围与边界</th></tr>'+rows+'</table><h2>仍待验证</h2><ul>'+''.join('<li>'+esc(v)+'</li>' for v in data['known_differences'])+'</ul><h2>基准内容对应清单</h2><p>以下是实现清单，不作为100%行为等价证据。</p><table><tr><th>编号</th><th>内容</th><th>范围</th></tr>'+itemrows+'</table><p><a href="../新手小白配置教程.html">新手教程</a> · <a href="../docs/maintenance-release.md">维护与发行</a> · <a href="../docs/package-flavors.md">分包说明</a> · <a href="../docs/sketchup-rbz.md">RBZ导入</a> · <a href="ArchJIA-发布审查摘要.json">JSON清单</a></p></html>'
 readme=f'''# ArchJIA 新手小白配置包

Windows x64 · {version} · {flavor}

先完整解压，再双击 `Install ArchJIA.cmd`，在AI工具打开整个目录。软件安装、插件部署、AI客户端加载和文档可建模分别检查。

本目录有{inventory['tool_count']}个工具、{inventory['skill_count']}项技能。core提供基础原生桥接与无训练户型/墙壳；full另附全部可选依赖。可选包、托管槽、回退、移除预览见 [维护与发行](docs/maintenance-release.md) 和 [分包](docs/package-flavors.md)。

手工SketchUp附件：[archjia_bridge.rbz](assets/plugins/archjia_bridge.rbz)。它仍需本机配对和认证工作文档，未取得官方RBZ签名。

本包不含建模软件本体、商业许可、AI账号、模型权重或私有凭据；Computer Use由AI环境提供。开发者预览的真实范围见 [发布审查摘要](reports/ArchJIA-发布审查摘要.html)。第三方作者与许可证保留于NOTICE、THIRD_PARTY_NOTICES.md及licenses。
'''
 tutorial='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ArchJIA 新手小白配置教程</title><style>'+style+'</style><h1>ArchJIA 新手小白配置教程</h1><p>'+esc(version)+' · '+esc(flavor)+'</p><ol><li>完整解压到固定目录，不在压缩软件里运行。</li><li>双击 Install ArchJIA.cmd，按返回原因处理未安装软件、许可证、版本、文档和插件状态。</li><li>在AI工具打开整个目录，审阅项目加载提示并重新打开会话，输入“识别并配置ArchJIA，先读取目标软件当前文档，再按我的要求建模”。</li><li>双击 Generate Layout.cmd 可先生成本地户型候选；选择软件、尺寸、单位和要保留的模型。</li><li>若只需基础桥接和户型，用core；需要DXF/IFC/工程/Pascal/渲染来源时按分包说明明确安装。</li><li>可选托管安装先生成计划，审阅后应用，切换后每个宿主重新证明；不覆盖其它插件或关闭工作文档。</li><li>更新、回退和完整移除按维护说明操作。完整移除先外置备份，保留模型与未知文件；Windows自身运行时通过外部工作进程移除，查看外部回执确认完成。</li></ol><p>历史验收数字不代替这一版结果；本版验收、跳过与范围由发布审查摘要生成。第二台干净Windows、全部宿主版本、正式签名和真实运营不能由同机测试代替。</p><p><a href="reports/ArchJIA-发布审查摘要.html">本版审查</a> · <a href="docs/maintenance-release.md">维护与发行</a> · <a href="docs/package-flavors.md">分包说明</a> · <a href="docs/recipient-windows-acceptance.md">第二机清单</a></p></html>'
 first=f'ArchJIA 新手小白配置包 {version} / {flavor}\n\n完整解压 → Install ArchJIA.cmd → AI中打开整个目录 → 读取目标软件真实工作文档后建模。\n本版{inventory["tool_count"]}工具、{inventory["skill_count"]}技能。部署、客户端加载、文档连接分开检查。\ncore/full/可选包、托管安装、回退及移除预览见docs/maintenance-release.md；完整范围见reports/ArchJIA-发布审查摘要.html。\n不含宿主、许可证、AI账号、模型权重和开发者令牌；没有第二机或正式签名证明。\n'
 if 'archjia_task_layout_generate' in inventory.get('tool_names',[]):
  stage4=[
   ('C16','多边形/邻接/通达','纯Python有限网格矩形房间，真实边界、障碍和净尺寸硬检查；不是一般无解或规范证明。'),
   ('C17','净尺寸/真实门洞','显式外包、中心线、净面参考；墙内净宽深与面积、真实洞口、去重几何体积；不作工程量认证。'),
   ('C19','IFC属性与单位','真实IfcOpenShell/IfcTester、项目字段与mm/m单位映射；缺单位与不合格值明确失败。'),
   ('C20','工程前处理','HBJSON/几何/引擎输入标准例；EnergyPlus/Radiance年度结果尚未执行。'),
   ('C21','本地交接','实际SDK序列化、内容ID和diff；无云配置，远端往返未执行。'),
   ('C22','家具通行','旋转足迹与固定姿态连续平移扫掠；不验证旋转搬运、三维抬举或净高。'),
   ('C23','本地CPU出图','已生成户型重新验证重建，私有Blender Cycles CPU图像与回执；不依赖AI权重，不等于施工图。'),
   ('C24','真实用量入口','显式模型/API下比较实际usage、任务完成及几何一致；当前未配置，真实token/费用和节省率没有结果。'),
   ('C35','平台矩阵','Windows x64预览；macOS/Linux未构建/未实测，不能使用Windows二进制冒充跨平台。')]
  data['stage4_acceptance']=[{'id':i,'name':n,'scope':s,'scope_status':'IMPLEMENTATION_AND_INDEPENDENT_PREFLIGHT','all_external_conditions_passed':False} for i,n,s in stage4]
  data['real_model_usage_benchmark_passed']=False;data['cloud_roundtrip_passed']=False;data['annual_simulation_passed']=False
  more='<h2>第四阶段建筑任务</h2><table><tr><th>编号</th><th>功能</th><th>范围</th></tr>'+''.join('<tr><td>'+esc(i)+'</td><td>'+esc(n)+'</td><td>'+esc(s)+'</td></tr>' for i,n,s in stage4)+'</table><p><a href="../docs/architecture-tasks-start.html">建筑任务新手入口</a> · <a href="../docs/architecture-tasks.md">任务与标准例说明</a></p>'
  summary=summary.replace('<h2>基准内容对应清单</h2>',more+'<h2>基准内容对应清单</h2>')
  readme+='\n建筑任务新入口：双击 `Architecture Tasks ArchJIA.cmd` 查看 [任务教程](docs/architecture-tasks-start.html)。多边形/邻接/净尺寸、真实门洞、家具通行、IFC单位与本地交接各自预检和标准案例；本地CPU出图需要已安装Blender。云、API用量、年度仿真与其它平台分别检查。\n'
  tutorial=tutorial.replace('</html>','<p><a href="docs/architecture-tasks-start.html">多边形户型、家具和真实本地出图：建筑任务教程</a>；也可双击 Architecture Tasks ArchJIA.cmd 查看帮助。</p></html>')
  first+='建筑任务：Architecture Tasks ArchJIA.cmd → docs/architecture-tasks-start.html；每个后端先preflight再standard-case。\n'
 if 'archjia_presentation_build' in inventory.get('tool_names',[]):
  data['presentation_workflow']={'entry':'Presentation ArchJIA.cmd','guide':'docs/architecture-presentation.md','backend':'PptxGenJS 4.0.1 with bundled Node','required_optional_group':'scene','themes':['black-gold','white-paper'],'content':['任务与场地','概念推演','CAD平立剖','模型与空间','材料与真实效果图','技术依据','方案回应及下一步'],'outputs':['editable PPTX','speaker notes','source image SHA-256 inventory','HTML content review'],'validation_scope':'Preflight, input plan, real PPTX build and OOXML/media/notes/bounds validation are separate from native capture and visual PowerPoint review.','recipient_native_capture_certified':False,'recipient_pptx_visual_review_certified':False,'d5_automated_control_certified':False}
  data['github_skill_integration_scope']='技能和固定来源适配只提供其记录的能力；新增客户端、宿主、D5与外部后端逐项预检，不以SKILL.md或安装记录替代真实结果。'
  section='<h2>建筑方案汇报与 PPTX</h2><p>新增从任务、场地、概念、CAD平立剖到模型、空间、材料、效果图和技术依据的汇报路线。独立整理素材来源与演讲备注，生成可编辑文字、图注、表格和标注。</p><p>full 包含固定 PptxGenJS 与随包 Node；core 需同版 optional-scene。两种主题为黑金与白底图纸。真实取图、PPTX结构检查和PowerPoint可视检查分别记录；D5本地图片交接不等于D5自动控制。</p><p><a href="../docs/architecture-presentation.md">完整汇报教程</a> · <a href="../skills/archjia-design-reporting/SKILL.md">方案叙事</a> · <a href="../skills/archjia-slide-design/SKILL.md">PPT视觉</a></p>'
  summary=summary.replace('<h2>基准内容对应清单</h2>',section+'<h2>基准内容对应清单</h2>')
  readme+='\n建筑汇报：`Presentation ArchJIA.cmd` → [完整方案与 PPTX 教程](docs/architecture-presentation.md)。先按对象和时长组织场地、概念、平立剖、模型/材料、效果图及技术依据，再运行 preflight/plan/build/validate。生成可编辑 PPTX、讲稿、源图散列和内容审阅页；原生取图和真实软件视觉检查分别进行。full 已带本地后端，core 需要 optional-scene。\n'
  tutorial=tutorial.replace('</html>','<h2>建筑方案汇报</h2><p>双击 Presentation ArchJIA.cmd 查看帮助，或让 AI 使用建筑汇报技能。按项目对象、阶段和时间组织讲解，先读取本地设计图纸/模型视图/真实效果图，再审阅分页；缺资料保持待补充，不编造设计结论。</p><p><a href="docs/architecture-presentation.md">平立剖取图、方案讲解、黑金/白底 PPTX 与验证</a>。full 带本地 Node/PptxGenJS；core 需要同版 optional-scene。</p></html>')
  first+='建筑汇报：Presentation ArchJIA.cmd → docs/architecture-presentation.md；包括方案叙事、图纸/模型素材、两主题PPTX与讲稿，先preflight/plan再build/validate。\n'
 if 'archjia_presentation_pdf_images' in inventory.get('tool_names',[]):
  data['presentation_pdf_images']={'entry':'scripts/report_pdf.py','required_optional_group':'interop','backend':'Pinned local PDFium/Pillow','scope':'Selected actual PDF pages to PNG with source SHA-256, paper dimensions and DPI; preserves the source PDF. This does not certify physical print scale or drawing correctness.','external_service_required':False}
  readme+='\nCAD/设计 PDF 取图：`scripts/report_pdf.py preflight`，再按汇报需要将真实 PDF 指定页转为 PNG。此路线需要 full 或 optional-interop，保留原 PDF、源哈希、纸张尺寸和 DPI；转图不认证图纸比例或设计正确性。\n'
  tutorial=tutorial.replace('</html>','<p>已有 CAD/设计 PDF 时，先用 scripts/report_pdf.py preflight 检查随包 PDFium/Pillow，再转换需要的页为 PNG 用于汇报；需 full 或 optional-interop，不上传云端，保留源 PDF。</p></html>')
  summary=summary.replace('<h2>基准内容对应清单</h2>','<h2>PDF 图纸进入汇报</h2><p>固定本地 PDFium/Pillow 将真实 PDF 指定页栅格化为 PNG，记录纸张尺寸、DPI和源哈希。该组件随 full/interop；图片导出不代替 CAD 出图比例和图纸内容核验。</p><h2>基准内容对应清单</h2>')
 data['existing_window_connection']={'guide':'docs/host-setup.md','release_note':'docs/release-0.4.6.md','historical_connection_scope':'0.4.6 developer-machine read-only connection investigation; current end-to-end evidence is separate.','cad_collection_probe':'Inspect the collection itself with Get-Member -InputObject; never infer empty ModelSpace lacks Add methods.','rhino_command_submission':'Use actual command input with the selected engine, then inspect bootstrap receipts and authenticated document identity; setting an edit value alone is not execution evidence.','preserve_existing_process_and_document':True,'historical_0_4_6_readonly_connections_verified':['sketchup','cad','rhino'],'historical_0_4_6_geometry_mutation_tested':False,'recipient_connection_certified':False,'recipient_state_or_credentials_included':False}
 readme+='\n已打开软件原位连接：见 [宿主配置](docs/host-setup.md) 和 [0.4.6连接修复](docs/release-0.4.6.md)。CAD 空 ModelSpace 的能力探测已修复；Rhino 按实际引擎提交命令并核对启动回执和真实文档。保持现有进程/文档，不用新窗口代替；未保存文档、单位与脚本授权分别核对。新电脑必须重新握手。\n'
 tutorial=tutorial.replace('</html>','<h2>使用已经打开的软件窗口</h2><p>明确目标软件和当前文档后，先读取进程/文档标识再开始操作。CAD 的 COM 与 AI 执行环境需权限一致；Rhino 按选定引擎输入真实启动命令，检查启动回执与认证文档，不能只凭命令框出现文字判断连接。保留未保存文档；不自动新建软件/模型，也不自动改变单位。</p><p><a href="docs/host-setup.md">现有窗口连接步骤</a> · <a href="docs/release-0.4.6.md">本版修复说明</a>。本包不附开发机连接状态，每台收件电脑单独验证。</p></html>')
 summary=summary.replace('<h2>基准内容对应清单</h2>','<h2>现有窗口连接修复</h2><p>CAD 空集合能力探测改为检查集合对象本身，避免空图误报无 Add 方法。Rhino 连接说明补充真实命令提交、引擎选择、启动回执与文档核对。0.4.6 的开发机三软件读取连接记录属于历史证据；新电脑不得继承开发机连接状态。</p><p><a href="../docs/host-setup.md">原位连接步骤</a> · <a href="../docs/release-0.4.6.md">历史修复与范围</a></p><h2>基准内容对应清单</h2>')
 first+='现有窗口：docs/host-setup.md；先核对实际进程/文档，保留未保存内容，不自动改变单位。CAD/Rhino原位连接修复见docs/release-0.4.6.md；收件电脑重新验证。\n'
 data['cad_first_live_workflow']={'entry':'Live Workflow ArchJIA.cmd','cli':'scripts/live_workflow.py','guide':'docs/live-workflow.md','release_note':'docs/release-0.4.7.md','sequence':['reviewed shared revision','current CAD native drawing and readback','bound SketchUp and Rhino native execution','external D5 LiveSync evidence','actual presentation result'],'current_cad_document_is_explicit':True,'source_hash_and_document_identity_gates':True,'automatic_replay_after_uncertain_write':False,'arbitrary_bidirectional_bim_sync':False,'d5_api_or_mcp_bundled':False,'d5_current_session_required':True,'recipient_full_chain_certified':False,'developer_live_acceptance_scope':'Actual host execution evidence is recorded outside the clean recipient payload; prepared scripts and passing unit tests do not certify the full chain.'}
 data['cad_first_live_workflow']['d5_preconditions']=['saved current SKP path before binding','nonempty native SU model and saved intended revision','official Connect and LiveSync enabled in the actual session','actual before/after model change observed in D5']
 readme+='\n可见联动：见 [CAD优先的工作流](docs/live-workflow.md) 与 [0.4.7更新说明](docs/release-0.4.7.md)。先确认共同方案版本，再在指定CAD当前文档绘制并读回，之后推进绑定的SU/Rhino建模，D5真实接收和汇报结果分别核对。要接入D5，先确定当前SKP保存路径，建模后保存实际修订，再由官方插件Connect并开启LiveSync，观察模型变化。`scripts/live_workflow.py`记录阶段与证据，上一阶段未核验不能提前报完成；不是任意CAD/SU/Rhino模型的通用双向实时同步。\n'
 tutorial=tutorial.replace('</html>','<h2>CAD先出图，再推进多软件</h2><p>明确同一版方案、毫米尺寸和目标文档，先保存SU/Rhino的目标路径再固定身份绑定。先在当前CAD生成并核验图纸，再推进SU与Rhino的绑定建模。SU模型非空且已保存实际修订后，由官方插件Connect到D5并开启LiveSync；模型变化在D5中实际出现后才能记录该阶段完成。按钮或偏好项状态不能代替实际接收证据。最后把真实图纸、模型视图和渲染结果送入汇报。</p><p><a href="docs/live-workflow.md">阶段调度、继续执行及异常处理</a> · <a href="docs/release-0.4.7.md">本版范围</a>。安装成功、脚本准备好或技能存在都不能替代这条链的实际验收。</p></html>')
 summary=summary.replace('<h2>基准内容对应清单</h2>','<h2>CAD优先的可见联动</h2><p>增加共享版本和阶段证据的调度入口；CAD当前图纸绘制/读回在前，SU/Rhino执行在后。D5沿官方插件路线，真实接收变化单独核对；汇报使用实际产物。失败或不确定结果保留现场，不自动重放。当前文档支持不改变原有新文档默认兼容路线。</p><p>该实现不证明任意软件间的无损双向BIM同步，也不把开发机结果写成收件人已连接。</p><p><a href="../docs/live-workflow.md">可见联动说明</a> · <a href="../docs/release-0.4.7.md">版本范围</a></p><h2>基准内容对应清单</h2>')
 first+='可见联动：scripts/live_workflow.py；先阅读docs/live-workflow.md，CAD当前图纸核验→SU/Rhino同版执行→D5实际接收→汇报实际结果；未核验的阶段不算完成。\n'
 data['sketchup_document_identity']={'release_note':'docs/release-0.4.8.md','binding':'process, live document session nonce and normalized saved path','model_guid_is_revision_information_only':True,'same_document_same_path_save_preserves_binding':True,'save_as_new_open_or_process_restart_requires_fresh_binding':True,'geometry_and_source_revision_verification_remains_required':True,'already_loaded_host_updated_by_package_copy':False,'recipient_native_identity_acceptance_certified':False}
 readme+='\nSketchUp保存与联动：见 [0.4.8修复说明](docs/release-0.4.8.md)。同一打开文档的普通保存保持身份绑定，保存修订GUID单独记录；另存路径、新建、重开或进程重启仍要读取新身份。几何变化仍按原生对象、版本和源哈希核对。更新磁盘文件不会自动替换已有软件进程中的模块。\n'
 tutorial=tutorial.replace('</html>','<h2>SketchUp保存后的文档身份</h2><p>0.4.8将打开文档的会话绑定与保存修订GUID分开，避免同一文档正常保存被误报为换文档。另存到不同路径、新建、重开或重启进程后重新读取身份；升级桥接后也需重新检查版本并准备新的受审清单，保留旧任务结果，不自动重放。</p><p><a href="docs/release-0.4.8.md">本版保存绑定修复</a>。稳定身份不替代几何、D5或最终汇报验收。</p></html>')
 summary=summary.replace('<h2>基准内容对应清单</h2>','<h2>SketchUp文档会话绑定</h2><p>修复普通修改并保存导致GUID变化后误报DOCUMENT_CHANGED的问题。会话随机标识、进程及规范路径用于绑定，model_guid只作修订信息；另存路径、新建、重开和进程重启仍须新鲜身份。该修复不证明全部宿主版本、D5接收或最终PPT已经通过。</p><p><a href="../docs/release-0.4.8.md">0.4.8修复与升级步骤</a></p><h2>基准内容对应清单</h2>')
 first+='SketchUp保存绑定：docs/release-0.4.8.md；普通保存保留同一文档身份，另存/新建/重开/进程重启重新读取绑定；升级后不复用旧身份或自动重放未知任务。\n'
 data['quality_skills']={'guide':'docs/quality-workflow.md','selection':'docs/github-skill-selection-20261130.md','skill_count':inventory['skill_count'],'native_host_certified_by_skill_install':False}
 readme+='\n制图与模型质量：见 [质量工作流](docs/quality-workflow.md)，包含原生尺寸读回、精细构件、实体/网格、楼层和PPT插版检查。来源及验证范围见 [GitHub技能选择](docs/github-skill-selection-20261130.md)。\n'
 first+='制图与模型质量：docs/quality-workflow.md；先选当前任务的检查与案例，再进入实际文档。\n'
 tutorial=tutorial.replace('</html>','<h2>制图、精细建模与汇报检查</h2><p><a href="docs/quality-workflow.md">质量工作流</a>提供CAD尺寸与图层、SketchUp构件、Rhino实体、Blender网格、Revit楼层以及PPT清晰度和可编辑流线图的实际入口。按任务读取，对照项目参数和当前修订验收。</p><p><a href="docs/github-skill-selection-20261130.md">GitHub来源、选择理由及验证范围</a>。</p></html>')
 data['coordination_delivery']={'guide':'docs/coordination-workflow.md','selection':'docs/github-workflow-selection-20261130.md','questions':'docs/workflow-questions-20261130.md','remaining_actions':'docs/remaining-actions-20261130.md','coordinate_observations_require_native_or_sdk_collection':True,'numeric_checks_certify_native_execution':False,'arbitrary_bim_roundtrip_certified':False,'actual_pdf_plot_scale_certified':False}
 readme+='\n同版衔接：见 [坐标、构件和交付流程](docs/coordination-workflow.md)，包含 A1—A4 纸空间及 IFC 问题复查。附 [图片质疑解释](docs/workflow-questions-20261130.md)、[GitHub补充调研](docs/github-workflow-selection-20261130.md) 与 [仍需协助](docs/remaining-actions-20261130.md)。数值观察与真实宿主证据分别验收。\n'
 first+='同版坐标、纸空间和IFC问题复查：docs/coordination-workflow.md。质疑解释与待办：docs/workflow-questions-20261130.md、docs/remaining-actions-20261130.md。\n'
 tutorial=tutorial.replace('</html>','<h2>同一版模型、图纸和汇报</h2><p>先确定主模型、单位、原点、构件ID与修订。坐标检查读取新鲜宿主/API或SDK观察，CAD纸空间设置仍须核验实际PDF输出，IFC问题按GUID重导出复查。</p><p><a href="docs/coordination-workflow.md">衔接流程</a> · <a href="docs/workflow-questions-20261130.md">常见质疑与证据</a> · <a href="docs/remaining-actions-20261130.md">需要协助的事项</a></p></html>')
 summary=summary.replace('<h2>基准内容对应清单</h2>','<h2>坐标、图纸和构件衔接</h2><p>新增同源修订和文档绑定检查、A1—A4锁定视口纸空间、IFC GUID问题追踪。教学与声明数据不得作为真实宿主联动证据，实际PDF设备和D5接收各自核对。</p><p><a href="../docs/coordination-workflow.md">衔接说明</a> · <a href="../docs/remaining-actions-20261130.md">待办与协助</a></p><h2>基准内容对应清单</h2>')
 data['adobe_graphics']={'guide':'docs/graphics-reporting-workflow.md','native_transport':'Windows existing-session COM and JSX','applications':['photoshop','illustrator','indesign'],'native_all_versions_verified':False,'current_document_certified_by_registration':False}
 readme+='\n建筑设计图纸与图册：见 [Adobe图形汇报](docs/graphics-reporting-workflow.md)。PS分层表现、Illustrator原生矢量图解、InDesign链接与多页排版均有原生执行入口；需要接收者安装且打开对应软件和文档。\n'
 first+='设计图纸、展板与图册：docs/graphics-reporting-workflow.md；Adobe软件与许可证由使用者准备，先检查当前文档连接。\n'
 tutorial=tutorial.replace('</html>','<h2>建筑图形汇报与图册</h2><p>PS处理分层表现，Illustrator绘制可编辑矢量图解，InDesign排版图册与展板。先读取当前原生文档身份，再执行同版素材绑定的JSX。准备脚本、实际软件执行与最终PDF检查分别记录。</p><p><a href="docs/graphics-reporting-workflow.md">完整流程与工具</a> · <a href="docs/release-0.6.0.md">本版范围</a></p></html>')
 if 'archjia_workbench_open' in inventory.get('tool_names',[]):
  data['local_workbench']={'guide':'docs/local-workbench.md','skill':'skills/archjia-local-workbench/SKILL.md','release_note':'docs/release-0.7.0.md','applications':['sketchup','rhino'],'operations':['freeze whole objects','temporary geometry preview','translation_mm','positive scale','rotation_z_deg','object display color','single native apply','cancel preview'],'native_floating_panel':True,'registered_docking_panel':False,'model_api_called_by_plugin':False,'automatic_chat_submission':False,'current_client_mcp_required':True,'write_scope':'portable roots without managed or any relocation markers','fingerprint_scope':'Supported native geometry/attributes/dependencies only; not all external textures, PBR resources or plugin state.','sdk_doubles_are_native_gui_acceptance':False,'current_native_gui_acceptance_certified':False,'automatic_replay':False}
  readme+='\n三维局部编辑：在 SU / Rhino 原生视口选择完整构件，让当前 AI 会话使用 [局部工作台技能](skills/archjia-local-workbench/SKILL.md)，按 [教程](docs/local-workbench.md) 打开面板、冻结范围、预览并接受或取消。用冻结的毫米尺寸计算比例，不依赖之后改过的选择。面板要求只存本地草稿，不自动调用 API 或发送聊天。首版直接写入仅支持无托管、无任何迁移标记的 portable 根；对象色不等于 PBR，SU 面色可能覆盖实例色。模拟测试与真实宿主窗口、写入和撤销分别验收；见 [0.7.0 范围](docs/release-0.7.0.md)。\n'
  first+='SU/Rhino局部修改：docs/local-workbench.md → skills/archjia-local-workbench/SKILL.md；原生选择→冻结scope→临时预览→按授权接受或取消。当前聊天通过MCP承接，面板只存本地要求。仅无托管/迁移标记portable根可直接写入；不删标记强行通过。部署后另验真实面板与案例。\n'
  tutorial=tutorial.replace('</html>','<h2>只修改选定的三维构件</h2><ol><li>保持需要修改的 SU / Rhino 原文档打开，先让 AI 检查真实连接和已加载的工作台能力。包更新不会自动重载运行中的插件。</li><li>在软件原生视口选择完整构件。SU 首版只接受顶层组/组件实例，Rhino 只接受普通完整曲线、网格、Brep 或挤出体。</li><li>在当前 AI 会话输入“读取当前选区，打开局部工作台，冻结范围，先预览我的修改”。AI 使用冻结的毫米尺寸计算比例，预览不提交正式几何。</li><li>核对预览后按实际授权接受或取消。冻结后模型变化会使旧计划失效；应用后可使用宿主自身撤销，随后重新冻结。超时或恢复不完整先查现场，不重复提交。</li><li>面板填写的要求只保存在本地收件箱；告诉当前聊天“读取工作台待处理要求”才由当前会话承接，不自动启动API或聊天。</li></ol><p>首版直接写入仅支持无托管与任何迁移标记的 portable 根；不要删除标记绕过维护流程。对象颜色不是完整PBR材质，SU内部面色可能覆盖实例色；未支持的实体和外部资源不能宣称完全保护。源码/SDK替身测试与真实面板、预览、应用和撤销分别验收。</p><p><a href="docs/local-workbench.md">准确范围与限制</a> · <a href="skills/archjia-local-workbench/SKILL.md">AI使用路由</a> · <a href="docs/release-0.7.0.md">0.7.0更新说明</a></p></html>')
  summary=summary.replace('<h2>基准内容对应清单</h2>','<h2>SU / Rhino 三维局部编辑</h2><p>新增冻结选区、临时几何预览和按冻结对象提交的原生工作台。位移、正向比例、Z轴旋转和对象色采用有限参数；不提供任意脚本编辑或面板自动API。只支持无托管/迁移标记的portable根；外部贴图与全部PBR资源没有完整保护。</p><p>原生SDK替身测试和接口反射不作为GUI通过证明。实际窗口、当前文档、预览不写入、选区应用、范围外保持及原生撤销另验。</p><p><a href="../docs/local-workbench.md">工作台说明</a> · <a href="../docs/release-0.7.0.md">0.7.0范围</a></p><h2>基准内容对应清单</h2>')
 if 'archjia_canvas_open' in inventory.get('tool_names',[]):
  data['design_canvas']={'guide':'docs/design-canvas.md','skill':'skills/archjia-design-canvas/SKILL.md','applications':['sketchup','rhino'],'image_canvas':True,'current_client_image_capability_required':True,'automatic_chat_submission':False,'native_geometry_modified_by_image_edit':False,'region_outside_pixels_preserved_by_composite':True,'fresh_native_acceptance_required':True}
  readme+='\n截图设计画布：从 SU / Rhino 视口截图或导入图片，在独立画布选择卡片、框选局部并输入要求。由当前支持图片编辑的 AI 会话读取任务，真实结果作为新卡片回到画布；原图保留。先确认效果图，再另行修改三维模型。见 [设计画布](docs/design-canvas.md)。面板不会自动向聊天发送消息或借用客户端登录凭据。\n'
  first+='截图、图片选择与局部改图：docs/design-canvas.md；在当前聊天说“打开SU设计画布”，之后说“读取画布待处理任务”。有真实图片编辑能力才执行生成，无能力不能假称完成。效果图确认后另改原生模型。\n'
  tutorial=tutorial.replace('</html>','<h2>截图与图片设计画布</h2><ol><li>打开所需 SU / Rhino 文档，让当前会话检查连接并打开设计画布。</li><li>截取原生视口，或导入、拖入、粘贴PNG/JPEG。选择图片或框选局部区域，输入想改成什么。</li><li>提交到本地任务后，在当前聊天说“读取画布待处理任务”。当前客户端使用实际可用的图片编辑能力生成结果，再登记回画布。</li><li>原图与结果各自保留。局部结果合成时保留框选外像素；先确认效果，再单独授权模型修改。</li></ol><p>画布本身不调用模型API、不复制客户端登录凭据、不自动修改原生几何。无真实结果时任务保持等待。<a href="docs/design-canvas.md">详细说明</a></p></html>')
 if 'archjia_deck_review' in inventory.get('tool_names',[]):
  data['delivery_review']={'guide':'docs/delivery-review.md','tools':['archjia_revision_review','archjia_dimension_review','archjia_deck_review'],'local_only':True,'native_geometry_verified':False,'playback_verified':False}
  readme+='\n## 交付复核\n\n双击 Delivery Review ArchJIA.cmd 运行教学样例。把 PPTX 拖上去可清点图片。变更影响、跨软件尺寸、效果图验收的实操见[交付复核指南](docs/delivery-review.md)。检查在本地完成，当前 AI 客户端决定模型和图片能力。\n'
  first='交付复核入门   双击 Delivery Review ArchJIA.cmd，看到教学示例中 20 mm 偏差被发现即运行正常。可拖入 PPTX 清点图片，正式核对见 docs/delivery-review.md。\n'+first
  tutorial=tutorial.replace('</html>','<h2>交付前的三个问题</h2><ol><li>哪个版本可以发？核对工作件和交付件，按依赖列出复查范围。</li><li>模型和图纸尺寸一致吗？以 CAD 为基准，按楼层与构件核对实测记录。</li><li>效果图在哪几页？拖入 PPTX 清点图片，再用核准原图和目标清单复核。</li></ol><p><a href="docs/delivery-review.md">看清单示例</a> · <a href="docs/release-0.9.0.md">查看本次升级</a></p></html>')
  summary=summary.replace('</html>','<h2>交付复核</h2><p>支持文件摘要、依赖、尺寸与汇报图片核对。原生文档操作、图纸质量和实际播放分别验收。<a href="../docs/delivery-review.md">详细范围</a></p></html>')
 if 'archjia_project_brief' in inventory.get('tool_names',[]):
  data['project_workflow']={'guide':'docs/project-workflow.md','editor':'docs/project-start.html','tools':['archjia_project_brief','archjia_mesh_detail','archjia_sheet_detail'],'native_writes':False,'code_compliance_verified':False}
  readme+='\n## 开始自己的项目\n\n打开[离线项目表](docs/project-start.html)，输入项目的用途、分区、预算、空间与连接关系，选择所需输出。下载清单后拖到 Delivery Review ArchJIA.cmd。详见[项目指南](docs/project-workflow.md)。\n'
  first='新项目   打开 docs/project-start.html，自行填表或载入 docs/project-examples 内的教学 JSON。下载后拖到 Delivery Review ArchJIA.cmd 即可检查。图纸和模型精查详见 docs/project-workflow.md。\n'+first
  tutorial=tutorial.replace('<body>','<body><h2>从自己的项目开始</h2><p><a href="docs/project-start.html">填写项目任务书</a> · <a href="docs/project-workflow.md">空间、制图与模型检查</a></p><p>导入 docs/project-examples 里的任意示例或新建空表。下载项目清单后，将它拖到 Delivery Review ArchJIA.cmd 查看面积与流线。样例值只用于教学。局部工作可直接描述修改目标。</p>')
  if 'docs/project-start.html' not in tutorial:
   tutorial=tutorial.replace('</html>','<h2>多类型设计</h2><p><a href="docs/project-start.html">填写项目任务书</a> · <a href="docs/project-workflow.md">图模深化</a></p></html>')
  summary=summary.replace('</html>','<h2>项目策划、制图与建模</h2><p>本机离线检查面积、连通性、DXF 直接标注和 OBJ 网格。原生模型及合规性需另验。<a href="../docs/release-0.10.0.md">本版说明</a></p></html>')
 return {'README.md':readme,'00-先看这里.txt':first,'PREVIEW_NOTICE.txt':f'ArchJIA {version} / {flavor} — 开发者预览\n部署不等于工作文档已连接。正式签名、自有HTTPS运营及独立第二机未认证。\n','新手小白配置教程.html':tutorial,'reports/ArchJIA-发布审查摘要.html':summary,'reports/ArchJIA-发布审查摘要.json':data}
