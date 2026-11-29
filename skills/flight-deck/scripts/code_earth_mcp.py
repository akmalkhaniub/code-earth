"""
Code Earth MCP Bridge (Model Context Protocol 2026-07-28).
Exposes polyglot dependency blast-radius, Tarjan cycle detection, and file anatomy
as read-only MCP tools with stateless Mcp-Method / Mcp-Name edge header routing.
"""

from __future__ import annotations

import re
import secrets
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from graph_analyzer import analyze_workspace, extract_ast_symbols_and_code

MCP_PROTOCOL_VERSION = "2026-07-28"
_TRACEPARENT_RE = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$", re.IGNORECASE)


def _parse_or_create_traceparent(traceparent: Optional[str] = None) -> Dict[str, Any]:
    span_id = secrets.token_hex(8)
    if isinstance(traceparent, str):
        match = _TRACEPARENT_RE.match(traceparent.strip())
        if match:
            trace_id, parent_span_id, flags = match.groups()
            if trace_id != "0" * 32 and parent_span_id != "0" * 16:
                t_id = trace_id.lower()
                p_id = parent_span_id.lower()
                f_hex = flags.lower()
                return {
                    "trace_id": t_id,
                    "parent_span_id": p_id,
                    "span_id": span_id,
                    "traceparent": f"00-{t_id}-{span_id}-{f_hex}",
                    "propagated": True,
                }
    trace_id = secrets.token_hex(16)
    return {
        "trace_id": trace_id,
        "parent_span_id": None,
        "span_id": span_id,
        "traceparent": f"00-{trace_id}-{span_id}-01",
        "propagated": False,
    }

MCP_TOOLS_MANIFEST = [
    {
        "name": "code_earth_scan_blast_radius",
        "description": "Scans a polyglot workspace (Python, TS/JS, Go, Rust) and computes Tier 0-2 blast radius, fan-in/fan-out instability, and top architectural risk hubs.",
        "annotations": {
            "title": "Scan Polyglot Blast Radius",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace": {"type": "string", "description": "Absolute or relative path to repository root."},
                "modified_files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of modified Tier-0 relative file paths.",
                },
                "max_files": {"type": "integer", "default": 200},
            },
            "required": ["workspace"],
        },
    },
    {
        "name": "code_earth_detect_cycles",
        "description": "Runs Tarjan's O(V+E) strongly connected components algorithm to identify circular dependency cycles across Python, TS/JS, Go, and Rust modules.",
        "annotations": {
            "title": "Detect Circular Dependencies (Tarjan SCC)",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace": {"type": "string", "description": "Repository root path."},
                "max_files": {"type": "integer", "default": 200},
            },
            "required": ["workspace"],
        },
    },
    {
        "name": "code_earth_get_file_anatomy",
        "description": "Extracts AST/structural symbols (functions, classes, structs, traits, interfaces) and line count for a workspace file.",
        "annotations": {
            "title": "Inspect File Symbol Anatomy",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_path": {"type": "string", "description": "Path to source file."},
                "max_code_lines": {"type": "integer", "default": 120},
            },
            "required": ["file_path"],
        },
    },
    {
        "name": "code_earth_suggest_cycle_breakers",
        "description": "Ranks minimum-disruption edges to sever inside each Tarjan SCC cycle and suggests dependency-inversion refactorings.",
        "annotations": {
            "title": "Suggest Minimum Cycle-Breaker Cuts",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace": {"type": "string", "description": "Repository root path."},
                "max_files": {"type": "integer", "default": 200},
            },
            "required": ["workspace"],
        },
    },
]


def get_mcp_manifest() -> Dict[str, Any]:
    """Return the MCP 2026-07-28 server manifest for Code Earth."""
    return {
        "schema_version": MCP_PROTOCOL_VERSION,
        "protocolVersion": MCP_PROTOCOL_VERSION,
        "server": {
            "name": "code-earth-mcp",
            "version": "1.1.0",
            "description": "Polyglot Blast-Radius Topology, Tarjan Cycle Detector & Code Earth Visualizer",
        },
        "capabilities": {
            "tools": {"listChanged": False},
            "statelessHeaderRouting": ["Mcp-Method", "Mcp-Name"],
        },
        "tools": MCP_TOOLS_MANIFEST,
    }


def dispatch_mcp_tool(tool_name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Dispatch a Code Earth MCP tool call."""
    args = arguments or {}

    if tool_name == "code_earth_scan_blast_radius":
        workspace = Path(args.get("workspace", ".")).resolve()
        if not workspace.exists():
            return {"error": f"Workspace not found: {workspace}"}
        modified = {str(p).replace("\\", "/"): {"status": "M"} for p in args.get("modified_files", [])}
        max_files = int(args.get("max_files", 200))
        report = analyze_workspace(workspace, modified_files=modified, max_files=max_files)
        return {
            "repo": report["repo"],
            "tier_map": report["tier_map"],
            "tier_counts": report["analytics"]["tier_counts"],
            "total_files": report["analytics"]["total_files"],
            "total_edges": report["analytics"]["total_edges"],
            "cycle_count": report["analytics"]["cycle_count"],
            "top_hubs": report["analytics"]["top_hubs"],
        }

    if tool_name == "code_earth_detect_cycles":
        workspace = Path(args.get("workspace", ".")).resolve()
        if not workspace.exists():
            return {"error": f"Workspace not found: {workspace}"}
        max_files = int(args.get("max_files", 200))
        report = analyze_workspace(workspace, max_files=max_files)
        cycles = report["analytics"]["cycles"]
        return {
            "repo": report["repo"],
            "cycle_count": len(cycles),
            "cycles": cycles,
            "status": "CYCLES_DETECTED" if cycles else "DAG_CLEAN",
        }

    if tool_name == "code_earth_get_file_anatomy":
        fpath = Path(args.get("file_path", "")).resolve()
        if not fpath.is_file():
            return {"error": f"File not found: {fpath}"}
        max_lines = int(args.get("max_code_lines", 120))
        symbols, code_lines = extract_ast_symbols_and_code(fpath, max_code_lines=max_lines)
        return {
            "file": fpath.name,
            "symbol_count": len(symbols),
            "symbols": symbols,
            "line_count": len(code_lines),
        }

    if tool_name == "code_earth_suggest_cycle_breakers":
        workspace = Path(args.get("workspace", ".")).resolve()
        if not workspace.exists():
            return {"error": f"Workspace not found: {workspace}"}
        max_files = int(args.get("max_files", 200))
        report = analyze_workspace(workspace, max_files=max_files)
        breakers = report["analytics"]["cycle_breakers"]
        return {
            "repo": report["repo"],
            "cycle_count": report["analytics"]["cycle_count"],
            "recommendations": breakers,
            "status": "ACTION_REQUIRED" if breakers else "DAG_CLEAN",
        }

    return {"error": f"Unknown MCP tool: {tool_name}"}


def dispatch_mcp_header_request(
    headers: Dict[str, str],
    arguments: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Route stateless MCP 2026-07-28 requests via Mcp-Method and Mcp-Name headers with W3C OTel traceparent continuity."""
    normalized = {k.lower(): v for k, v in (headers or {}).items()}
    method = normalized.get("mcp-method", "tools/list").strip()
    tool_name = normalized.get("mcp-name", "").strip()
    args = dict(arguments or {})
    meta_in = args.pop("_meta", None) if isinstance(args.get("_meta"), dict) else {}
    incoming_tp = normalized.get("traceparent") or (meta_in.get("traceparent") if isinstance(meta_in, dict) else None)
    otel = _parse_or_create_traceparent(incoming_tp)

    if method == "tools/list":
        res = get_mcp_manifest()
        res["_meta"] = {"otel": otel}
        return res
    if method == "tools/call":
        if not tool_name:
            return {"error": "Missing Mcp-Name header for tools/call", "_meta": {"otel": otel}}
        res = dispatch_mcp_tool(tool_name, args)
        res["_meta"] = {"otel": otel}
        return res
    return {"error": f"Unsupported Mcp-Method: {method}", "_meta": {"otel": otel}}
