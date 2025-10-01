#!/usr/bin/env python3
"""
Home Assistant one-file estate export (states + config + registries + services + events
+ integrations (config entries) + automations (runtime + resolved YAML definitions))

Requires:
  pip install requests websocket-client

Notes:
- Automations' full definitions are fetched via undocumented-but-stable endpoints the HA UI uses.
- Integrations (Config Entries) are fetched via WebSocket API (documented family of commands).
"""

import json
import time
from typing import Any, Dict, List, Optional
import requests
import os

# Load configuration from secrets.json
def load_secrets():
    """Load configuration from secrets.json file."""
    try:
        with open("secrets.json", "r") as f:
            secrets = json.load(f)
        
        # Handle both old format (direct token) and new format (nested structure)
        if "home_assistant" in secrets:
            return secrets["home_assistant"]
        elif "token" in secrets:
            # Old format - just token, use default base URL
            return {
                "base_url": "http://homeassistant.local:8123",
                "token": secrets["token"]
            }
        else:
            print("Error: secrets.json must contain either 'home_assistant' object or 'token' field.")
            exit(1)
    except FileNotFoundError:
        print("Error: secrets.json not found. Please copy secrets.json.template to secrets.json and configure it.")
        print("You can create it by running: cp secrets.json.template secrets.json")
        exit(1)
    except json.JSONDecodeError:
        print("Error: Invalid JSON in secrets.json file.")
        exit(1)

# Load configuration
config_data = load_secrets()
BASE = config_data["base_url"]
TOKEN = config_data["token"]

H = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
S = requests.Session()
S.headers.update(H)
S.timeout = 60

def jget(path: str) -> Any:
    """GET JSON from REST path (raises for HTTP errors)."""
    r = S.get(f"{BASE}{path}")
    r.raise_for_status()
    return r.json()

def safe_jget(path: str, default: Any) -> Any:
    try:
        return jget(path)
    except Exception as e:
        return {"_error": str(e), "_path": path, "_default": default}

# --- WebSocket helper (for config entries / fallbacks) ---
# Uses websocket-client (sync)
from websocket import create_connection

def ws_call_many(commands: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Open a WS to /api/websocket, auth, send commands, return results in order."""
    url = BASE.replace("http", "ws") + "/api/websocket"
    ws = create_connection(url, timeout=30)
    try:
        # auth_required
        _hello = json.loads(ws.recv())
        # auth
        ws.send(json.dumps({"type": "auth", "access_token": TOKEN}))
        _auth_ok = json.loads(ws.recv())
        # issue commands
        results = []
        next_id = 1
        pending = {}
        for cmd in commands:
            cmd = dict(cmd)  # copy
            cmd["id"] = next_id
            pending[next_id] = cmd["type"]
            ws.send(json.dumps(cmd))
            next_id += 1

        # collect as many results as commands
        while len(results) < len(commands):
            msg = json.loads(ws.recv())
            # We only care about "result" and "event" is not expected for our calls
            if msg.get("type") == "result" and "id" in msg:
                results.append(msg)
            # coalesce; sleep a touch to avoid busy-loop
            else:
                time.sleep(0.01)
        return results
    finally:
        ws.close()

def ws_simple(type_name: str, **kwargs) -> Any:
    """Send a single command and return 'result' or a small error wrapper."""
    msgs = ws_call_many([{"type": type_name, **kwargs}])
    m = msgs[0]
    if m.get("success"):
        return m.get("result")
    return {"_error": m.get("error"), "_type": type_name, "_kwargs": kwargs}

# --- Core data via REST ---
api_info   = safe_jget("/api", {})
config     = safe_jget("/api/config", {})
states     = safe_jget("/api/states", [])
services   = safe_jget("/api/services", [])
events     = safe_jget("/api/events", [])

# Try registries via REST first (supported on most modern cores). If that fails, fall back to WS.
def registry(path: str, ws_type: str) -> Any:
    r = safe_jget(path, None)
    if isinstance(r, dict) and r.get("_error"):  # REST not available, try WS
        return ws_simple(ws_type)
    return r

areas    = registry("/api/config/area_registry/list",   "config/area_registry/list")
devices  = registry("/api/config/device_registry/list", "config/device_registry/list")
entities = registry("/api/config/entity_registry/list", "config/entity_registry/list")

# --- Integrations (Config Entries) over WebSocket ---
# Returns list of config entries, each with domain/title/entry_id/state/options/unique_id/source, etc.
config_entries = ws_simple("config_entries/get")

# --- Automations ---
# 1) runtime automation entities (from /api/states) already included in `states`.
# 2) resolved YAML definitions via the same REST endpoint the HA UI uses:
#    GET /api/config/automation/config/<id>
#    <id> is normally in states attributes as attributes["id"] for automation.* entities.
def collect_automation_defs(states_list: List[Dict[str, Any]]) -> Dict[str, Any]:
    out = {}
    for st in states_list:
        try:
            eid = st.get("entity_id", "")
            if not eid.startswith("automation."):
                continue
            attrs = st.get("attributes", {})
            aid = attrs.get("id")
            if not aid:
                # Some older or unusual entries might lack 'id'; skip gracefully.
                continue
            path = f"/api/config/automation/config/{aid}"
            # Prefer GET (works for reading the resolved YAML JSON payload).
            try:
                blob = jget(path)
            except Exception as e:
                blob = {"_error": str(e), "_path": path}
            out[eid] = blob
        except Exception as e:
            out[eid] = {"_error": f"collector: {e}"}
    return out

automation_definitions = collect_automation_defs(states if isinstance(states, list) else [])

# --- Optional: shallow map of "which integration created which entity"
# entity_registry entries include a 'platform' (the integration's domain).
# We'll build a dict entity_id -> platform for convenience.
platform_by_entity = {}
try:
    if isinstance(entities, list):
        for e in entities:
            ent_id = e.get("entity_id")
            platform = e.get("platform")
            if ent_id and platform:
                platform_by_entity[ent_id] = platform
except Exception:
    pass

estate: Dict[str, Any] = {
    "meta": {
        "source": "Home Assistant APIs (REST + WebSocket)",
        "base": BASE,
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "ha_version": api_info.get("version") if isinstance(api_info, dict) else None,
    },
    "config": config,
    "states": states,
    "services": services,
    "events": events,
    "registries": {
        "areas": areas,
        "devices": devices,
        "entities": entities,
        "entity_platform_by_entity_id": platform_by_entity,
    },
    "integrations": {
        "config_entries": config_entries
    },
    "automations": {
        "definitions": automation_definitions  # keyed by automation.<slug>
    },
}

with open("home_assistant_estate.json", "w", encoding="utf-8") as f:
    json.dump(estate, f, ensure_ascii=False, indent=2)

print("Wrote home_assistant_estate.json")
