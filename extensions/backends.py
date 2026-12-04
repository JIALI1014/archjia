"""Isolated optional engineering backends; no host plugin is silently activated.

Dependency code runs in a child Python process, with backends-site ahead of the
core environment. Credentials are read only from environment variables.
"""
from __future__ import annotations

import contextlib
import hashlib
import http.client
import importlib.metadata
import io
import ipaddress
import json
import math
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit
import uuid

APP_ROOT = Path(__file__).resolve().parents[1]
SITE = APP_ROOT / "runtime/backends-site"
MAX_JSON = 32 * 1024 * 1024
_EXPLICIT_SECRETS = []


class BackendError(Exception):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code, self.details = code, details


def fail(code, message, **details):
    raise BackendError(code, message, **details)


def _schema(name, description, properties=None, required=(), write=False):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties or {}, "required": list(required), "additionalProperties": False},
            "annotations": {"readOnlyHint": not write, "destructiveHint": False, "openWorldHint": False}}


def tools():
    text = {"type": "string", "minLength": 1}
    confirmed = {"const": True}
    remote = {"server": text, "token_env": {"type": "string", "default": "SPECKLE_TOKEN"}}
    return [
        _schema("archjia_backend_status", "Check installed isolated engineering libraries, simulator executables and RhinoAI host/version availability; no service is started."),
        _schema("archjia_honeybee_create_model", "Create a real Honeybee HBJSON shoebox/rooms model with energy and Radiance properties. Units are metres; this is a preliminary model, not an annual simulation.",
                {"rooms": {"type": "array", "items": {"type": "object"}, "minItems": 1, "maxItems": 100},
                 "window_ratio": {"type": "number", "minimum": 0, "maximum": 0.95},
                 "wall_material": {"type": "object"}, "identifier": text, "confirmed": confirmed}, ("rooms", "confirmed"), True),
        _schema("archjia_honeybee_analyze", "Read HBJSON, run real Honeybee checks and calculate geometry/assembly heat-transfer and optional Ladybug sun positions. Does not invent EnergyPlus/Radiance simulation results.",
                {"model_path": text, "solar": {"type": "object"}}, ("model_path",)),
        _schema("archjia_speckle_serialize", "Round-trip a user JSON payload through the real Speckle Base SDK and save a new local content-addressed object. No remote connection or user cache is used.",
                {"input_path": text, "confirmed": confirmed}, ("input_path", "confirmed"), True),
        _schema("archjia_speckle_diff", "Compare two local JSON/Speckle object versions and report property changes with source hashes; no remote connection.",
                {"left_path": text, "right_path": text}, ("left_path", "right_path")),
        _schema("archjia_speckle_connect", "Authenticate a real Speckle SDK connection using an environment token. Never prints/persists the credential; missing credentials return AUTH_REQUIRED.", remote, ("server",)),
        _schema("archjia_speckle_send", "Upload an object once and optionally create a model version through the actual SDK. Requires user authorization and an environment token. Never automatically retries an uncertain write.",
                {**remote, "project_id": text, "model_id": text, "input_path": text, "message": text, "confirmed": confirmed}, ("server", "project_id", "input_path", "confirmed"), True),
        _schema("archjia_speckle_receive", "Receive a real Speckle object by ID into a NEW local SDK JSON file; authenticated API and memory-only transport cache.",
                {**remote, "project_id": text, "object_id": text, "confirmed": confirmed}, ("server", "project_id", "object_id", "confirmed"), True),
        _schema("archjia_mcp_backend_discover", "Initialize a configured RhinoAI/Grasshopper stdio or loopback HTTP MCP and read its real tool catalog. RhinoAI requires an installed compatible licensed host; prepared files are not connectivity.",
                {"provider": text, "config_path": text}, ("provider",)),
        _schema("archjia_mcp_backend_call", "Call one discovered external MCP tool once in the same session. Requires explicit user intent; a timeout is an unknown write outcome and is never retried.",
                {"provider": text, "config_path": text, "tool": text, "arguments": {"type": "object"}, "confirmed": confirmed}, ("provider", "tool", "confirmed"), True),
    ]


def _root(context):
    value = context.get("root") if isinstance(context, dict) else getattr(context, "root", None)
    if value is None:
        fail("CONTEXT_REQUIRED", "ArchJIA root is required.")
    return Path(value).resolve()


def _secrets():
    return _EXPLICIT_SECRETS + [value for key, value in os.environ.items() if re.search(r"TOKEN|PASSWORD|SECRET|API_KEY", key, re.I) and len(value) >= 4]


def redact(value):
    if isinstance(value, str):
        for secret in _secrets():
            value = value.replace(secret, "[REDACTED]")
        return value
    if isinstance(value, dict):
        return {key: redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def read_json(path):
    path = Path(path)
    if not path.is_absolute() or not path.is_file():
        fail("FILE_REQUIRED", "An existing absolute local JSON/HBJSON path is required.")
    if path.stat().st_size > MAX_JSON:
        fail("INPUT_TOO_LARGE", "JSON input exceeds 32 MiB.")
    def invalid(value):
        raise ValueError("Nonfinite JSON value: " + value)
    return json.loads(path.read_text(encoding="utf-8-sig"), parse_constant=invalid)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        json.dump(redact(value), handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def job_dir(root, kind):
    path = root / "jobs" / kind / uuid.uuid4().hex
    path.mkdir(parents=True, exist_ok=False)
    return path


def authorize(params):
    if params.get("confirmed") is not True:
        fail("CONFIRMATION_REQUIRED", "confirmed=true must record the user's request for this operation.")


def dependency(name):
    try:
        return __import__(name)
    except ImportError:
        fail("DEPENDENCY_MISSING", "Install ArchJIA's isolated engineering libraries first.", installation=[str(APP_ROOT / "runtime/python/python.exe"), "-B", str(APP_ROOT / "scripts/install_backends.py"), "--apply"])


def _rhino_installations():
    found = []
    if os.name == "nt":
        import winreg
        for major in (7, 8, 9):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"SOFTWARE\\McNeel\\Rhinoceros\\{major}.0\\Install") as key:
                    executable = winreg.QueryValueEx(key, "ExePath")[0]
                    if Path(executable).is_file():
                        found.append({"major": major, "executable": executable})
            except OSError:
                pass
    return found


def _status(root):
    packages = {}
    for distribution, module in (("honeybee-core", "honeybee"), ("honeybee-energy", "honeybee_energy"), ("honeybee-radiance", "honeybee_radiance"), ("specklepy", "specklepy")):
        try:
            dependency(module)
            packages[distribution] = {"status": "IMPORT_VERIFIED", "version": importlib.metadata.version(distribution)}
        except BackendError:
            packages[distribution] = {"status": "DEPENDENCY_MISSING"}
    rhinos = _rhino_installations()
    simulators = {}
    for name, executable in (("energyplus", "energyplus"), ("radiance_rtrace", "rtrace"), ("radiance_oconv", "oconv")):
        path = shutil.which(executable)
        simulators[name] = {"status": "EXECUTABLE_DISCOVERED" if path else "SIMULATOR_MISSING", "path": path}
    return {"ok": True, "status": "CHECKED", "libraries": packages,
            "simulators": simulators,
            "speckle_transport": {"mode": "legacy-json", "sdk_api_deprecated": True, "bundle_only_supported": False},
            "speckle_remote": {"status": "UNPROBED" if os.environ.get("SPECKLE_TOKEN") else "AUTH_REQUIRED"},
            "rhinoai": {"status": "UNPROBED" if any(item["major"] >= 8 for item in rhinos) else "HOST_VERSION_UNSUPPORTED",
                        "required_host": "Licensed Rhino 8 or 9; Rhino 7 is not supported by McNeel RhinoAI.", "installed_hosts": rhinos,
                        "prepared_connector": (root / "runtime/provider-artifacts/rhinoai/connector.mcpb").is_file(), "connected": False},
            "grasshopper_mcp": {"status": "UNPROBED", "connected": False}}


def _hb_imports():
    dependency("honeybee_energy")
    dependency("honeybee_radiance")
    from honeybee.model import Model
    from honeybee.room import Room
    return Model, Room


def _number(value, name, minimum=None, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
        fail("INVALID_ARGUMENT", name + " is outside its supported finite numeric range.")
    return value


def _hb_create(params, root):
    authorize(params)
    Model, Room = _hb_imports()
    from ladybug_geometry.geometry3d import Point3D
    from honeybee_energy.material.opaque import EnergyMaterial
    from honeybee_energy.construction.opaque import OpaqueConstruction
    from honeybee_radiance.modifier.material import Plastic
    rooms = params.get("rooms")
    if not isinstance(rooms, list) or not 1 <= len(rooms) <= 100:
        fail("INVALID_ARGUMENT", "rooms must contain 1–100 room definitions.")
    ratio = _number(params.get("window_ratio", 0.3), "window_ratio", 0, 0.95)
    material = params.get("wall_material", {"thickness": 0.2, "conductivity": 0.04, "density": 30, "specific_heat": 1400})
    if not isinstance(material, dict):
        fail("INVALID_ARGUMENT", "wall_material must be an object.")
    values = {key: _number(material.get(key), key, 0.000001) for key in ("thickness", "conductivity", "density", "specific_heat")}
    construction = OpaqueConstruction("ArchJIA_User_Wall", [EnergyMaterial("ArchJIA_User_Layer", **values)])
    modifier = Plastic("ArchJIA_Diffuse_Wall", r_reflectance=0.5, g_reflectance=0.5, b_reflectance=0.5)
    result = []
    for index, room in enumerate(rooms):
        if not isinstance(room, dict):
            fail("INVALID_ARGUMENT", "Each room definition must be an object.")
        size = [_number(room.get(key), key, 0.01, 10000) for key in ("width", "depth", "height")]
        origin = room.get("origin", [index * (size[0] + 1), 0, 0])
        if not isinstance(origin, list) or len(origin) != 3:
            fail("INVALID_ARGUMENT", "Room origin must have three metre coordinates.")
        origin = [_number(value, "origin", -1e7, 1e7) for value in origin]
        box = Room.from_box(room.get("identifier", "Room_" + str(index + 1)), *size, origin=Point3D(*origin))
        for face in box.faces:
            if face.type.name == "Wall":
                face.properties.energy.construction = construction
                face.properties.radiance.modifier = modifier
                if ratio:
                    face.apertures_by_ratio(ratio)
        result.append(box)
    model = Model(params.get("identifier", "ArchJIA_Preliminary"), result, units="Meters")
    issues = model.check_all(raise_exception=False, detailed=True)
    if issues:
        fail("MODEL_INVALID", "Honeybee rejected the generated model.", issues=issues)
    directory = job_dir(root, "honeybee")
    path = directory / "model.hbjson"
    write_json(path, model.to_dict())
    from honeybee_radiance.writer import model_to_rad
    from honeybee_energy.writer import model_to_idf
    radiance_geometry, radiance_modifiers = model_to_rad(model)
    exports = {}
    for filename, content in (("scene.rad", radiance_geometry), ("materials.rad", radiance_modifiers),
                              ("model.geometry-materials.idf", model_to_idf(model))):
        exported = directory / filename
        with exported.open("x", encoding="utf-8") as handle:
            handle.write(content)
        exports[filename] = {"path": str(exported), "sha256": hashlib.sha256(exported.read_bytes()).hexdigest()}
    manifest = {"classification": "preliminary", "operation": "honeybee_create_model", "model_path": str(path),
                "units": "Meters", "rooms": len(result), "window_ratio": ratio, "assumed_wall_material": material,
                "exports": exports,
                "assumptions": ["Window ratio is applied to all exterior walls.", "Default wall layer, reflectance and other Honeybee constructions are preliminary assumptions unless explicitly supplied.", "The IDF is a geometry/material/load segment, not a completed simulation input with weather and simulation parameters.", "No weather file, HVAC sizing, annual energy simulation or Radiance illuminance calculation was performed."]}
    write_json(directory / "job.json", manifest)
    return {"ok": True, "status": "MODEL_CREATED_VALIDATED", **manifest, "job_file": str(directory / "job.json")}


def _hb_analyze(params, root):
    Model, _ = _hb_imports()
    source = Path(params.get("model_path", ""))
    data = read_json(source)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    model = Model.from_dict(data)
    issues = model.check_all(raise_exception=False, detailed=True)
    scale = {"Meters": 1, "Millimeters": 0.001, "Centimeters": 0.01, "Feet": 0.3048, "Inches": 0.0254}.get(model.units)
    if scale is None:
        fail("UNSUPPORTED_UNITS", "Honeybee model units are not supported for metric reporting.")
    surfaces = []
    for face in model.faces:
        if face.boundary_condition.name != "Outdoors":
            continue
        construction = face.properties.energy.construction
        surfaces.append({"identifier": face.identifier, "face_type": face.type.name,
                         "opaque_area_m2": (face.area - face.aperture_area - sum(door.area for door in face.doors)) * scale ** 2,
                         "aperture_area_m2": face.aperture_area * scale ** 2,
                         "construction": construction.identifier, "u_factor_w_m2k": construction.u_factor})
    solar = []
    if "solar" in params:
        from ladybug.sunpath import Sunpath
        settings = params["solar"]
        if not isinstance(settings, dict):
            fail("INVALID_ARGUMENT", "solar must be an object.")
        sunpath = Sunpath(latitude=_number(settings.get("latitude"), "latitude", -90, 90),
                          longitude=_number(settings.get("longitude"), "longitude", -180, 180),
                          time_zone=_number(settings.get("time_zone", 8), "time_zone", -12, 14))
        month, day = settings.get("month", 6), settings.get("day", 21)
        hours = settings.get("hours", [9, 12, 15])
        if not isinstance(hours, list) or len(hours) > 48:
            fail("INVALID_ARGUMENT", "solar.hours must contain at most 48 local decimal hours.")
        for hour in hours:
            sun = sunpath.calculate_sun(month, day, _number(hour, "hour", 0, 23.999))
            solar.append({"month": month, "day": day, "local_hour": hour, "altitude_deg": sun.altitude, "azimuth_deg": sun.azimuth, "above_horizon": sun.altitude > 0})
    metrics = {"floor_area_m2": model.floor_area * scale ** 2, "volume_m3": model.volume * scale ** 3,
               "exterior_wall_area_m2": model.exterior_wall_area * scale ** 2,
               "exterior_aperture_area_m2": model.exterior_aperture_area * scale ** 2,
               "opaque_envelope_ua_w_k": sum(surface["opaque_area_m2"] * surface["u_factor_w_m2k"] for surface in surfaces)}
    metrics["aperture_to_floor_ratio"] = metrics["exterior_aperture_area_m2"] / metrics["floor_area_m2"] if metrics["floor_area_m2"] else None
    report = {"ok": not bool(issues), "status": "ANALYZED" if not issues else "MODEL_INVALID", "classification": "preliminary",
              "source_model": str(source), "source_sha256": digest, "issues": issues, "metrics": metrics,
              "opaque_surfaces": surfaces, "solar_positions": solar,
              "analysis_scope": "Honeybee geometry/energy-construction checks, opaque UA and Ladybug solar geometry. UA is not a heating load or annual energy use; aperture ratio is not a daylight compliance result.",
              "annual_energy_simulated": False, "radiance_illuminance_simulated": False}
    directory = job_dir(root, "honeybee-analysis")
    write_json(directory / "report.json", report)
    report["report_path"] = str(directory / "report.json")
    if hashlib.sha256(source.read_bytes()).hexdigest() != digest:
        fail("SOURCE_CHANGED", "HBJSON changed during analysis; results were not accepted.")
    return report


def _serializer():
    dependency("specklepy")
    from specklepy.objects.base import Base
    from specklepy.serialization.base_object_serializer import BaseObjectSerializer
    return Base, BaseObjectSerializer


def _speckle_base(path):
    Base, Serializer = _serializer()
    payload = read_json(path)
    if redact(payload) != payload:
        fail("CREDENTIAL_IN_PAYLOAD", "The model payload contains an environment credential; remove it before serializing or publishing.")
    if isinstance(payload, dict) and "speckle_type" in payload:
        return Serializer().read_json(json.dumps(payload, allow_nan=False))
    base = Base()
    base["applicationId"] = "ArchJIA"
    base["data"] = payload
    return base


def _speckle_serialize(params, root):
    authorize(params)
    _, Serializer = _serializer()
    base = _speckle_base(params.get("input_path", ""))
    identifier, encoded = Serializer().write_json(base)
    decoded = Serializer().read_json(encoded)
    roundtrip_id, _ = Serializer().write_json(decoded)
    if roundtrip_id != identifier:
        fail("ROUNDTRIP_FAILED", "SDK serialization did not preserve the content address.")
    directory = job_dir(root, "speckle-local")
    output = directory / "object.speckle.json"
    write_json(output, json.loads(encoded))
    return {"ok": True, "status": "SDK_ROUNDTRIP_VERIFIED", "object_id": identifier,
            "output_path": str(output), "remote_connected": False, "sdk_json_api": "deprecated-but-supported; pinned SDK version recorded in backends-lock.json"}


def _payload(path):
    _, Serializer = _serializer()
    base = _speckle_base(path)
    _, encoded = Serializer().write_json(base)
    value = json.loads(encoded)
    return value.get("data", value)


def _speckle_diff(params, root):
    left, right = _payload(params.get("left_path", "")), _payload(params.get("right_path", ""))
    changes = []
    def compare(a, b, path):
        if len(changes) >= 10000:
            fail("DIFF_TOO_LARGE", "More than 10,000 differences; split the compared models.")
        if isinstance(a, dict) and isinstance(b, dict):
            for key in sorted(a.keys() | b.keys()):
                child = path + "/" + str(key).replace("~", "~0").replace("/", "~1")
                if key not in a:
                    changes.append({"path": child, "kind": "added", "after": b[key]})
                elif key not in b:
                    changes.append({"path": child, "kind": "removed", "before": a[key]})
                else:
                    compare(a[key], b[key], child)
        elif type(a) is not type(b) or a != b:
            changes.append({"path": path or "/", "kind": "changed", "before": a, "after": b})
    compare(left, right, "")
    directory = job_dir(root, "speckle-diff")
    report = {"ok": True, "status": "COMPARED", "change_count": len(changes), "changes": changes,
              "left_sha256": hashlib.sha256(Path(params["left_path"]).read_bytes()).hexdigest(),
              "right_sha256": hashlib.sha256(Path(params["right_path"]).read_bytes()).hexdigest()}
    write_json(directory / "diff.json", report)
    return {**report, "report_path": str(directory / "diff.json")}


def _remote_url(value, loopback=False):
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError()
        host = parsed.hostname
        local = host.lower() == "localhost"
        if not local:
            try:
                local = ipaddress.ip_address(host).is_loopback
            except ValueError:
                pass
        if (loopback and not local) or (not local and parsed.scheme != "https"):
            raise ValueError()
        if not loopback and parsed.path not in ("", "/"):
            raise ValueError()
        if parsed.port is not None and not 1 <= parsed.port <= 65535:
            raise ValueError()
        return parsed
    except (TypeError, ValueError):
        fail("INVALID_ENDPOINT", "Use HTTPS for remote Speckle, or a loopback HTTP(S) endpoint. Credentials/query strings are not accepted in URLs.")


def _speckle_client(params):
    token_name = params.get("token_env", "SPECKLE_TOKEN")
    if not isinstance(token_name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", token_name):
        fail("INVALID_ARGUMENT", "token_env must name an environment variable, not contain the credential.")
    token = os.environ.get(token_name)
    if not token:
        fail("AUTH_REQUIRED", "Set the named environment variable to your Speckle personal access token before connecting.", token_env=token_name)
    _EXPLICIT_SECRETS.append(token)
    dependency("specklepy")
    from specklepy.api.client import SpeckleClient
    endpoint = _remote_url(params.get("server"))
    client = SpeckleClient(host=endpoint.netloc, use_ssl=endpoint.scheme == "https", connection_retries=0, connection_timeout=15)
    client.authenticate_with_token(token)
    # SDK authentication rebuilds the transport with its own retry defaults.
    # Reset them before any version mutation; do not retry uncertain writes.
    client.httpclient.transport.retries = 0
    client.httpclient.transport.default_timeout = 15
    return client


def _speckle_remote(name, params, root):
    if name != "archjia_speckle_connect":
        authorize(params)
    if name == "archjia_speckle_receive" and str(params.get("object_id", "")).startswith("bundle."):
        fail("UNSUPPORTED_REMOTE_FORMAT", "This adapter uses Speckle's legacy JSON object rail. Bundle-only versions require the separate specklepy[bundle]/pyarrow integration, which was not installed.")
    client = _speckle_client(params)
    if name == "archjia_speckle_connect":
        user_id = getattr(client.account.userInfo, "id", None)
        if not user_id:
            fail("AUTH_SCOPE_REQUIRED", "The token did not permit an authenticated profile read; connection authentication is not verified. Grant profile:read or verify a specific project operation.")
        return {"ok": True, "status": "AUTHENTICATED", "server": client.url, "user_id": user_id,
                "server_version": getattr(client.account.serverInfo, "version", None)}
    from specklepy.api import operations
    from specklepy.transports.server import ServerTransport
    from specklepy.transports.memory import MemoryTransport
    # ServerTransport's default POST retry policy is unsuitable for uncertain
    # writes. This worker is one-operation-only; replace its session factory.
    import importlib
    from requests.adapters import HTTPAdapter
    server_module = importlib.import_module("specklepy.transports.server.server")
    sender_module = importlib.import_module("specklepy.transports.server.batch_sender")
    original_session_factory = server_module.setup_session
    def no_retry_session(token):
        session = original_session_factory(token)
        for scheme in ("http://", "https://"):
            session.mount(scheme, HTTPAdapter(max_retries=0))
        request = session.request
        def bounded_request(*args, **kwargs):
            kwargs.setdefault("timeout", 30)
            kwargs["allow_redirects"] = False
            return request(*args, **kwargs)
        session.request = bounded_request
        return session
    server_module.setup_session = no_retry_session
    sender_module.setup_session = no_retry_session
    _, Serializer = _serializer()
    project = params.get("project_id")
    if not isinstance(project, str) or not project:
        fail("INVALID_ARGUMENT", "project_id is required.")
    transport = ServerTransport(client=client, stream_id=project)
    directory = job_dir(root, "speckle-remote")
    record = {"operation": name, "project_id": project, "server": client.url, "automatic_retry": False}
    write_json(directory / "request.json", record)
    if name == "archjia_speckle_send":
        base = _speckle_base(params.get("input_path", ""))
        try:
            identifier = operations.send(base, transports=[transport], use_default_cache=False)
            record.update(object_id=identifier, status="OBJECT_SENT", version_created=False)
            if params.get("model_id"):
                from specklepy.api.inputs.version_inputs import CreateVersionInput
                version = client.version.create(CreateVersionInput(project_id=project, model_id=params["model_id"], object_id=identifier,
                                                                 message=params.get("message", "ArchJIA preliminary object"), source_application="ArchJIA"))
                record.update(status="VERSION_CREATED", version_id=version.id, version_created=True)
        except Exception as error:
            record.update(status="REMOTE_WRITE_OUTCOME_UNKNOWN", error=redact(str(error)))
            write_json(directory / "outcome.json", record)
            return {"ok": False, **record, "job_path": str(directory), "next_action": "Inspect remote project objects/versions before any retry. No automatic retry was requested by ArchJIA."}
    else:
        identifier = params.get("object_id")
        base = operations.receive(identifier, remote_transport=transport, local_transport=MemoryTransport())
        _, encoded = Serializer().write_json(base)
        output = directory / "received.speckle.json"
        write_json(output, json.loads(encoded))
        record.update(status="OBJECT_RECEIVED", object_id=identifier, output_path=str(output))
    write_json(directory / "outcome.json", record)
    return {"ok": True, **record, "job_path": str(directory)}


class MCPConnection:
    """One bounded stdio / streamable-HTTP JSON-RPC session, without retries."""
    def __init__(self, settings):
        self.settings = settings
        self.next_id = 0
        self.session = None
        self.process = None
        self.sent_tool_call = False
        self.timeout = min(120, max(1, float(settings.get("timeout", 20))))
        if settings.get("transport") == "stdio":
            command, args = settings.get("command"), settings.get("args", [])
            if not isinstance(command, str) or not isinstance(args, list) or any(not isinstance(arg, str) for arg in args):
                fail("INVALID_CONFIG", "stdio configuration requires a command and string argument array.")
            env = os.environ.copy()
            for key, name in settings.get("env_from", {}).items():
                if name not in os.environ:
                    fail("AUTH_REQUIRED", "External MCP environment value is missing.", environment_variable=name)
                env[key] = os.environ[name]
            self.process = subprocess.Popen([command, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                            text=True, encoding="utf-8", env=env, cwd=settings.get("cwd"),
                                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.messages = queue.Queue()
            def reader():
                try:
                    for line in self.process.stdout:
                        if len(line) > MAX_JSON:
                            self.messages.put(ValueError("MCP message exceeded limit"))
                            return
                        self.messages.put(json.loads(line))
                except Exception as error:
                    self.messages.put(error)
                finally:
                    self.messages.put(EOFError("MCP process exited"))
            threading.Thread(target=reader, daemon=True).start()
        elif settings.get("transport") == "http":
            self.endpoint = _remote_url(settings.get("url"), loopback=True)
        else:
            fail("INVALID_CONFIG", "MCP transport must be stdio or http.")

    def request(self, method, params=None, notification=False):
        self.next_id += 1
        ident = self.next_id
        message = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notification:
            message["id"] = ident
        if method == "tools/call":
            self.sent_tool_call = True
        if self.process is not None:
            self.process.stdin.write(json.dumps(message, ensure_ascii=False, allow_nan=False) + "\n")
            self.process.stdin.flush()
            if notification:
                return None
            deadline = time.monotonic() + self.timeout
            while True:
                if time.monotonic() >= deadline:
                    raise TimeoutError("MCP response deadline exceeded")
                item = self.messages.get(timeout=max(0.001, deadline - time.monotonic()))
                if isinstance(item, Exception):
                    raise item
                if item.get("id") == ident:
                    response = item
                    break
        else:
            cls = http.client.HTTPSConnection if self.endpoint.scheme == "https" else http.client.HTTPConnection
            host = "127.0.0.1" if self.endpoint.hostname == "localhost" else self.endpoint.hostname
            connection = cls(host, self.endpoint.port, timeout=self.timeout)
            headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}
            if self.session:
                headers["Mcp-Session-Id"] = self.session
            try:
                connection.request("POST", self.endpoint.path or "/mcp", json.dumps(message, allow_nan=False).encode("utf-8"), headers)
                raw = connection.getresponse()
                if raw.status not in (200, 202, 204):
                    fail("MCP_HTTP_ERROR", "MCP HTTP request failed; no redirect or retry was attempted.", http_status=raw.status)
                self.session = raw.getheader("Mcp-Session-Id") or self.session
                if notification:
                    return None
                if "text/event-stream" in raw.getheader("Content-Type", ""):
                    total = 0
                    while True:
                        line = raw.readline(MAX_JSON + 1)
                        total += len(line)
                        if not line or total > MAX_JSON:
                            fail("MCP_RESPONSE_INVALID", "MCP SSE response ended without a correlated result.")
                        if line.startswith(b"data:"):
                            candidate = json.loads(line[5:].strip())
                            if candidate.get("id") == ident:
                                response = candidate
                                break
                else:
                    value = raw.read(MAX_JSON + 1)
                    if len(value) > MAX_JSON:
                        fail("MCP_RESPONSE_INVALID", "MCP response exceeded limit.")
                    response = json.loads(value)
            finally:
                connection.close()
        if not isinstance(response, dict) or response.get("id") != ident:
            fail("MCP_RESPONSE_INVALID", "External MCP response did not match the request.")
        if "error" in response:
            fail("MCP_REMOTE_ERROR", "External MCP returned a JSON-RPC error.", response=response["error"])
        return response.get("result")

    def close(self):
        if self.process is not None:
            self.process.stdin.close()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=2)
            self.process.stdout.close()


def _mcp_backend(name, params, root):
    settings_path = Path(params.get("config_path", root / "config/backends.json"))
    configuration = read_json(settings_path)
    provider = params.get("provider")
    settings = configuration.get("mcp_providers", {}).get(provider)
    if not isinstance(settings, dict):
        fail("PROVIDER_NOT_CONFIGURED", "Configure an actual external MCP command or loopback endpoint in config/backends.json.")
    required = settings.get("requires_rhino_major", 8 if provider == "rhinoai" else None)
    if required is not None and not any(item["major"] >= int(required) for item in _rhino_installations()):
        fail("HOST_VERSION_UNSUPPORTED", "This MCP requires an installed compatible licensed Rhino host; prepared plugin files do not satisfy that requirement.", required_rhino_major=required, installed_hosts=_rhino_installations())
    if name == "archjia_mcp_backend_call":
        authorize(params)
    connection = MCPConnection(settings)
    try:
        initialized = connection.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "ArchJIA", "version": "0.1.0"}})
        connection.request("notifications/initialized", notification=True)
        listed = connection.request("tools/list", {})
        if not isinstance(listed, dict) or not isinstance(listed.get("tools"), list):
            fail("MCP_RESPONSE_INVALID", "External MCP did not return a tool catalog.")
        if name == "archjia_mcp_backend_discover":
            return {"ok": True, "status": "MCP_HANDSHAKE_VERIFIED", "provider": provider, "server": initialized,
                    "tools": listed["tools"], "native_document_ready": False,
                    "scope": "Only initialize and tools/list verified; native document readiness must be read through a provider tool."}
        tool = params.get("tool")
        if tool not in [entry.get("name") for entry in listed["tools"]]:
            fail("UNKNOWN_REMOTE_TOOL", "Requested tool is absent from the actual external catalog.")
        result = connection.request("tools/call", {"name": tool, "arguments": params.get("arguments", {})})
        return {"ok": not bool((result or {}).get("isError")), "status": "MCP_TOOL_RETURNED", "provider": provider,
                "result": result, "automatic_retry": False}
    except BackendError:
        raise
    except Exception as error:
        fail("CALL_OUTCOME_UNKNOWN" if connection.sent_tool_call else "MCP_UNAVAILABLE",
             "External MCP operation did not complete; no automatic retry was attempted.", reason=redact(str(error)), automatic_retry=False)
    finally:
        connection.close()


def _dispatch(name, params, root):
    if name == "archjia_backend_status":
        return _status(root)
    if name == "archjia_honeybee_create_model":
        return _hb_create(params, root)
    if name == "archjia_honeybee_analyze":
        return _hb_analyze(params, root)
    if name == "archjia_speckle_serialize":
        return _speckle_serialize(params, root)
    if name == "archjia_speckle_diff":
        return _speckle_diff(params, root)
    if name in ("archjia_speckle_connect", "archjia_speckle_send", "archjia_speckle_receive"):
        return _speckle_remote(name, params, root)
    if name in ("archjia_mcp_backend_discover", "archjia_mcp_backend_call"):
        return _mcp_backend(name, params, root)
    fail("UNKNOWN_TOOL", "Unknown external backend tool.")


def _execute(name, params, root):
    try:
        return redact(_dispatch(name, params, root))
    except BackendError as error:
        return redact({"ok": False, "status": error.code, "error": {"code": error.code, "message": str(error), **error.details}})
    except Exception as error:
        return redact({"ok": False, "status": "BACKEND_FAILED", "error": {"code": "BACKEND_FAILED", "message": str(error)}})


def call(name, params, context):
    if not isinstance(params, dict):
        return {"ok": False, "status": "INVALID_ARGUMENT", "error": "Parameters must be an object."}
    root = _root(context)
    request = {"name": name, "params": params, "root": str(root)}
    try:
        completed = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--worker"],
                                   input=json.dumps(request, ensure_ascii=False, allow_nan=False).encode("utf-8"),
                                   capture_output=True, timeout=180, cwd=APP_ROOT,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if completed.returncode:
            return {"ok": False, "status": "WORKER_FAILED", "error": "Isolated backend worker failed; no native host configuration was changed."}
        return redact(json.loads(completed.stdout))
    except subprocess.TimeoutExpired:
        return {"ok": False, "status": "WORKER_TIMEOUT_OUTCOME_UNKNOWN", "automatic_retry": False,
                "error": "Isolated worker timed out. Inspect any remote operation before retrying."}
    except (OSError, ValueError) as error:
        return redact({"ok": False, "status": "WORKER_FAILED", "error": str(error)})


if __name__ == "__main__" and "--worker" in sys.argv:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(SITE))
    # Python APIs can emit notices; keep the broker's stdout exclusively JSON.
    request = json.loads(sys.stdin.buffer.read(MAX_JSON))
    captured = io.StringIO()
    with contextlib.redirect_stdout(captured):
        response = _execute(request["name"], request["params"], Path(request["root"]))
    sys.stdout.buffer.write(json.dumps(response, ensure_ascii=False, allow_nan=False).encode("utf-8") + b"\n")
