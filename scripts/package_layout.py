"""One source of package boundaries; optional payload never replaces core code."""
from pathlib import PurePosixPath

GROUPS={
 'interop':{'prefixes':('runtime/site-packages/','runtime/interop-site/'),'files':('runtime/interop-lock.json','requirements.optional.lock.txt'),'requires':()},
 'engineering':{'prefixes':('runtime/backends-site/','runtime/backend-licenses/'),'files':('runtime/backends-lock.json','runtime/backends-requirements.lock.txt'),'requires':('interop',)},
 'scene':{'prefixes':('runtime/node/','runtime/pascal/','tools/npm/','providers/presentation/'),'files':(),'requires':()},
 'render':{'prefixes':('runtime/provider-artifacts/','providers/comfyui/'),'files':('tools/pip.pyz',),'requires':()},
}
FLAVORS=('full','core',*(f'optional-{name}' for name in GROUPS))
ABI='cp313-win_amd64'
def group_for(path):
 matches=[name for name,spec in GROUPS.items() if path in spec['files'] or path.startswith(spec['prefixes'])]
 if len(matches)>1:raise ValueError('Overlapping optional namespaces: '+path)
 return matches[0] if matches else None
def optional_metadata(group,version):
 spec=GROUPS[group]
 return {'schema_version':'archjia-optional-pack/1','id':group,'version':version,'python_abi':ABI,
  'requires_core_version':version,'requires_packs':list(spec['requires']),'payload_prefixes':list(spec['prefixes']),
  'exact_payload_paths':list(spec['files']),'global_environment_changed':False,'host_applications_included':False,
  'scope':'Isolated local dependencies/source only; external engines, accounts, licenses and model weights are separate.'}
def is_payload(group,path):return group_for(path)==group
def flavor_groups(flavor):
 if flavor=='full':return tuple(GROUPS)
 if flavor=='core':return ()
 if flavor.startswith('optional-') and flavor[9:] in GROUPS:return (flavor[9:],)
 raise ValueError('Unknown package flavor')
