"""Single-attempt attachment to already running Adobe Windows applications.

COM is an independent native-app route, not a loopback archjia.bridge/1
handshake. A reviewed JSX is executable code; its hash is not a sandbox.
This version permits Adobe writes only from a portable project. Managed-slot
redirects are not silently accepted. The COM worker is freshly launched from
the selected root; it is not an old, resident 3D host plugin with cached tokens.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import uuid

APPLICATIONS = ('photoshop', 'illustrator', 'indesign')
ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = 'archjia.adobe-com/1'
MAX_SCRIPT = 1024 * 1024


def ordinary(path):
    path = Path(path).absolute()
    for part in (path, *path.parents):
        try:
            value = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(value.st_mode) or getattr(value, 'st_file_attributes', 0) & 0x400:
            raise ValueError('Use ordinary local paths, not linked files or folders')
    return path


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def save(path, data):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)


def timeout(value):
    if type(value) not in (int, float) or not 1 <= value <= 600:
        raise ValueError('Use a timeout from 1 to 600 seconds')
    return value


def maintenance_guard(root):
    """Preserve existing managed/relocation barriers without clearing any gate."""
    try:
        from core import managed_runtime, relocation
    except ImportError as error:
        raise ValueError('ADOBE_MAINTENANCE_HELPER_UNAVAILABLE: maintenance checks are required') from error
    try:
        info = managed_runtime.identity(root)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise ValueError('ADOBE_MAINTENANCE_STATE_INVALID: ' + str(error)) from error
    if info is not None:
        if not info.get('is_active'):
            raise ValueError('INACTIVE_MANAGED_SLOT: use the active project controller')
        raise ValueError('ADOBE_MANAGED_NOT_SUPPORTED: this Adobe bridge version supports portable projects only')
    root = ordinary(root)
    gates = [root/'state/native/relocation-recovery.json', root/'state/native/relocation-gate.json']
    present = [p for p in gates if relocation.present(p)]
    if not present:
        return
    if len(present) != 1:
        raise ValueError('ADOBE_RELOCATION_BLOCKED: concurrent migration recovery markers require review')
    # Check both markers. A valid selected recovery file must not hide a second
    # stale, pending or malformed gate. Real proof validation remains in the
    # established relocation helper below; self-declared "verified" is not enough.
    for path in present:
        try:
            value = json.loads(ordinary(path).read_text(encoding='utf-8-sig'))
            if (not isinstance(value, dict) or value.get('schema_version') != relocation.SCHEMA
                    or relocation.key(value.get('root', '')) != relocation.key(root)
                    or not isinstance(value.get('hosts'), dict)
                    or set(value['hosts']) != set(relocation.HOSTS)):
                raise ValueError('Invalid migration marker identity')
            if 'recovery_required' in value and type(value['recovery_required']) is not bool:
                raise ValueError('Invalid migration recovery state')
            if value.get('recovery_required') is True:
                raise ValueError('Recovery is still required')
            if any(not isinstance(row, dict) or row.get('state') != 'verified' for row in value['hosts'].values()):
                raise ValueError('Migration has pending or invalid host states')
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise ValueError('ADOBE_RELOCATION_BLOCKED: ' + str(error)) from error
    for host in relocation.HOSTS:
        state = relocation.status(root, host)
        if state.get('required') is not False or state.get('state') != 'verified':
            raise ValueError('ADOBE_RELOCATION_BLOCKED: ' + host + ' ' + str(state.get('state')))


class AdobeBridge:
    def __init__(self, root=ROOT, runner=None):
        self.root = ordinary(root)
        self.runner = runner or subprocess.run

    def _call(self, application, action, arguments=None, timeout_seconds=45):
        if application not in APPLICATIONS:
            raise ValueError('Choose photoshop, illustrator or indesign')
        timeout_seconds = timeout(timeout_seconds)
        if action not in ('status', 'read_document', 'run_script'):
            raise ValueError('Unknown Adobe bridge action')
        if action == 'run_script':
            maintenance_guard(self.root)
        folder = ordinary(self.root / 'jobs/adobe' / uuid.uuid4().hex)
        folder.mkdir(parents=True, exist_ok=False)
        worker = ordinary(self.root / 'bridges/adobe/worker.ps1')
        if not worker.is_file():
            raise ValueError('The owned Adobe COM worker is missing')
        args = dict(arguments or {})
        script_data = args.pop('_script_data', None)
        if script_data is not None:
            copy = folder / 'reviewed.jsx'
            with copy.open('xb') as stream:
                stream.write(script_data)
            args['script_path'] = str(copy)
        request = {'protocol': PROTOCOL, 'application': application, 'action': action,
                   'arguments': args, 'job_path': str(folder)}
        save(folder / 'request.json', request)
        command = [str(Path(os.environ.get('SystemRoot', 'C:/Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'),
                   '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                   '-File', str(worker), '-RequestPath', str(folder / 'request.json')]
        try:
            if action == 'run_script':
                maintenance_guard(self.root)
            process = self.runner(command, capture_output=True, timeout=timeout_seconds,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            raw = process.stdout
            if isinstance(raw, bytes):
                raw = raw.decode('utf-8-sig')
            if len(raw) > 16 * 1024 * 1024:
                raise ValueError('Adobe reply exceeds 16 MiB')
            result = json.loads(raw)
            if not isinstance(result, dict) or type(result.get('ok')) is not bool:
                raise ValueError('Adobe worker returned no structured result')
            if process.returncode and result['ok']:
                raise ValueError('Worker exit code contradicts its result')
            script_result = result.get('script_result')
            if isinstance(script_result, dict) and script_result.get('ok') is False:
                result.update(ok=False, code='SCRIPT_REPORTED_FAILURE',
                              error=str(script_result.get('error', 'The JSX reported an unsuccessful operation')),
                              outcome_requires_review=result.get('script_started') is True)
        except subprocess.TimeoutExpired:
            submitted = (folder / 'submission.json').is_file()
            result = {'ok': False, 'code': 'ADOBE_TIMEOUT', 'connected': False,
                      'error': 'The COM call timed out. Inspect the job and application before any manual recovery.',
                      'submitted': submitted, 'outcome_requires_review': submitted}
        except (OSError, UnicodeError, ValueError, TypeError) as error:
            submitted = (folder / 'submission.json').is_file()
            result = {'ok': False, 'code': 'ADOBE_WORKER_FAILED', 'error': str(error),
                      'connected': False, 'submitted': submitted, 'outcome_requires_review': submitted}
        result.update(application=application, transport=PROTOCOL, job_path=str(folder),
                      receipt_path=str(folder / 'report.json'),
                      executed=(True if result.get('script_started') is True else
                                None if result.get('submitted') and 'script_started' not in result else False),
                      automatic_replay=False, application_started=False,
                      scope='Actual existing-application COM route. Readback and file output verification remain separate.')
        if action == 'run_script':
            result['script_sha256'] = args['script_sha256']
        save(folder / 'report.json', result)
        return result

    def status(self, application, timeout_seconds=30):
        return self._call(application, 'status', timeout_seconds=timeout_seconds)

    def read_document(self, application, timeout_seconds=45):
        return self._call(application, 'read_document', timeout_seconds=timeout_seconds)

    def run_script(self, application, script_path, script_sha256, expected_process_id,
                   expected_document_key, confirmed=False, timeout_seconds=120):
        if confirmed is not True:
            raise ValueError('Confirm the reviewed native document operation')
        if type(expected_process_id) is not int or expected_process_id <= 0:
            raise ValueError('Bind an actual positive process ID')
        if not isinstance(expected_document_key, str) or not re.fullmatch(r'[0-9a-f]{64}', expected_document_key):
            raise ValueError('Read the current native document key before writing')
        path = ordinary(script_path)
        if not Path(script_path).is_absolute() or path.suffix.lower() != '.jsx' or not path.is_file():
            raise ValueError('Select an existing absolute reviewed JSX file')
        if not 0 < path.stat().st_size <= MAX_SCRIPT:
            raise ValueError('Reviewed JSX must be at most 1 MiB')
        raw = path.read_bytes()
        if not 0 < len(raw) <= MAX_SCRIPT:
            raise ValueError('Reviewed JSX must be at most 1 MiB')
        if not isinstance(script_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', script_sha256):
            raise ValueError('Provide the full reviewed SHA-256')
        if hashlib.sha256(raw).hexdigest() != script_sha256:
            raise ValueError('Reviewed script bytes changed')
        code = raw.decode('utf-8-sig')
        if code.splitlines()[0] != '// Generated by ArchJIA' or '\x00' in code:
            raise ValueError('Reviewed JSX needs the // Generated by ArchJIA first line')
        return self._call(application, 'run_script', {
            '_script_data': raw, 'script_sha256': script_sha256,
            'reviewed_source_path': str(path), 'expected_process_id': expected_process_id,
            'expected_document_key': expected_document_key, 'confirmed': True,
        }, timeout_seconds)


def status(application, root=ROOT, timeout_seconds=30):
    return AdobeBridge(root).status(application, timeout_seconds)


def read_document(application, root=ROOT, timeout_seconds=45):
    return AdobeBridge(root).read_document(application, timeout_seconds)


def run_script(application, script_path, script_sha256, expected_process_id,
               expected_document_key, confirmed=False, root=ROOT, timeout_seconds=120):
    return AdobeBridge(root).run_script(application, script_path, script_sha256,
                                       expected_process_id, expected_document_key, confirmed, timeout_seconds)
