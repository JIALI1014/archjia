"""Isolated, bounded CPU ComfyUI engine lifecycle for ArchJIA."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib, http.client, json, os, re, shutil, socket, subprocess, time, urllib.request, uuid
from pathlib import Path, PurePosixPath
from urllib.parse import quote
import threading
ROOT = Path(__file__).resolve().parents[1]
SHA = 'e9afbccc2669677076feb08e52658f129cd8c12b'
REPOSITORY = 'Comfy-Org/ComfyUI'
BASE_URL = 'http://127.0.0.1:8188'
SKIP_ROOTS = {'.ci', '.github', 'tests', 'tests-unit', 'script_examples', 'blueprints'}
MAX_SOURCE_FILE = 4 * 1024 * 1024
HEX40 = re.compile(r'^[0-9a-f]{40}$')

def _root(root): return Path(ROOT if root is None else root).resolve()
def _json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(temporary, path)
def _blob(data): return hashlib.sha1(b'blob ' + str(len(data)).encode('ascii') + b'\0' + data).hexdigest()
def _source_path(destination, value):
    relative = PurePosixPath(value)
    if not value or relative.is_absolute() or relative.as_posix() != value or '\\' in value or any(p in ('.', '..') or ':' in p for p in relative.parts):
        raise RuntimeError('Unsafe source path')
    target = destination.joinpath(*relative.parts)
    current = destination
    for part in relative.parts:
        current = current / part
        if current.is_symlink() or (hasattr(current, 'is_junction') and current.is_junction()):
            raise RuntimeError('Linked source paths are refused')
    if not target.resolve().is_relative_to(destination.resolve()): raise RuntimeError('Source path escapes provider directory')
    return target

def _read_url(url, timeout=20, limit=8*1024*1024):
    request = urllib.request.Request(url, headers={'User-Agent': 'ArchJIA-ComfyUI-runtime'})
    with urllib.request.urlopen(request, timeout=timeout) as response: data = response.read(limit+1)
    if len(data) > limit: raise RuntimeError('Download exceeds response size limit')
    return data

def _select(tree):
    selected, excluded = [], []
    if tree.get('truncated') is not False or not isinstance(tree.get('tree'), list): raise RuntimeError('Incomplete GitHub source tree')
    for entry in tree['tree']:
        if entry.get('type') != 'blob': continue
        path = entry.get('path', '')
        if path.split('/', 1)[0] in SKIP_ROOTS or entry.get('size', 0) > MAX_SOURCE_FILE:
            excluded.append({'path': path, 'bytes': entry.get('size'), 'reason': 'optional_data_or_tests'})
            continue
        if entry.get('mode') not in ('100644', '100755') or not HEX40.fullmatch(entry.get('sha', '')): raise RuntimeError('Unexpected source mode/hash')
        selected.append(entry)
    if not {'main.py', 'requirements.txt', 'LICENSE', 'nodes.py', 'folder_paths.py'} <= {x['path'] for x in selected}: raise RuntimeError('Missing engine/license source files')
    return selected, excluded

def download_source(root=None, *, reader=_read_url, workers=16, budget=300):
    root = _root(root); destination = root/'providers/comfyui'; destination.mkdir(parents=True, exist_ok=True)
    metadata = destination/'.archjia'; metadata.mkdir(exist_ok=True)
    tree_path = metadata/'source-tree.json'
    if tree_path.is_file(): tree = json.loads(tree_path.read_text(encoding='utf-8'))
    else:
        tree = json.loads(reader(f'https://api.github.com/repos/{REPOSITORY}/git/trees/{SHA}?recursive=1', timeout=20))
        _json(tree_path, tree)
    selected, excluded = _select(tree); deadline = time.monotonic() + budget
    def fetch(entry):
        target = _source_path(destination, entry['path'])
        if target.is_file():
            data = target.read_bytes()
            if len(data) == entry['size'] and _blob(data) == entry['sha']: return 'cached', entry
            raise RuntimeError('Existing source differs from pin; preserved: '+entry['path'])
        error = None
        for attempt in range(2):
            if time.monotonic() >= deadline: raise RuntimeError('Source time budget reached; verified files retained for resume')
            try:
                data = reader(f'https://raw.githubusercontent.com/{REPOSITORY}/{SHA}/'+quote(entry['path'], safe='/'), timeout=min(20, max(1, deadline-time.monotonic())))
                if len(data) != entry['size'] or _blob(data) != entry['sha']: raise RuntimeError('Git blob SHA1/size mismatch: '+entry['path'])
                target.parent.mkdir(parents=True, exist_ok=True)
                temporary = target.with_name(target.name+'.'+uuid.uuid4().hex+'.part')
                try:
                    temporary.write_bytes(data)
                    if target.exists(): raise RuntimeError('Source destination appeared during download')
                    os.replace(temporary, target)
                finally:
                    if temporary.exists(): temporary.unlink()
                return 'downloaded', entry
            except (OSError, http.client.HTTPException, RuntimeError) as caught: error = caught
        raise RuntimeError('Source fetch failed: '+entry['path']+': '+str(error))
    count, cached = 0, 0
    with ThreadPoolExecutor(max_workers=workers) as executor:
        pending = [executor.submit(fetch, entry) for entry in selected]
        try:
            for future in as_completed(pending):
                kind, entry = future.result(); count += 1; cached += kind == 'cached'
                if count % 50 == 0 or count == len(selected): print(json.dumps({'source_verified': count, 'total': len(selected), 'cached': cached}), flush=True)
        except Exception:
            for future in pending: future.cancel()
            raise
    manifest = {'repository': REPOSITORY, 'commit': SHA, 'mode': 'selective-pinned-runtime-source', 'verification': 'Git blob SHA1 and byte size for every included file',
                'files': [{'path': x['path'], 'git_blob_sha1': x['sha'], 'bytes': x['size']} for x in selected], 'excluded': excluded, 'complete_repository': False,
                'note': 'Tests, bundled blueprints and optional >4MiB tokenizer data excluded. Additional models may require matching tokenizer files.'}
    _json(destination/'archjia-source.json', manifest)
    return {'ok': True, 'commit': SHA, 'verified_files': count, 'cached': cached, 'excluded_files': len(excluded), 'complete_repository': False}

def runtime(root=None):
    root = _root(root); home = root/'runtime/comfy-python'
    if not home.exists(): shutil.copytree(root/'runtime/python', home)
    content = 'python313.zip\n.\n../comfy-site\n../../providers/comfyui\nimport site\n'
    path = home/'python313._pth'
    if not path.is_file() or path.read_text(encoding='ascii') != content: path.write_text(content, encoding='ascii')
    return home/'python.exe'

def install(root=None):
    root = _root(root); source = root/'providers/comfyui'; download_source(root); python = runtime(root)
    wheel = root/'tools/wheels/torch-2.15.0-cp313-cp313-win_amd64.whl'
    with urllib.request.urlopen('https://pypi.org/pypi/torch/2.15.0/json', timeout=20) as response: metadata = json.load(response)
    item = next(x for x in metadata['urls'] if x['filename'] == wheel.name)
    if not wheel.is_file():
        download_wheels([{'filename':wheel.name,'url':item['url'],'sha256':item['digests']['sha256'],'size':item['size']}],wheel.parent,max_wheel_bytes=512*1024*1024,budget=600)
    if hashlib.sha256(wheel.read_bytes()).hexdigest() != item['digests']['sha256']: raise RuntimeError('Torch differs from official PyPI SHA256')
    requirements = engine_requirements(source)
    resolution = source/'.archjia/resolved-wheels.json'
    base = [str(python), '-B', str(root/'tools/pip.pyz'), 'install', '--target', str(root/'runtime/comfy-site'), '--only-binary=:all:', '--disable-pip-version-check']
    if not resolution.is_file():
        report = source/'.archjia/pip-resolution.json'
        subprocess.run(base + ['--dry-run', '--ignore-installed', '--timeout', '20', '--retries', '1', '--report', str(report), str(wheel), '-r', str(requirements)], check=True, timeout=600)
        data = json.loads(report.read_text(encoding='utf-8'))
        specs = []
        for item in data['install']:
            info = item['download_info']; url = info['url']
            if url.startswith('file:'): continue
            specs.append({'filename': url.rsplit('/',1)[-1], 'url': url, 'sha256': info['archive_info']['hashes']['sha256']})
        _json(resolution, {'source_commit': SHA, 'files': specs})
    resolved = json.loads(resolution.read_text(encoding='utf-8'))
    if resolved.get('source_commit') != SHA: raise RuntimeError('Dependency resolution belongs to another source commit')
    download_wheels(resolved['files'], root/'tools/wheels')
    command = base + ['--no-index', '--find-links', str(root/'tools/wheels'), '--report', str(source/'.archjia/pip-install-report.json'), str(wheel), '-r', str(requirements)]
    subprocess.run(command, check=True, timeout=600)
    return {'ok': True, 'site': str(root/'runtime/comfy-site'), 'mode': 'cpu'}

def download_wheels(specs, directory, *, reader=None, workers=8, budget=300, max_wheel_bytes=200*1024*1024):
    """Bounded official PyPI ranges; publish only SHA256-verified complete wheels."""
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic()+budget; jobs = []; state = []; remaining = {}
    def request(url, start, end):
        req = urllib.request.Request(url, headers={'Range': f'bytes={start}-{end}'})
        with urllib.request.urlopen(req, timeout=min(20,max(1,deadline-time.monotonic()))) as response:
            if response.status != 206 or response.headers.get('Content-Range','').split('/')[0] != f'bytes {start}-{end}': raise RuntimeError('Official wheel server did not honor exact range')
            return response.read(end-start+2)
    read = request if reader is None else reader
    for spec in specs:
        name = spec['filename']; url = spec['url']; digest = spec['sha256']
        if Path(name).name != name or not name.endswith('.whl') or not re.fullmatch(r'[0-9a-f]{64}',digest) or not url.startswith('https://files.pythonhosted.org/'): raise RuntimeError('Invalid official PyPI wheel specification')
        target = directory/name
        if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == digest: continue
        size = spec.get('size')
        if size is None:
            with urllib.request.urlopen(urllib.request.Request(url,method='HEAD'), timeout=20) as response: size = int(response.headers['Content-Length'])
        if not isinstance(size,int) or not 0 < size <= max_wheel_bytes: raise RuntimeError('Unexpected wheel size')
        part = target.with_name(target.name+'.'+uuid.uuid4().hex+'.part')
        with part.open('wb') as handle: handle.truncate(size)
        lock = threading.Lock(); state.append((target,part,digest))
        remaining[part] = (size+1024*1024-1)//(1024*1024)
        for start in range(0,size,1024*1024): jobs.append((url,start,min(start+1024*1024,size)-1,part,lock))
    def fetch(job):
        url,start,end,part,lock = job
        for attempt in range(2):
            if time.monotonic() >= deadline: raise RuntimeError('Wheel download time budget reached')
            try:
                data = read(url,start,end)
                if len(data) != end-start+1: raise RuntimeError('Incomplete wheel range')
                with lock, part.open('r+b') as handle: handle.seek(start); handle.write(data)
                return part
            except (OSError,http.client.HTTPException,RuntimeError):
                if attempt: raise
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            pending = [pool.submit(fetch,job) for job in jobs]
            try:
                for i,future in enumerate(as_completed(pending),1):
                    part = future.result(); remaining[part] -= 1
                    if remaining[part] == 0:
                        target,_,digest = next(x for x in state if x[1] == part)
                        if hashlib.sha256(part.read_bytes()).hexdigest() != digest: raise RuntimeError('Official wheel SHA256 mismatch: '+target.name)
                        os.replace(part,target)
                    if i%25==0 or i==len(jobs): print(json.dumps({'wheel_ranges':i,'total':len(jobs)}),flush=True)
            except Exception:
                for future in pending: future.cancel()
                raise
    finally:
        for target,part,digest in state:
            if part.exists():
                # Preserve a wheel which completed while another future failed.
                if hashlib.sha256(part.read_bytes()).hexdigest() == digest: os.replace(part,target)
                else: part.unlink()
    return {'ok':True,'verified_wheels':len(specs)}

def engine_requirements(source):
    """Skip optional sample-media bundles/docs; retain the actual UI and engine deps."""
    lines = (source/'requirements.txt').read_text(encoding='utf-8-sig').splitlines()
    lines = [line for line in lines if not line.startswith(('comfyui-workflow-templates', 'comfyui-embedded-docs'))]
    path = source/'.archjia/requirements-engine.txt'; path.parent.mkdir(exist_ok=True)
    path.write_text('\n'.join(lines)+'\n', encoding='utf-8')
    return path

def health(*, timeout=2):
    connection = http.client.HTTPConnection('127.0.0.1', 8188, timeout=timeout)
    try:
        connection.request('GET', '/system_stats'); response = connection.getresponse(); data = response.read(2*1024*1024+1)
        if response.status != 200 or len(data) > 2*1024*1024: raise RuntimeError('Unexpected health response')
        stats = json.loads(data)
        if not isinstance(stats, dict) or not isinstance(stats.get('system'), dict) or not isinstance(stats.get('devices'), list): raise RuntimeError('Not a ComfyUI system_stats service')
        return {'ok': True, 'status': 'CONNECTED', 'url': BASE_URL, 'system_stats': stats}
    except (OSError, ValueError, RuntimeError, http.client.HTTPException) as error:
        return {'ok': False, 'status': 'UNAVAILABLE', 'url': BASE_URL, 'error': str(error)}
    finally: connection.close()

def status(root=None):
    root = _root(root); result = health(); source = root/'providers/comfyui'
    models = [str(p.relative_to(source)) for p in (source/'models/checkpoints').glob('*') if p.is_file() and p.suffix.lower() in ('.safetensors', '.ckpt')]
    report = source/'.archjia/pip-install-report.json'; site_present = (root/'runtime/comfy-site').is_dir()
    result.update(model_status='CHECKPOINT_PRESENT_UNVERIFIED' if models else 'MODEL_REQUIRED', checkpoints=models, own_source_present=(source/'main.py').is_file(), gpu_driver_modified=False,
                  dependency_status='INSTALL_REPORT_PRESENT_UNVERIFIED' if report.is_file() and site_present else 'DEPENDENCIES_INCOMPLETE', runtime_site_present=site_present)
    resolution = source/'.archjia/resolved-wheels.json'
    if resolution.is_file():
        specs = json.loads(resolution.read_text(encoding='utf-8'))['files']; verified = 0
        for spec in specs:
            if Path(spec['filename']).name != spec['filename']: raise RuntimeError('Unsafe cached wheel filename')
            path = root/'tools/wheels'/spec['filename']
            if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == spec['sha256']: verified += 1
        result['dependency_wheel_cache'] = {'verified': verified, 'required_by_resolution': len(specs), 'torch_separate_local_wheel': (root/'tools/wheels/torch-2.15.0-cp313-cp313-win_amd64.whl').is_file()}
    return result

def start(root=None, *, wait_seconds=60):
    root = _root(root); existing = health()
    if existing['ok']: return {**status(root), 'started_new_process': False, 'ownership': 'existing-service-not-replaced'}
    probe = socket.socket()
    try:
        probe.settimeout(1)
        if probe.connect_ex(('127.0.0.1', 8188)) == 0: raise RuntimeError('Port8188 is occupied by an unhealthy/unknown service; not replaced')
    finally: probe.close()
    source = root/'providers/comfyui'
    if not (source/'main.py').is_file(): raise RuntimeError('ComfyUI source is not installed')
    python = runtime(root); logdir = source/'.archjia'; logdir.mkdir(exist_ok=True)
    command = [str(python), '-B', str(source/'main.py'), '--cpu', '--listen', '127.0.0.1', '--port', '8188', '--disable-auto-launch', '--disable-all-custom-nodes', '--offline']
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONUNBUFFERED='1', CUDA_VISIBLE_DEVICES='')
    with (logdir/'stdout.log').open('ab') as stdout, (logdir/'stderr.log').open('ab') as stderr:
        process = subprocess.Popen(command, cwd=source, stdout=stdout, stderr=stderr, env=environment, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    _json(logdir/'process.json', {'pid': process.pid, 'command': command, 'mode': 'cpu', 'checkpoint_bundled': False})
    deadline = time.monotonic()+wait_seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            error = (logdir/'stderr.log').read_text(encoding='utf-8', errors='replace')[-8000:]
            return {'ok': False, 'status': 'ENGINE_FAILED', 'pid': process.pid, 'exit_code': process.returncode, 'error': error}
        observed = health(timeout=1)
        if observed['ok']: return {**status(root), 'pid': process.pid, 'started_new_process': True, 'mode': 'cpu'}
        time.sleep(0.5)
    return {'ok': False, 'status': 'STARTING_OR_BLOCKED', 'pid': process.pid, 'logs': str(logdir), 'message': 'Bounded startup wait expired; inspect process/logs before another start.'}

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('download-source','install','start','status'): p.add_argument('--'+name,action='store_true')
    a = p.parse_args(argv)
    try:
        results = {}
        if a.download_source: results['source'] = download_source()
        if a.install: results['install'] = install()
        if a.start: results['engine'] = start()
        if a.status or not results: results['status'] = status()
        print(json.dumps(results,ensure_ascii=False,indent=2)); return int(any(x.get('ok') is False for x in results.values()))
    except Exception as error:
        print(json.dumps({'ok':False,'error':str(error)},ensure_ascii=False)); return 1
if __name__ == '__main__': raise SystemExit(main())
