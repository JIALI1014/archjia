"""Project-local Pascal MCP; local transport does not imply offline tools."""
from __future__ import annotations
from datetime import datetime, timezone
import atexit
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import threading
import time
import uuid

DEFAULT_TIMEOUT = 45
MAX_MESSAGE = 16 * 1024 * 1024
SAMPLING_TOOLS = frozenset(("photo_to_scene", "analyze_floorplan_image", "analyze_room_photo"))
NETWORK_TOOLS = SAMPLING_TOOLS | frozenset(("view_assets", "upload_project_file", "get_project_file"))
NODE_OVERRIDES = frozenset(("NODE_OPTIONS", "NODE_PATH", "NODE_EXTRA_CA_CERTS", "NODE_TLS_REJECT_UNAUTHORIZED", "NODE_USE_ENV_PROXY", "NODE_V8_COVERAGE", "NODE_REDIRECT_WARNINGS"))
_SESSION_CACHE = {}
_CACHE_LOCK = threading.RLock()

class PascalError(Exception):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code, self.details = code, details

def tools():
    empty = {"type": "object", "properties": {}, "additionalProperties": False}
    initialization = {"reset_active_scene": {"type": "boolean", "description": "True only after the user explicitly requested a new/reset private Pascal session and safeguarded unsaved Pascal work. Required only before the first connector; ordinary modeling/setup consent is insufficient."}, "confirmed": {"type": "boolean"}}
    return [
        {"name": "archjia_pascal_status", "description": "Inspect the installed project-local Pascal CLI/service health without opening the editor or calling a modeling tool.", "inputSchema": empty, "annotations": {"readOnlyHint": True, "openWorldHint": False}},
        {"name": "archjia_pascal_tools", "description": "Read the real Pascal catalog in a persistent broker session. First initialization resets the active in-memory scene and requires reset_active_scene=true plus confirmed=true, reflecting explicit user consent to a new/reset private session. CLI connections are refused.", "inputSchema": {"type": "object", "properties": initialization, "additionalProperties": False}, "annotations": {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False}},
        {"name": "archjia_pascal_call", "description": "Call one advertised Pascal tool once. First connector requires explicit reset_active_scene=true and confirmed=true; mutations require confirmed=true. Remote images/assets/uploads require separate allow_network=true user intent. Sampling is not implemented.", "inputSchema": {"type": "object", "properties": {"tool": {"type": "string", "minLength": 1}, "arguments": {"type": "object"}, **initialization, "allow_network": {"type": "boolean", "description": "True only when the user explicitly authorized remote image/asset access or upload; modeling/setup authorization alone is insufficient."}}, "required": ["tool", "arguments"], "additionalProperties": False}, "annotations": {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": True}},
    ]

def _under_root(root, path):
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise PascalError("ISOLATION_REQUIRED", "Pascal-owned paths must stay inside this ArchJIA project.")
    return resolved

def _config(root):
    root = Path(root).resolve()
    bundled_node = root / "runtime/node" / ("node.exe" if os.name == "nt" else "bin/node")
    node = str(_under_root(root, bundled_node)) if bundled_node.is_file() else shutil.which("node")
    cli = _under_root(root, root / "runtime/pascal/node_modules/@pascal-app/cli/dist/bin/pascal.js")
    service = _under_root(root, cli.parent.parent / "services/pascal-mcp.mjs")
    if not node or not cli.is_file() or not service.is_file():
        raise PascalError("PASCAL_NOT_INSTALLED", "Run scripts/install_local_providers.py --pascal first.")
    home = _under_root(root, root / "state/pascal")
    data = _under_root(root, home / "data")
    database = _under_root(root, data / "pascal.db")
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PASCAL_") and key.upper() not in NODE_OVERRIDES}
    env.update(PASCAL_HOME=str(home), PASCAL_DATA_DIR=str(data), PASCAL_DB_PATH=str(database), PASCAL_MCP_SERVICE_PATH=str(service), PASCAL_NODE_BINARY=str(Path(node).resolve()), PASCAL_SERVER_SCRIPT_COMPILE="0", NODE_ENV="production", NO_COLOR="1")
    # The CLI reuses healthy services. Do not reuse or stop a foreign script.
    state_path = home / "run/mcp.json"
    if state_path.is_file():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8-sig"))
            if state.get("servicePath") and Path(state["servicePath"]).resolve() != service:
                raise PascalError("SERVICE_IDENTITY_MISMATCH", "The recorded managed service uses another script. Inspect it before explicitly restarting; ArchJIA did not stop it.")
        except (ValueError, OSError):
            raise PascalError("SERVICE_STATE_INVALID", "The managed-service record is invalid and was preserved.")
    return [str(Path(node).resolve()), str(cli)], env

def _redact(value, root):
    secrets = [item for key, item in os.environ.items() if re.search(r"TOKEN|PASSWORD|SECRET|API_KEY", key, re.I) and len(item) >= 4]
    try:
        token = (root / "state/pascal/run/mcp-token").read_text(encoding="utf-8").strip()
        if len(token) >= 16:
            secrets.append(token)
    except OSError:
        pass
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, "[REDACTED]")
        return value
    if isinstance(value, dict):
        return {key: _redact(item, root) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item, root) for item in value]
    return value

class Lease:
    """OS-backed lifetime lease: another connector must not reset this scene."""
    def __init__(self, root):
        path = _under_root(root, root / "state/pascal/archjia-connector.lock")
        path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT, 0o600), "r+b")
        self.locked = False
        if self.handle.seek(0, 2) == 0:
            self.handle.write(b"0")
            self.handle.flush()
        self.handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.locked = True
        except OSError:
            self.handle.close()
            raise PascalError("SESSION_IN_USE", "Another ArchJIA Pascal connector owns this project. Use that persistent session instead of opening another connector.")
        self.handle.seek(1)
        self.handle.write(json.dumps({"pid": os.getpid(), "created_at": datetime.now(timezone.utc).isoformat()}).encode("utf-8"))
        self.handle.truncate()
        self.handle.flush()

    def close(self):
        if not self.locked:
            return
        try:
            self.handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
        finally:
            self.locked = False
            self.handle.close()

def close_sessions(root=None):
    """Close owned connector helpers, preserving the managed service and database."""
    with _CACHE_LOCK:
        wanted = None if root is None else os.path.normcase(str(Path(root).resolve()))
        for key in list(_SESSION_CACHE):
            if wanted is None or wanted == key:
                session = _SESSION_CACHE.pop(key)
                try:
                    session.close()
                finally:
                    session.lease.close()

atexit.register(close_sessions)

def _cached_session(root, command, env, params):
    key = os.path.normcase(str(root))
    session = _SESSION_CACHE.get(key)
    if session is not None:
        if getattr(session, "failed", None):
            raise PascalError("SESSION_UNCERTAIN", "The cached Pascal connection had a timeout or invalid/closed protocol. It will not be replayed or automatically replaced. Safeguard the scene through the editor, then deliberately restart the broker and explicitly authorize a new/reset session.", previous_error=session.failed)
        if session.proc.poll() is not None:
            raise PascalError("SESSION_LOST", "The persistent Pascal connector exited. Do not automatically reopen and reset the scene; inspect/safeguard the managed project's state first.")
        return session
    if params.get("reset_active_scene") is not True or params.get("confirmed") is not True:
        raise PascalError("SESSION_INITIALIZATION_REQUIRED", "The first Pascal connector resets its active in-memory scene. Obtain explicit user intent to create/reset this private Pascal session, safeguard existing unsaved work, then pass reset_active_scene=true and confirmed=true. Installation or general modeling consent is insufficient.")
    lease = Lease(root)
    try:
        session = Session(command, env, root)
        session.lease = lease
        session.info = session.initialize()
        _SESSION_CACHE[key] = session
        return session
    except Exception:
        try:
            if 'session' in locals():
                session.close()
        finally:
            lease.close()
        raise

class Session:
    def __init__(self, command, env, root, timeout=DEFAULT_TIMEOUT):
        self.root, self.timeout = root, timeout
        self.ident, self.tool_attempted = 0, False
        self.events = queue.Queue()
        self.proc = subprocess.Popen(command + ["mcp", "connect"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, cwd=str(root), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        def read():
            try:
                while True:
                    line = self.proc.stdout.readline(MAX_MESSAGE + 1)
                    if not line:
                        break
                    if len(line) > MAX_MESSAGE or not line.endswith(b"\n"):
                        self.events.put(PascalError("PROTOCOL_ERROR", "Pascal response was too large or incomplete."))
                        return
                    try:
                        message = json.loads(line)
                    except (ValueError, UnicodeError):
                        self.events.put(PascalError("PROTOCOL_ERROR", "Pascal wrote a non-JSON protocol message."))
                        return
                    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                        self.events.put(PascalError("PROTOCOL_ERROR", "Invalid Pascal JSON-RPC envelope."))
                        return
                    self.events.put(message)
            except OSError:
                pass
            finally:
                self.events.put(PascalError("CONNECTION_CLOSED", "Pascal stdio closed before a correlated response."))
        self.reader = threading.Thread(target=read, daemon=True)
        self.reader.start()

    def _write(self, message):
        try:
            self.proc.stdin.write((json.dumps(message, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8"))
            self.proc.stdin.flush()
        except (OSError, ValueError):
            raise PascalError("CONNECTION_CLOSED", "Pascal request could not complete; inspect its state before retrying.")

    def request(self, method, params):
        self.ident += 1
        ident = self.ident
        if method == "tools/call":
            self.tool_attempted = True
        self._write({"jsonrpc": "2.0", "id": ident, "method": method, "params": params})
        deadline = time.monotonic() + self.timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PascalError("TIMEOUT", "Pascal request timed out; do not replay uncertain writes.")
            try:
                reply = self.events.get(timeout=remaining)
            except queue.Empty:
                raise PascalError("TIMEOUT", "Pascal request timed out; do not replay uncertain writes.")
            if isinstance(reply, Exception):
                raise reply
            if "method" in reply:
                if "id" in reply:
                    self._write({"jsonrpc": "2.0", "id": reply["id"], "error": {"code": -32601, "message": "ArchJIA Pascal adapter does not implement this client capability"}})
                continue
            if reply.get("id") != ident:
                continue
            if "error" in reply:
                raise PascalError("PASCAL_RPC_ERROR", "Pascal rejected the request.", response=reply["error"])
            if not isinstance(reply.get("result"), dict):
                raise PascalError("PROTOCOL_ERROR", "Pascal MCP result must be an object.")
            return reply["result"]

    def initialize(self):
        info = self.request("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "ArchJIA", "version": "0.2.0"}})
        if info.get("protocolVersion") not in ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05") or not isinstance(info.get("serverInfo"), dict) or not info["serverInfo"].get("name"):
            raise PascalError("PROTOCOL_ERROR", "Pascal did not negotiate a supported MCP initialization response.")
        self._write({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return info

    def catalog(self):
        tools, cursor, seen = [], None, set()
        for _ in range(100):
            page = self.request("tools/list", {} if cursor is None else {"cursor": cursor})
            if not isinstance(page.get("tools"), list):
                raise PascalError("PROTOCOL_ERROR", "Pascal did not return a real tools catalog.")
            for tool in page["tools"]:
                if not isinstance(tool, dict) or not isinstance(tool.get("name"), str) or tool["name"] in seen or not isinstance(tool.get("inputSchema"), dict):
                    raise PascalError("PROTOCOL_ERROR", "Pascal tool catalog contains invalid or duplicate entries.")
                seen.add(tool["name"])
                tools.append(tool)
            cursor = page.get("nextCursor")
            if not cursor:
                return tools
        raise PascalError("PROTOCOL_ERROR", "Pascal catalog pagination exceeded its limit.")

    def close(self):
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.terminate()  # Only our connector, never the managed service PID.
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=2)
        if self.proc.stdout:
            self.proc.stdout.close()

def _has_remote_input(value):
    if isinstance(value, str):
        return bool(re.search(r"https?://", value, re.I))
    if isinstance(value, dict):
        return any(_has_remote_input(item) for item in value.values())
    if isinstance(value, list):
        return any(_has_remote_input(item) for item in value)
    return False

def _policy(tool, arguments, params):
    name, annotations = tool["name"], tool.get("annotations", {})
    network = annotations.get("openWorldHint") is not False or name in NETWORK_TOOLS or _has_remote_input(arguments)
    if network and params.get("allow_network") is not True:
        raise PascalError("NETWORK_INTENT_REQUIRED", "This tool may use remote images/assets or upload data. allow_network=true must reflect explicit user intent; modeling/setup authorization alone is insufficient.")
    if annotations.get("readOnlyHint") is not True and params.get("confirmed") is not True:
        raise PascalError("CONFIRMATION_REQUIRED", "confirmed=true is required for non-read-only tools, including get_project_status which can switch the active scene.")
    if name in SAMPLING_TOOLS:
        raise PascalError("SAMPLING_UNSUPPORTED", "This image tool requires MCP host sampling. The adapter does not implement sampling and will not upload the image to another provider.")
    return {"read_only": annotations.get("readOnlyHint") is True, "network_authorized": network}

def _audit(root, value):
    directory = _under_root(root, root / "jobs/pascal")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (uuid.uuid4().hex + ".json")
    with path.open("x", encoding="utf-8") as handle:
        json.dump(_redact(value, root), handle, ensure_ascii=False, indent=2)
    return str(path)

def _call_locked(name, params, context):
    root = Path(context["root"] if isinstance(context, dict) else context.root).resolve()
    session = None
    try:
        if name not in {tool["name"] for tool in tools()}:
            raise PascalError("UNKNOWN_TOOL", "Unknown Pascal adapter tool.")
        if not isinstance(params, dict):
            raise PascalError("INVALID_ARGUMENT", "Pascal parameters must be an object.")
        if name == "archjia_pascal_call" and (not isinstance(params.get("tool"), str) or not params["tool"] or not isinstance(params.get("arguments"), dict)):
            raise PascalError("INVALID_ARGUMENT", "tool and arguments must be a tool name and object.")
        cmd, env = _config(root)
        if name == "archjia_pascal_status":
            completed = subprocess.run(cmd + ["mcp", "status", "--json"], env=env, capture_output=True, timeout=15, cwd=str(root), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                data = json.loads(completed.stdout)
            except (ValueError, UnicodeError):
                raise PascalError("STATUS_FAILED", "Pascal CLI did not return valid status JSON.")
            cached = _SESSION_CACHE.get(os.path.normcase(str(root)))
            connected = cached is not None and cached.proc.poll() is None and not getattr(cached, "failed", None)
            status = "SESSION_AVAILABLE" if connected else "SESSION_UNCERTAIN" if cached is not None else "SESSION_INITIALIZATION_REQUIRED" if data.get("healthy") is True else "CHECKED"
            return _redact({"ok": completed.returncode == 0, "installed": True, "connected": connected, "service_healthy": data.get("healthy") is True, "status": status if completed.returncode == 0 else "STATUS_FAILED", "details": data, "storage": str(root / "state/pascal"), "sampling_supported": False}, root)
        persistent = context.get("persistent_session", False) if isinstance(context, dict) else getattr(context, "persistent_session", False)
        if persistent is not True:
            raise PascalError("PERSISTENT_SESSION_REQUIRED", "Pascal catalog/model calls require a persistent MCP broker connection. A short-lived CLI connector can reset the active scene; only status is allowed from the CLI.")
        session = _cached_session(root, cmd, env, params)
        session.tool_attempted = False
        info = session.info
        catalog = session.catalog()
        if name == "archjia_pascal_tools":
            return {"ok": True, "connected": True, "backend": "Pascal project-local service", "server": info["serverInfo"], "tools": catalog, "sampling_supported": False, "network_policy": "Remote images/assets/uploads require explicit allow_network intent; loopback transport does not imply offline tool execution."}
        tool = next((entry for entry in catalog if entry["name"] == params["tool"]), None)
        if tool is None:
            raise PascalError("UNKNOWN_REMOTE_TOOL", "Tool is not advertised by this actual Pascal release.")
        policy = _policy(tool, params["arguments"], params)
        argument_hash = hashlib.sha256(json.dumps(params["arguments"], sort_keys=True, allow_nan=False).encode("utf-8")).hexdigest()
        result = session.request("tools/call", {"name": params["tool"], "arguments": params["arguments"]})
        status = "TOOL_ERROR" if result.get("isError") else "TOOL_RETURNED"
        audit = _audit(root, {"time": datetime.now(timezone.utc).isoformat(), "tool": params["tool"], "argument_sha256": argument_hash, "status": status, "automatic_retry": False, **policy})
        return _redact({"ok": not bool(result.get("isError")), "status": status, "backend": "Pascal project-local service", "tool": params["tool"], "result": result, "audit_file": audit, "automatic_retry": False}, root)
    except PascalError as error:
        uncertain = session is not None and session.tool_attempted and error.code in ("TIMEOUT", "CONNECTION_CLOSED", "PROTOCOL_ERROR")
        if session is not None and error.code in ("TIMEOUT", "CONNECTION_CLOSED", "PROTOCOL_ERROR"):
            session.failed = error.code
        return _redact({"ok": False, "status": "CALL_OUTCOME_UNKNOWN" if uncertain else error.code, "error": {"code": error.code, "message": str(error), **error.details}, "automatic_retry": False}, root)
    except Exception as error:
        return _redact({"ok": False, "status": "CALL_OUTCOME_UNKNOWN" if session is not None and session.tool_attempted else "ACTION_REQUIRED", "error": str(error), "automatic_retry": False}, root)

def call(name, params, context):
    # Serializes request IDs and their response queue within one long-lived
    # connection. The OS lease excludes other ArchJIA processes.
    with _CACHE_LOCK:
        return _call_locked(name, params, context)
