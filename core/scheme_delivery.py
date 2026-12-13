"""Evidence policy for full scheme decks; existing generic decks stay compatible."""
from core import render_delivery as render

SCHEMA='archjia-scheme-policy/1'
STAGES=('brief','site','concept','massing','plans','elevations','sections','materials','visuals','metrics','conclusion')

def assess(policy,assets,slides):
    if policy is None:return None
    required={'schema_version','revision','d5_role','final_render_source','required_floors'}
    if not isinstance(policy,dict) or set(policy)!=required or policy.get('schema_version')!=SCHEMA:raise ValueError('Use the complete archjia-scheme-policy/1 contract')
    revision=render.text(policy.get('revision'),'scheme revision',80)
    if policy.get('d5_role')!='live-preview-only' or policy.get('final_render_source')!='ai-image':raise ValueError('Scheme final renders must use AI images; D5 is live-preview-only')
    floors=policy['required_floors']
    if not isinstance(floors,list) or not 1<=len(floors)<=200 or len(set(floors))!=len(floors):raise ValueError('List the required unique floor IDs')
    for f in floors:render.text(f,'floor ID',40)
    used={a for slide in slides for a in slide['assets']};shown={s.get('stage') for s in slides}
    blocks=['Missing report stage: '+s for s in STAGES if s not in shown]
    views=set();covered=set();renders=0;models=0;evidence_rows=[]
    for aid,asset in assets.items():
        if aid not in used:continue
        kind=asset['kind'];ev=asset.get('evidence')
        if kind not in ('site','cad-plan','cad-elevation','cad-section','model','render'):continue
        if not isinstance(ev,dict) or ev.get('revision')!=revision:
            blocks.append(aid+': missing same-revision evidence');continue
        try:
            if kind=='render':
                if set(ev)!={'method','revision','review'} or ev['method']!='ai-image':raise ValueError('Final render must have reviewed AI image evidence; no D5/viewport substitute')
                result=render.validate_review(ev['review'],asset['absolute_path'],revision)
                renders+=1;evidence_rows.append({'id':aid,'kind':kind,'evidence':ev,'review':result})
            elif kind=='model':
                if set(ev)!={'method','revision','source'} or ev['method']!='native-model-capture':raise ValueError('Model view needs its native model source')
                render.check_ref(ev['source']);models+=1;evidence_rows.append({'id':aid,'kind':kind,'evidence':ev})
            else:
                if set(ev)!={'method','revision','source','drawing_view','floor_ids'} or ev['method']!='cad-export':raise ValueError('Use a CAD-derived drawing and native source reference')
                source=render.check_ref(ev['source'])
                if source.suffix.lower() not in ('.dwg','.dxf','.pdf'):raise ValueError('CAD evidence source must be DWG/DXF or its exported PDF')
                expected={'site':'site-plan','cad-plan':'plan','cad-elevation':'elevation','cad-section':'section'}[kind]
                if ev['drawing_view']!=expected:raise ValueError('CAD drawing view does not match its presentation role')
                ids=ev['floor_ids']
                if not isinstance(ids,list) or any(not isinstance(v,str) or v not in floors for v in ids) or len(ids)!=len(set(ids)):raise ValueError('Drawing floor IDs differ from the requested program')
                if expected=='plan' and not ids:raise ValueError('Identify which required floors the plan actually shows')
                views.add(expected)
                if expected=='plan':covered.update(ids)
                evidence_rows.append({'id':aid,'kind':kind,'evidence':ev})
        except (ValueError,KeyError,OSError,TypeError) as error:blocks.append(aid+': '+str(error))
    blocks+=['Missing CAD view: '+v for v in ('site-plan','plan','elevation','section') if v not in views]
    blocks+=['Missing floor plan: '+f for f in floors if f not in covered]
    if not models:blocks.append('Missing native model view')
    if not renders:blocks.append('Missing reviewed AI presentation image')
    return {'ok':not blocks,'state':'SCHEME_EVIDENCE_READY' if not blocks else 'MISSING_SCHEME_EVIDENCE',
            'revision':revision,'d5_role':'live-preview-only','final_render_source':'ai-image','blocks':blocks,
            'covered_floors':sorted(covered),'approved_ai_images':renders,'evidence':evidence_rows,
            'evidence_scope':'Hash-bound declared drawing lineage and explicit visual review, not authenticated CAD export or engineering certification.'}

def template_spec():
    """Unfilled final-scheme template deliberately blocks until real assets arrive."""
    def drawing(aid,kind,view,floors):
        return {'id':aid,'path':'assets/'+aid+'.png','kind':kind,'caption':{'site':'总平面','cad-plan':'各层平面','cad-elevation':'立面','cad-section':'剖面'}[kind],
                'source':'待替换：本方案当前版本的CAD原生导出','view':view,'scale_note':'待核对；屏幕图片不按比例量测',
                'evidence':{'method':'cad-export','revision':'R01','source':{'path':'REPLACE_ABSOLUTE_DRAWING_PATH.dwg','sha256':'0'*64},'drawing_view':view,'floor_ids':floors}}
    assets=[drawing('site','site','site-plan',[]),drawing('plan','cad-plan','plan',['F01']),drawing('elevation','cad-elevation','elevation',[]),drawing('section','cad-section','section',[]),
            {'id':'model','path':'assets/model.png','kind':'model','caption':'原生模型与体量推演','source':'待替换：同版SU/Rhino模型视图','evidence':{'method':'native-model-capture','revision':'R01','source':{'path':'REPLACE_ABSOLUTE_MODEL_PATH.skp','sha256':'0'*64}}},
            {'id':'ai_render','path':'assets/ai-render.png','kind':'render','caption':'AI 建筑效果图','source':'待替换：ChatGPT图像工具或图像API生成，已与模型对照','evidence':{'method':'ai-image','revision':'R01','review':{'path':'REPLACE_ABSOLUTE_AI_REVIEW_PATH.json','sha256':'0'*64}}}]
    def slide(stage,title,body,asset=None):
        return {'layout':'hero' if asset else 'statement','stage':stage,'title':title,'assets':[asset] if asset else [],'body':[body],
                'notes':'说明本页的设计判断、图纸或模型依据，以及需要指示的位置。填写真实内容。未核实的面积、场地、规范或模拟结论保留待核实。'}
    slides=[slide('brief','建筑方案设计汇报','填写项目名称、任务、使用人群与关键设计目标。'),
            slide('site','场地与总平面','讲清道路、入口、建筑落位与景观组织。','site'),
            slide('concept','方案构思','说明核心建筑问题及概念如何回应约束。'),
            slide('massing','体量与空间推演','用同版模型对照设计条件，说明体量与空间关系如何确定。','model'),
            slide('plans','各层平面与使用方式','按任务更新 required_floors，逐层登记对应的 CAD 平面图和实际使用布局。','plan'),
            slide('plans','功能与交通组织','在平面上标出主要使用者从入口到目标空间的路径，说明功能分区与流线交汇处。'),
            slide('elevations','立面设计依据','选择一个实际立面，说明空间用途、环境条件与外部表达的关系。','elevation'),
            slide('sections','剖面与空间关系','使用真实剖切图讲解标高、层高、结构和上下联系。','section'),
            slide('materials','空间与材料策略','根据本项目实际选材说明使用位置、性能需求和空间体验，标出尚待确定的部分。'),
            slide('visuals','建筑效果图','最终交付使用与同版模型核对后的AI效果图，不使用D5演示截图。','ai_render'),
            slide('visuals','重点空间与细节','选择最能说明设计决策的场景与局部，逐图核对视角、模型版次和来源。'),
            {'layout':'metrics','stage':'metrics','title':'建筑指标与设计依据','assets':[],'table':[['指标','本方案数值','依据'],['建筑面积','待核实','CAD/原生模型统计'],['建筑层数/高度','待核实','平面、立面与剖面'],['图纸比例','待核实','实际纸张与标尺']],'notes':'填真实数值、单位和统计口径。目标面积与实际面积分别陈述。'},
            slide('conclusion','方案回应与后续完善','回扣任务与概念，列明仍需解决的建筑问题。')]
    return {'schema_version':'archjia-presentation/1','project':'待填写：建筑方案','author':'ArchJIA','audience':'建筑学生、建筑师与方案评审','duration_minutes':12,'language':'zh-CN','theme':'black-gold',
            'delivery_policy':{'schema_version':SCHEMA,'revision':'R01','d5_role':'live-preview-only','final_render_source':'ai-image','required_floors':['F01']},'assets':assets,'slides':slides}
