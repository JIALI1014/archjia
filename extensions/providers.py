"""Optional, real external providers for ArchJIA; standard-library broker surface.

No provider is installed by this module. ComfyUI requests stay on loopback,
submission is sent exactly once, and history inspection never downloads outputs.
"""

from __future__ import annotations

import hashlib
import http.client
import importlib
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import sys
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit
import uuid


DEFAULT_COMFY_URL = "http://127.0.0.1:8188"
_MAX_JSON = 16 * 1024 * 1024
_IDENTIFIER = re.compile(r"^[A-Za-z0-9_-]{1,160}$")


class ProviderError(Exception):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code = code
        self.details = details


def _schema(name, description, properties=None, required=(), readonly=True):
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object", "properties": properties or {},
            "required": list(required), "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": readonly, "destructiveHint": False,
            "openWorldHint": False,
        },
    }


def tools():
    """Return independent MCP tool schemas; no probing or imports occur here."""
    url = {"type": "string", "description": "Loopback ComfyUI base URL; default http://127.0.0.1:8188."}
    timeout = {"type": "number", "minimum": 0.1, "maximum": 120}
    return [
        _schema("archjia_provider_status", "Probe real local ComfyUI and optional IfcOpenShell. Does not install or start providers.",
                {"comfy_url": url, "timeout": timeout}),
        _schema("archjia_comfy_submit", "Submit one user-authorized ComfyUI API workflow once. Records ambiguous failures without retrying. Does not install models.",
                {"workflow_path": {"type": "string", "description": "Absolute path to an exported API-format workflow JSON, not a UI graph."},
                 "confirmed": {"type": "boolean", "const": True}, "comfy_url": url, "timeout": timeout},
                ("workflow_path", "confirmed"), readonly=False),
        _schema("archjia_comfy_history", "Read ComfyUI history and save local status/output metadata. Never downloads images, URLs, or other output files.",
                {"prompt_id": {"type": "string"}, "job_id": {"type": "string"},
                 "comfy_url": url, "timeout": timeout}),
        _schema("archjia_ifc_inspect", "Read a real IFC file with optional IfcOpenShell: spatial tree, element counts, units and requested GUID properties. Never edits the IFC.",
                {"path": {"type": "string", "description": "Absolute path to a local .ifc file."},
                 "guids": {"type": "array", "items": {"type": "string"}, "maxItems": 100},
                 "max_depth": {"type": "integer", "minimum": 1, "maximum": 16},
                 "max_nodes": {"type": "integer", "minimum": 1, "maximum": 2000}}, ("path",)),
    ]


def _now():
    return datetime.now(timezone.utc).isoformat()


def _fail(code, message, **details):
    raise ProviderError(code, message, **details)


def _root(context):
    value = context.get("root") if isinstance(context, dict) else getattr(context, "root", None)
    if value is None:
        _fail("CONTEXT_REQUIRED", "Provider context must include the ArchJIA root directory.")
    return Path(value).resolve()


def _timeout(params, default=10):
    value = params.get("timeout", default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0.1 <= value <= 120:
        _fail("INVALID_ARGUMENT", "timeout must be a finite number from 0.1 to 120 seconds.")
    return value


def _base_url(value):
    if not isinstance(value, str):
        _fail("INVALID_URL", "ComfyUI URL must be a loopback HTTP(S) base URL.")
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80)
        if (parsed.scheme not in ("http", "https") or not host or parsed.username is not None
                or parsed.password is not None or parsed.query or parsed.fragment
                or parsed.path not in ("", "/") or not 1 <= port <= 65535):
            raise ValueError()
        # Never resolve arbitrary names or use environment HTTP proxies.
        host = "127.0.0.1" if host.lower() == "localhost" else str(ipaddress.ip_address(host))
        if not ipaddress.ip_address(host).is_loopback:
            raise ValueError()
    except (ValueError, TypeError):
        _fail("LOOPBACK_REQUIRED", "ComfyUI URL must use localhost or a numeric loopback address, without credentials, query, fragment or path.")
    display_host = "[" + host + "]" if ":" in host else host
    return f"{parsed.scheme}://{display_host}:{port}"


def _http_json(base, method, endpoint, timeout, body=None):
    parsed = urlsplit(_base_url(base))
    connection_type = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    connection = connection_type(parsed.hostname, parsed.port, timeout=timeout)
    payload = None if body is None else json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
    try:
        connection.request(method, endpoint, body=payload, headers={"Content-Type": "application/json", "Accept": "application/json"})
        response = connection.getresponse()
        data = response.read(_MAX_JSON + 1)
        if len(data) > _MAX_JSON:
            _fail("RESPONSE_TOO_LARGE", "ComfyUI JSON response exceeded the 16 MiB limit.")
        try:
            def invalid_constant(value):
                raise ValueError(value)
            result = json.loads(data.decode("utf-8-sig"), parse_constant=invalid_constant)
        except (UnicodeError, ValueError):
            _fail("INVALID_RESPONSE", "ComfyUI did not return valid UTF-8 JSON.", http_status=response.status)
        if not 200 <= response.status < 300:
            _fail("HTTP_ERROR", "ComfyUI rejected the request; redirects are never followed.", http_status=response.status, response=result)
        if not isinstance(result, dict):
            _fail("INVALID_RESPONSE", "ComfyUI response must be a JSON object.")
        return result
    except (OSError, http.client.HTTPException) as error:
        _fail("PROVIDER_UNAVAILABLE", "Could not complete the local ComfyUI request.", reason=str(error))
    finally:
        connection.close()


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _identifier(value, field):
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        _fail("INVALID_ARGUMENT", f"{field} must contain 1–160 letters, digits, underscores or hyphens.")
    return value


def _local_file(value, suffix):
    if not isinstance(value, str) or not Path(value).is_absolute():
        _fail("ABSOLUTE_PATH_REQUIRED", "Specify an absolute local file path.")
    path = Path(value).resolve()
    if path.suffix.lower() != suffix or not path.is_file():
        _fail("FILE_NOT_FOUND", f"An existing local {suffix} file is required.", path=str(path))
    return path


def _workflow(path):
    if path.stat().st_size > _MAX_JSON:
        _fail("WORKFLOW_TOO_LARGE", "Workflow JSON exceeds 16 MiB.")
    raw = path.read_bytes()
    try:
        def invalid_constant(value):
            raise ValueError(value)
        value = json.loads(raw.decode("utf-8-sig"), parse_constant=invalid_constant)
    except (UnicodeError, ValueError):
        _fail("INVALID_WORKFLOW", "Workflow must be valid UTF-8 JSON with finite numbers.")
    if not isinstance(value, dict) or not value:
        _fail("INVALID_WORKFLOW", "Export a nonempty ComfyUI API workflow object.")
    if "nodes" in value or "links" in value:
        _fail("UI_GRAPH_NOT_SUPPORTED", "This is a ComfyUI UI graph. Export the workflow in API format before submitting.")
    for node_id, node in value.items():
        if (not isinstance(node_id, str) or not node_id or not isinstance(node, dict)
                or not isinstance(node.get("class_type"), str) or not node["class_type"].strip()
                or not isinstance(node.get("inputs"), dict)):
            _fail("INVALID_WORKFLOW", "API workflow must map node IDs to objects containing class_type and inputs; UI graphs/request envelopes are not accepted.")
    return value, hashlib.sha256(raw).hexdigest()


def _ifc_dependency():
    try:
        importlib.invalidate_caches()
        module=importlib.import_module("ifcopenshell")
        origin=getattr(module,'__file__',None)
        if not origin or not Path(origin).is_file():raise ImportError('The optional package was removed or has no loadable origin; restart the broker before loading it again.')
        return module, None
    except ImportError as error:
        return None, {
            "code": "DEPENDENCY_MISSING", "message": "IfcOpenShell is unavailable in the Python environment running this MCP.",
            "reason": str(error),
            "installation": {
                "command": [sys.executable, "-m", "pip", "install", "ifcopenshell"],
                "note": "Install into the environment that launches this broker. If this embedded runtime lacks pip, use a regular Python environment with pip to run the broker. No installation was performed.",
            },
        }
    except Exception as error:
        return None, {"code": "DEPENDENCY_BROKEN", "message": "IfcOpenShell could not be loaded.", "reason": str(error)}


def _status(params):
    base = _base_url(params.get("comfy_url", DEFAULT_COMFY_URL))
    try:
        stats = _http_json(base, "GET", "/system_stats", _timeout(params, 1.5))
        if not isinstance(stats.get("system"), dict) or not isinstance(stats.get("devices"), list):
            _fail("INVALID_RESPONSE", "Endpoint did not return the expected ComfyUI system/devices statistics.")
        comfy = {"status": "CONNECTED", "available": True, "url": base, "system_stats": stats}
    except ProviderError as error:
        comfy = {"status": "UNAVAILABLE", "available": False, "url": base,
                 "error": {"code": error.code, "message": str(error), **error.details}}
    ifc, error = _ifc_dependency()
    return {"ok": True, "status": "CHECKED", "checked_at": _now(), "providers": {
        "comfyui": comfy,
        "ifcopenshell": {"status": "AVAILABLE", "available": True, "version": str(getattr(ifc, "version", "unknown"))}
        if ifc is not None else {"status": error["code"], "available": False, "error": error},
    }}


def _submit(params, context):
    if params.get("confirmed") is not True:
        _fail("CONFIRMATION_REQUIRED", "confirmed=true must reflect the user's request to execute this workflow.")
    base = _base_url(params.get("comfy_url", DEFAULT_COMFY_URL))
    timeout = _timeout(params)
    path = _local_file(params.get("workflow_path"), ".json")
    workflow, digest = _workflow(path)
    job_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex
    directory = _root(context) / "jobs" / "comfyui" / job_id
    record_path = directory / "job.json"
    record = {"job_id": job_id, "provider": "comfyui", "comfy_url": base, "status": "SUBMITTING",
              "created_at": _now(), "workflow_source": str(path), "workflow_sha256": digest,
              "node_count": len(workflow), "automatic_retry": False}
    _write_json(directory / "workflow.api.json", workflow)
    _write_json(record_path, record)
    try:
        result = _http_json(base, "POST", "/prompt", timeout, {"prompt": workflow, "client_id": job_id})
        prompt_id = result.get("prompt_id")
        if not isinstance(prompt_id, str) or not _IDENTIFIER.fullmatch(prompt_id):
            _fail("INVALID_RESPONSE", "ComfyUI response omitted a valid prompt_id; submission outcome is unknown.", response=result)
    except ProviderError as error:
        rejected = error.code == "HTTP_ERROR" and 400 <= error.details.get("http_status", 0) < 500
        record.update(status="REJECTED" if rejected else "SUBMISSION_UNKNOWN", updated_at=_now(),
                      error={"code": error.code, "message": str(error), **error.details})
        record_error = None
        try:
            _write_json(record_path, record)
        except (OSError, ValueError) as write_error:
            record_error = str(write_error)
        return {"ok": False, "status": record["status"], "job_id": job_id, "job_file": str(record_path),
                "error": record["error"], "automatic_retry": False,
                "recording_error": record_error,
                "next_action": "Inspect the job and ComfyUI history/queue before deciding whether another submission is necessary. This request was sent at most once."}
    record.update(status="SUBMITTED", prompt_id=prompt_id, updated_at=_now(), submission_response=result)
    try:
        _write_json(record_path, record)
    except (OSError, ValueError) as error:
        return {"ok": False, "status": "SUBMITTED_RECORDING_FAILED", "job_id": job_id,
                "prompt_id": prompt_id, "job_file": str(record_path), "automatic_retry": False,
                "error": {"code": "RECORDING_FAILED", "message": str(error)},
                "next_action": "The prompt was submitted. Preserve prompt_id and inspect history; do not resubmit to repair the local record."}
    return {"ok": True, "status": "SUBMITTED", "job_id": job_id, "prompt_id": prompt_id,
            "job_file": str(record_path), "automatic_retry": False, "node_errors": result.get("node_errors", {})}


def _history(params, context):
    root = _root(context) / "jobs" / "comfyui"
    job_id = params.get("job_id")
    record = None
    if job_id is not None:
        job_id = _identifier(job_id, "job_id")
        directory = root / job_id
        path = directory / "job.json"
        if not path.is_file():
            _fail("JOB_NOT_FOUND", "No local ComfyUI job exists with that job_id.")
        record = json.loads(path.read_text(encoding="utf-8"))
    prompt_id = params.get("prompt_id") or (record or {}).get("prompt_id")
    prompt_id = _identifier(prompt_id, "prompt_id")
    if record is not None and record.get("prompt_id") not in (None, prompt_id):
        _fail("JOB_MISMATCH", "prompt_id does not match the saved job.")
    base = _base_url(params.get("comfy_url", (record or {}).get("comfy_url", DEFAULT_COMFY_URL)))
    if record is not None and record.get("comfy_url") != base:
        _fail("SERVER_MISMATCH", "Use the ComfyUI URL recorded for this job.")
    result = _http_json(base, "GET", "/history/" + quote(prompt_id, safe=""), _timeout(params))
    entry = result.get(prompt_id)
    if entry is not None and not isinstance(entry, dict):
        _fail("INVALID_RESPONSE", "ComfyUI history entry must be an object.")
    execution = (entry or {}).get("status", {})
    if not isinstance(execution, dict):
        _fail("INVALID_RESPONSE", "ComfyUI execution status must be an object.")
    if entry is None:
        status = "PENDING_OR_UNKNOWN"
    elif execution.get("status_str") == "error":
        status = "FAILED"
    elif execution.get("completed") is True and execution.get("status_str") == "success":
        status = "COMPLETED"
    else:
        status = "RECORDED_INCOMPLETE"
    outputs = (entry or {}).get("outputs", {})
    if not isinstance(outputs, dict):
        _fail("INVALID_RESPONSE", "ComfyUI output metadata must be an object.")
    if record is None:
        job_id = "history-" + uuid.uuid4().hex
        directory = root / job_id
        record = {"job_id": job_id, "provider": "comfyui", "comfy_url": base,
                  "prompt_id": prompt_id, "created_at": _now(), "observation_only": True}
    _write_json(directory / "history.json", result)
    record.update(status=status, updated_at=_now(), output_metadata=outputs, execution_status=execution)
    _write_json(directory / "job.json", record)
    return {"ok": True, "status": status, "job_id": job_id, "prompt_id": prompt_id,
            "job_file": str(directory / "job.json"), "history_file": str(directory / "history.json"),
            "execution_status": execution, "output_metadata": outputs, "downloaded_outputs": False}


def _json_safe(value, depth=0):
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if depth >= 8:
        return str(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_safe(v, depth + 1) for v in value]
    if hasattr(value, "is_a") and hasattr(value, "id"):
        return {"step_id": value.id(), "type": value.is_a()}
    return str(value)


def _bounded_integer(params, field, default, maximum):
    value = params.get(field, default)
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
        _fail("INVALID_ARGUMENT", f"{field} must be an integer from 1 to {maximum}.")
    return value


def _ifc_inspect(params):
    path = _local_file(params.get("path"), ".ifc")
    guids = params.get("guids", [])
    if (not isinstance(guids, list) or len(guids) > 100
            or any(not isinstance(guid, str) or not guid or len(guid) > 64 for guid in guids)):
        _fail("INVALID_ARGUMENT", "guids must be an array of at most 100 nonempty GUID strings.")
    max_depth = _bounded_integer(params, "max_depth", 8, 16)
    max_nodes = _bounded_integer(params, "max_nodes", 500, 2000)
    ifc, error = _ifc_dependency()
    if ifc is None:
        return {"ok": False, "status": error["code"], "error": error, "path": str(path)}
    try:
        unit_api = importlib.import_module("ifcopenshell.util.unit")
        element_api = importlib.import_module("ifcopenshell.util.element")
        before = path.stat()
        model = ifc.open(str(path))
        elements = model.by_type("IfcElement")
        counts = {}
        for element in elements:
            key = element.is_a()
            counts[key] = counts.get(key, 0) + 1
        seen = set()
        truncated = False
        spatial_types = {"IfcProject", "IfcSite", "IfcBuilding", "IfcBuildingStorey", "IfcSpace",
                         "IfcFacility", "IfcFacilityPart", "IfcBridge", "IfcBridgePart", "IfcRoad", "IfcRoadPart", "IfcRailway", "IfcRailwayPart", "IfcMarineFacility", "IfcMarinePart"}

        def spatial(entity, depth):
            nonlocal truncated
            entity_id = entity.id()
            if entity_id in seen or len(seen) >= max_nodes:
                truncated = True
                return None
            seen.add(entity_id)
            children = [child for relation in getattr(entity, "IsDecomposedBy", ())
                        for child in relation.RelatedObjects if child.is_a() in spatial_types]
            node = {"step_id": entity_id, "type": entity.is_a(), "guid": getattr(entity, "GlobalId", None),
                    "name": getattr(entity, "Name", None), "contained_element_count": sum(
                        len(rel.RelatedElements) for rel in getattr(entity, "ContainsElements", ())), "children": []}
            if depth >= max_depth and children:
                truncated = True
                node["omitted_children"] = len(children)
            else:
                for child in children:
                    value = spatial(child, depth + 1)
                    if value is not None:
                        node["children"].append(value)
                    else:
                        node["omitted_children"] = node.get("omitted_children", 0) + 1
            return node

        tree = []
        for project in model.by_type("IfcProject"):
            node = spatial(project, 1)
            if node is not None:
                tree.append(node)
        requested = []
        for guid in guids:
            try:
                entity = model.by_guid(guid)
            except RuntimeError:
                entity = None
            if entity is None:
                requested.append({"guid": guid, "found": False})
                continue
            requested.append({"guid": guid, "found": True, "step_id": entity.id(), "type": entity.is_a(),
                              "attributes": _json_safe(entity.get_info(recursive=False)),
                              "property_sets": _json_safe(element_api.get_psets(entity))})
        actual_units = [unit for assignment in model.by_type("IfcUnitAssignment") for unit in assignment.Units]
        units = [_json_safe(unit.get_info(recursive=False)) for unit in actual_units]
        has_length_unit = any(getattr(unit, "UnitType", None) == "LENGTHUNIT" for unit in actual_units)
        scale = unit_api.calculate_unit_scale(model) if has_length_unit else None
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            _fail("SOURCE_CHANGED", "IFC file changed during inspection; results were not accepted.")
        return {"ok": True, "status": "INSPECTED", "read_only": True, "path": str(path),
                "schema": str(model.schema), "ifcopenshell_version": str(getattr(ifc, "version", "unknown")),
                "element_count": len(elements), "element_type_counts": dict(sorted(counts.items())),
                "spatial_tree": tree, "spatial_tree_truncated": truncated, "spatial_nodes_returned": len(seen),
                "units": units, "length_unit_status": "DEFINED" if has_length_unit else "NOT_DEFINED",
                "length_unit_to_meters": scale, "requested_elements": requested}
    except ProviderError:
        raise
    except Exception as error:
        _fail("IFC_INSPECTION_FAILED", "IfcOpenShell could not inspect the supplied IFC file.", reason=str(error), path=str(path))


def call(name, params, context):
    """Dispatch one extension tool and return a JSON-serializable result."""
    try:
        if not isinstance(params, dict):
            _fail("INVALID_ARGUMENT", "Tool parameters must be an object.")
        if name == "archjia_provider_status":
            return _status(params)
        if name == "archjia_comfy_submit":
            return _submit(params, context)
        if name == "archjia_comfy_history":
            return _history(params, context)
        if name == "archjia_ifc_inspect":
            return _ifc_inspect(params)
        _fail("UNKNOWN_TOOL", "Unknown ArchJIA provider tool.", name=name)
    except ProviderError as error:
        return {"ok": False, "status": error.code, "error": {"code": error.code, "message": str(error), **error.details}}
    except (OSError, ValueError, TypeError) as error:
        return {"ok": False, "status": "PROVIDER_ERROR", "error": {"code": "PROVIDER_ERROR", "message": str(error)}}
