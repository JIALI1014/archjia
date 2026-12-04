"""macOS source route: project-local MCP, owned SketchUp loader and file DXF."""
import argparse,importlib.util,json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))

def plan(root=ROOT,home=None,applications=None):
    home=Path(home or Path.home());applications=Path(applications or '/Applications')
    profiles=home/'Library/Application Support';versions=sorted({p.name[-4:] for p in profiles.glob('SketchUp 20??') if (p/'SketchUp/Plugins').is_dir()})
    return {'ok':True,'platform':'macOS','source_route':True,'native_host_verified':False,'python_required':'Native macOS Python 3.11+ with project dependencies; Windows embedded Python is not portable',
       'installed_sketchup_apps':[str(p) for p in applications.glob('SketchUp 20??/SketchUp.app')],
       'profile_versions':versions,'project_mcp':str(Path(root)/'.mcp.json'),'file_cad_route':'archjia-plan preview/export DXF; Windows COM and Core Console are unavailable on macOS',
       'ezdxf_available_in_current_interpreter':importlib.util.find_spec('ezdxf') is not None,'global_config_changed':False}

def apply(confirmed=False):
    if confirmed is not True or sys.platform!='darwin' or sys.version_info<(3,11):raise ValueError('Apply requires explicit intent on actual macOS with native Python 3.11+')
    review=plan();subprocess.run([sys.executable,'-B',str(ROOT/'scripts/setup.py'),'--skills'],check=True)
    import install_bridge
    loaders=[install_bridge.install_sketchup(version) for version in review['profile_versions']]
    return {**review,'deployed':loaders,'configured':True,'host_documents_changed':False,'live_connection_verified':False}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--apply',action='store_true');p.add_argument('--confirmed',action='store_true');args=p.parse_args()
    try:r=apply(args.confirmed) if args.apply else plan()
    except Exception as e:r={'ok':False,'error':str(e)}
    print(json.dumps(r,ensure_ascii=False,indent=2));raise SystemExit(int(not r['ok']))
