"""Strict output roots for new architecture task routes only.

Portable jobs have no redirects. Managed output is mapped to stable data only
after validating the complete installation/active-slot identity. This is not a
global junction exemption, a sandbox, or native document readiness clearance.
Legacy output routes retain their existing contracts.
"""
from __future__ import annotations
import os,re,stat,uuid
from pathlib import Path
from core import managed_runtime

BUCKET=re.compile(r'^[a-z][a-z0-9-]{0,47}$')

def absolute(value):
 path=Path(value)
 if not path.is_absolute() or '..' in path.parts:raise ValueError('Task paths must be absolute without parent traversal')
 return path.absolute()

def ordinary(value):
 """Check unresolved components, including broken/unknown Windows reparse types."""
 path=absolute(value)
 for item in (*reversed(path.parents),path):
  try:info=item.lstat()
  except FileNotFoundError:continue
  if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400:raise ValueError('Unexpected task path redirect: '+str(item))
 return path

def project_info(root):
 root=ordinary(root)
 if root==Path(root.anchor) or not root.is_dir():raise ValueError('Select an existing project root, not a drive root')
 for name in ('managed-slot.json','managed-data.json','managed.json'):ordinary(root/name)
 # Neither the controller base nor stable data (including its descendants) is
 # an executable project; losing a data marker must not downgrade it to portable.
 if (root/'managed.json').exists():raise ValueError('Use the active managed version slot, not the installation base')
 for candidate in (root,*root.parents):
  if (candidate/'managed-data.json').exists() or candidate.name=='data' and (candidate.parent/'managed.json').exists():raise ValueError('Stable managed data is not an executable task project')
 location=managed_runtime.location(root)
 if location is not None:
  ordinary(location/'managed.json');ordinary(location/'active.json')
 info=managed_runtime.identity(root)
 if info is not None:
  if not info['is_active']:raise ValueError('Inactive managed slot cannot create or inspect task jobs')
  # identity checks the three leaf redirects. Also check native's ordinary
  # parent so an external state container cannot hide under that leaf.
  ordinary(root/'state')
  jobs=ordinary(info['data']/'jobs')
  if not jobs.is_dir():raise ValueError('Managed stable jobs directory is missing')
  return {'root':root,'jobs':jobs,'managed':True,'data':info['data'],'generation':info['active']['generation'],'slot':info['slot']}
 jobs=ordinary(root/'jobs')
 if jobs.exists() and not jobs.is_dir():raise ValueError('Portable jobs path must be an ordinary directory')
 return {'root':root,'jobs':jobs,'managed':False,'data':None,'generation':None,'slot':None}

def jobs_root(root):return project_info(root)['jobs']

def job_path(root,path=None):
 """Map only the exact verified slot/jobs alias, otherwise require physical jobs."""
 info=project_info(root);jobs=info['jobs']
 if path is None:return jobs
 supplied=absolute(path)
 if supplied.is_relative_to(jobs):target=supplied
 elif info['managed'] and supplied.is_relative_to(info['root']/'jobs'):
  target=jobs/supplied.relative_to(info['root']/'jobs')
 else:raise ValueError('Task path is outside this project jobs directory')
 return ordinary(target)

def new_job(root,category):
 if not isinstance(category,str) or not BUCKET.fullmatch(category):raise ValueError('Use a single safe task job category')
 info=project_info(root);folder=ordinary(info['jobs']/category/uuid.uuid4().hex)
 # Recheck the active generation immediately before and after directory creation.
 again=project_info(root)
 if any(info[key]!=again[key] for key in ('root','jobs','managed','generation','slot')):raise ValueError('Managed activation changed before task creation')
 folder.parent.mkdir(parents=True,exist_ok=True);ordinary(folder.parent)
 folder.mkdir(exist_ok=False);ordinary(folder)
 after=project_info(root)
 if any(info[key]!=after[key] for key in ('root','jobs','managed','generation','slot')):raise ValueError('Managed activation changed during task creation; inspect the new empty job')
 return folder
