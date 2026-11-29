"""Tests for Code Earth polyglot graph analyzer, Tarjan SCC cycles, CLI JSON export, and MCP 2026-07-28 bridge."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from code_earth_mcp import dispatch_mcp_header_request
from graph_analyzer import (
    analyze_workspace,
    build_workspace_graph,
    compute_architecture_metrics,
    detect_circular_dependencies,
    extract_ast_symbols_and_code,
)


def test_polyglot_python_ts_go_rust_symbol_and_dependency_resolution(tmp_path: Path):
    # Python cycle: a.py <-> b.py
    (tmp_path / "a.py").write_text("import b\ndef alpha():\n    return 1\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("from a import alpha\nclass Beta:\n    def run(self):\n        return alpha()\n", encoding="utf-8")

    # TypeScript edge: ui.ts -> api.ts
    (tmp_path / "api.ts").write_text("export interface User { id: string; }\nexport const fetchUser = () => ({ id: '1' });\n", encoding="utf-8")
    (tmp_path / "ui.ts").write_text("import { fetchUser } from './api';\nexport function render() { return fetchUser(); }\n", encoding="utf-8")

    # Go module + local package import: cmd/main.go -> pkg/store/store.go
    (tmp_path / "go.mod").write_text("module github.com/example/earth\n\ngo 1.22\n", encoding="utf-8")
    (tmp_path / "pkg" / "store").mkdir(parents=True)
    (tmp_path / "pkg" / "store" / "store.go").write_text("package store\ntype Engine struct{}\nfunc Open() {}\n", encoding="utf-8")
    (tmp_path / "cmd").mkdir(parents=True)
    (tmp_path / "cmd" / "main.go").write_text(
        'package main\nimport (\n    "fmt"\n    "github.com/example/earth/pkg/store"\n)\nfunc main() { fmt.Println(store.Open) }\n',
        encoding="utf-8",
    )

    # Rust crate: src/main.rs -> src/router.rs
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "router.rs").write_text("pub struct Router {}\npub fn route() {}\n", encoding="utf-8")
    (tmp_path / "src" / "main.rs").write_text("mod router;\nuse crate::router::route;\nfn main() { route(); }\n", encoding="utf-8")

    file_data, deps, dependents = build_workspace_graph(tmp_path)

    assert "b.py" in deps["a.py"]
    assert "a.py" in deps["b.py"]
    assert "api.ts" in deps["ui.ts"]
    assert "pkg/store/store.go" in deps["cmd/main.go"]
    assert "src/router.rs" in deps["src/main.rs"]
    assert "ui.ts" in dependents["api.ts"]

    go_syms, _ = extract_ast_symbols_and_code(tmp_path / "pkg" / "store" / "store.go")
    assert {s["name"] for s in go_syms} >= {"Engine", "Open"}

    rs_syms, _ = extract_ast_symbols_and_code(tmp_path / "src" / "router.rs")
    assert {s["name"] for s in rs_syms} >= {"Router", "route"}


def test_tarjan_scc_cycle_detection_and_blast_metrics(tmp_path: Path):
    (tmp_path / "core.py").write_text("import worker\n", encoding="utf-8")
    (tmp_path / "worker.py").write_text("import core\n", encoding="utf-8")
    (tmp_path / "api.py").write_text("import core\n", encoding="utf-8")

    report = analyze_workspace(tmp_path, modified_files={"core.py": {"status": "M"}})
    analytics = report["analytics"]

    assert analytics["cycle_count"] == 1
    assert analytics["cycles"] == [["core.py", "worker.py"]]
    assert report["tier_map"]["core.py"] == 0
    assert report["tier_map"]["worker.py"] == 1
    assert report["tier_map"]["api.py"] == 1
    assert analytics["files"]["core.py"]["in_cycle"] is True
    assert analytics["files"]["api.py"]["instability"] == 1.0


def test_flight_deck_engine_cli_json_only_and_html(tmp_path: Path):
    (tmp_path / "mod_a.py").write_text("def hello():\n    return 'hi'\n", encoding="utf-8")
    (tmp_path / "mod_b.py").write_text("from mod_a import hello\n", encoding="utf-8")

    script_path = Path(__file__).resolve().parents[1] / "skills" / "flight-deck" / "scripts" / "flight_deck_engine.py"
    json_out = tmp_path / "out" / "blast.json"
    html_out = tmp_path / "out" / "deck.html"

    res_json = subprocess.run(
        [sys.executable, str(script_path), "--workspace", str(tmp_path), "--json-only", "--output", str(json_out)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert res_json.returncode == 0
    parsed = json.loads(json_out.read_text(encoding="utf-8"))
    assert parsed["repo"] == tmp_path.name
    assert parsed["dependencies"]["mod_b.py"] == ["mod_a.py"]
    assert parsed["analytics"]["cycle_count"] == 0

    res_html = subprocess.run(
        [sys.executable, str(script_path), "--workspace", str(tmp_path), "--output", str(html_out)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert res_html.returncode == 0
    html_content = html_out.read_text(encoding="utf-8")
    assert "Code Earth - Multi-Perspective Visualizer" in html_content
    assert '"analytics"' in html_content


def test_mcp_2026_header_dispatch_for_code_earth(tmp_path: Path):
    (tmp_path / "x.py").write_text("import y\n", encoding="utf-8")
    (tmp_path / "y.py").write_text("import x\ndef ping():\n    return True\n", encoding="utf-8")

    manifest = dispatch_mcp_header_request({"Mcp-Method": "tools/list"})
    assert manifest["protocolVersion"] == "2026-07-28"
    assert len(manifest["tools"]) == 4
    assert all(t["annotations"]["readOnlyHint"] is True for t in manifest["tools"])

    incoming_trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    parent_span_id = "00f067aa0ba902b7"
    cycles = dispatch_mcp_header_request(
        {
            "Mcp-Method": "tools/call",
            "Mcp-Name": "code_earth_detect_cycles",
            "traceparent": f"00-{incoming_trace_id}-{parent_span_id}-01",
        },
        arguments={"workspace": str(tmp_path)},
    )
    assert cycles["status"] == "CYCLES_DETECTED"
    assert cycles["cycles"] == [["x.py", "y.py"]]
    assert cycles["_meta"]["otel"]["trace_id"] == incoming_trace_id
    assert cycles["_meta"]["otel"]["parent_span_id"] == parent_span_id
    assert cycles["_meta"]["otel"]["span_id"] != parent_span_id
    assert cycles["_meta"]["otel"]["propagated"] is True

    breakers = dispatch_mcp_header_request(
        {"Mcp-Method": "tools/call", "Mcp-Name": "code_earth_suggest_cycle_breakers"},
        arguments={"workspace": str(tmp_path)},
    )
    assert breakers["status"] == "ACTION_REQUIRED"
    assert breakers["cycle_count"] == 1
    assert breakers["recommendations"][0]["cut_edge"]["from"] in {"x.py", "y.py"}
    assert breakers["recommendations"][0]["strategy"] in {
        "invert_dependency_interface",
        "extract_shared_protocol",
        "self_import_cleanup",
    }

    blast = dispatch_mcp_header_request(
        {"Mcp-Method": "tools/call", "Mcp-Name": "code_earth_scan_blast_radius"},
        arguments={"workspace": str(tmp_path), "modified_files": ["x.py"]},
    )
    assert blast["tier_counts"]["tier_0_epicenter"] == 1
    assert blast["tier_counts"]["tier_1_direct_ripple"] == 1

    anatomy = dispatch_mcp_header_request(
        {"Mcp-Method": "tools/call", "Mcp-Name": "code_earth_get_file_anatomy"},
        arguments={"file_path": str(tmp_path / "y.py")},
    )
    assert anatomy["symbol_count"] == 1
    assert anatomy["symbols"][0]["name"] == "ping"


def test_cycle_breaker_prefers_lowest_target_fan_in(tmp_path: Path):
    # hub.py is imported by a.py, b.py, and leaf.py (fan-in=3); b.py has fan-in=1
    (tmp_path / "hub.py").write_text("import b\n", encoding="utf-8")
    (tmp_path / "a.py").write_text("import hub\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("import hub\n", encoding="utf-8")
    (tmp_path / "leaf.py").write_text("import hub\n", encoding="utf-8")

    report = analyze_workspace(tmp_path)
    breakers = report["analytics"]["cycle_breakers"]
    assert len(breakers) == 1
    assert breakers[0]["cut_edge"] == {"from": "hub.py", "to": "b.py"}
    assert breakers[0]["target_fan_in"] == 1
