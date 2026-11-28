"""
Code Earth MCP Bridge (Model Context Protocol 2026-07-28).
Exposes polyglot dependency blast-radius, Tarjan cycle detection, and file anatomy
as read-only MCP tools with stateless Mcp-Method / Mcp-Name edge header routing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from graph_analyzer import analyze_workspace, extract_ast_symbols_and_code

MCP_PROTOCOL_VERSION = "2026-07-28"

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

    return {"error": f"Unknown MCP tool: {tool_name}"}


def dispatch_mcp_header_request(
    headers: Dict[str, str],
    arguments: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Route stateless MCP 2026-07-28 requests via Mcp-Method and Mcp-Name headers."""
    normalized = {k.lower(): v for k, v in (headers or {}).items()}
    method = normalized.get("mcp-method", "tools/list").strip()
    tool_name = normalized.get("mcp-name", "").strip()

    if method == "tools/list":
        return get_mcp_manifest()
    if method == "tools/call":
        if not tool_name:
            return {"error": "Missing Mcp-Name header for tools/call"}
        return dispatch_mcp_tool(tool_name, arguments or {})
    return {"error": f"Unsupported Mcp-Method: {method}"}
