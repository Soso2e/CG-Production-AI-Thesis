"""Optional Core v1 mapping; no Core or MayaAgent imports."""
DRAFT='https://json-schema.org/draft/2020-12/schema'
def definitions():
    targets={'type':'array','items':{'type':'string','minLength':1},'minItems':1,'maxItems':64}
    text={'type':'string','minLength':1,'maxLength':1024}
    settings={'type':'object','additionalProperties':False,'properties':{
        'reducer_mode':{'enum':['maya_poly_reduce','standard_qem','semantic_qem','compare_all']},
        'candidate_spread':{'type':'number','minimum':0,'maximum':0.3},
        'remaining_ratios':{'type':'object','additionalProperties':False,'required':['1','2','3'],
            'properties':{str(i):{'type':'number','minimum':0.01,'maximum':0.99} for i in (1,2,3)}}}}
    inputs={'lod.analyze':({'targets':targets},['targets']),
        'lod.create_plan':({'targets':targets,'settings':settings},['targets']),
        'lod.generate':({'approved_plan':{'type':'object','required':['plan_id','source','source_stamp','settings','plan','reducer_mode']}},['approved_plan']),
        'lod.evaluate':({'source':text,'candidate':text},['source','candidate'])}
    output={'$schema':DRAFT,'type':'object','required':['findings','unchecked','request_id'],
        'properties':{'findings':{'type':'array','items':{'type':'object','required':['target','source','metric','value','unit','status','conditions','request_id']}},
            'unchecked':{'type':'array','items':{'type':'string'}},'request_id':{'type':'string'},
            'meshes':{'type':'array'},'plans':{'type':'array'},'report':{'type':['object','null']}},'additionalProperties':False}
    result=[]
    for name,(properties,required) in inputs.items():
        risk='read_only' if name in ('lod.analyze','lod.create_plan') else 'safe_write'
        result.append({'name':name,'version':'1.0.0','description':name+' existing engine; unmeasured metrics skipped',
            'input_schema':{'$schema':DRAFT,'type':'object','properties':properties,'required':required,'additionalProperties':False},
            'output_schema':output,'risks':[risk],'confirmation_mode':'never' if risk=='read_only' else 'always',
            'metadata':{'capability':{'contract_version':1,'selection':'explicit_targets',
                'preconditions':['Maya main thread; explicit source exists']+(['Phase 6 Host approval and independent verification required'] if risk!='read_only' else []),
                'verify':False,'supports_undo':False,'execution':'sync'}}})
    return result

def initialize():
    import maya.cmds
    from . import facade
    return {name:(lambda arguments,request_id,method=method:method(**arguments,request_id=request_id))
            for name,method in [('lod.analyze',facade.analyze),('lod.create_plan',facade.create_plan),
                                ('lod.generate',facade.generate),('lod.evaluate',facade.evaluate)]}
