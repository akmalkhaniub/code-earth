"""
Code Earth - Polyglot Dependency Graph, Tarjan Cycle Detector & Blast-Radius Analyzer.
Supports Python (AST), JavaScript/TypeScript, Go (go.mod + package imports),
and Rust (mod/use crate::) without external third-party dependencies.
"""

from __future__ import annotations

import ast
import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

SKIP_DIRS = {
    ".git",
    ".agents",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    ".gemini",
    "dist",
    "build",
    ".idea",
    "target",
}

SUPPORTED_EXTENSIONS = (
    ".py",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".json",
    ".md",
    ".html",
    ".css",
    ".go",
    ".rs",
    ".sh",
    ".yml",
    ".yaml",
)

_TS_SYMBOL_RE = re.compile(
    r"""(?:export\s+)?(?:async\s+)?(?:function\s+([A-Za-z0-9_$]+)|(?:const|let|var)\s+([A-Za-z0-9_$]+)\s*=\s*(?:async\s*)?\([^)]*\)\s*=>|class\s+([A-Za-z0-9_$]+)|interface\s+([A-Za-z0-9_$]+))"""
)
_GO_FUNC_RE = re.compile(r"^\s*func\s+(?:\([^)]+\)\s*)?([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_GO_TYPE_RE = re.compile(r"^\s*type\s+([A-Za-z_][A-Za-z0-9_]*)\s+(struct|interface)\b")
_GO_MOD_RE = re.compile(r"^\s*module\s+([^\s]+)", re.MULTILINE)
_GO_SINGLE_IMPORT_RE = re.compile(r'^\s*import\s+(?:[A-Za-z_][A-Za-z0-9_]*\s+)?"([^"]+)"')
_GO_BLOCK_IMPORT_RE = re.compile(r"import\s*\(([\s\S]*?)\)", re.MULTILINE)
_GO_QUOTED_STR_RE = re.compile(r'"([^"]+)"')

_RS_FN_RE = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+([A-Za-z_][A-Za-z0-9_]*)")
_RS_TYPE_RE = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(struct|enum|trait)\s+([A-Za-z_][A-Za-z0-9_]*)")
_RS_MOD_RE = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?mod\s+([A-Za-z_][A-Za-z0-9_]*)\s*;")
_RS_USE_RE = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?use\s+(crate|super)::([A-Za-z0-9_:{}*,\s]+);")


def extract_ast_symbols_and_code(
    abs_path: Path, max_code_lines: int = 100
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Extract symbols and raw source lines for Python, JS/TS, Go, and Rust files."""
    symbols: List[Dict[str, Any]] = []
    code_lines: List[Dict[str, Any]] = []

    try:
        raw_content = abs_path.read_text(encoding="utf-8", errors="ignore")
        raw_split = raw_content.splitlines()
        code_lines = [{"num": i + 1, "text": line} for i, line in enumerate(raw_split[:max_code_lines])]
        suffix = abs_path.suffix.lower()

        if suffix == ".py":
            tree = ast.parse(raw_content, filename=str(abs_path))
            for node in ast.iter_child_nodes(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    symbols.append(
                        {
                            "kind": "fn",
                            "name": node.name,
                            "line": getattr(node, "lineno", 0),
                            "args": [a.arg for a in node.args.args],
                        }
                    )
                elif isinstance(node, ast.ClassDef):
                    symbols.append(
                        {
                            "kind": "class",
                            "name": node.name,
                            "line": getattr(node, "lineno", 0),
                            "methods": [
                                sub.name
                                for sub in node.body
                                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef))
                            ],
                        }
                    )
        elif suffix in (".js", ".ts", ".jsx", ".tsx"):
            for i, line in enumerate(raw_split[:max_code_lines]):
                match = _TS_SYMBOL_RE.search(line)
                if match:
                    name = match.group(1) or match.group(2) or match.group(3) or match.group(4)
                    kind = "class" if ("class " in line or "interface " in line) else "fn"
                    symbols.append({"kind": kind, "name": name, "line": i + 1, "args": []})
        elif suffix == ".go":
            for i, line in enumerate(raw_split[:max_code_lines]):
                fn_m = _GO_FUNC_RE.match(line)
                if fn_m:
                    symbols.append({"kind": "fn", "name": fn_m.group(1), "line": i + 1, "args": []})
                    continue
                ty_m = _GO_TYPE_RE.match(line)
                if ty_m:
                    symbols.append({"kind": ty_m.group(2), "name": ty_m.group(1), "line": i + 1})
        elif suffix == ".rs":
            for i, line in enumerate(raw_split[:max_code_lines]):
                fn_m = _RS_FN_RE.match(line)
                if fn_m:
                    symbols.append({"kind": "fn", "name": fn_m.group(1), "line": i + 1, "args": []})
                    continue
                ty_m = _RS_TYPE_RE.match(line)
                if ty_m:
                    symbols.append({"kind": ty_m.group(1), "name": ty_m.group(2), "line": i + 1})
    except Exception:
        pass

    return symbols, code_lines


def _read_go_module_name(repo_root: Path) -> Optional[str]:
    go_mod = repo_root / "go.mod"
    if not go_mod.is_file():
        return None
    try:
        content = go_mod.read_text(encoding="utf-8", errors="ignore")
        match = _GO_MOD_RE.search(content)
        return match.group(1).strip() if match else None
    except Exception:
        return None


def _extract_go_imports(content: str) -> List[str]:
    imports: List[str] = []
    for line in content.splitlines():
        single = _GO_SINGLE_IMPORT_RE.match(line)
        if single:
            imports.append(single.group(1))
    for block in _GO_BLOCK_IMPORT_RE.findall(content):
        for pkg in _GO_QUOTED_STR_RE.findall(block):
            imports.append(pkg)
    return imports


def _resolve_rust_module(base_dir: Path, mod_name: str, known_rel: Set[str], repo_root: Path) -> Optional[str]:
    for cand in (base_dir / f"{mod_name}.rs", base_dir / mod_name / "mod.rs"):
        try:
            rel = str(cand.resolve().relative_to(repo_root)).replace("\\", "/")
            if rel in known_rel:
                return rel
        except Exception:
            continue
    return None


def build_workspace_graph(
    repo_root: Path, max_files: int = 200
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Set[str]], Dict[str, Set[str]]]:
    """Discover supported workspace files and map polyglot import dependencies."""
    repo_root = repo_root.resolve()
    dependencies: Dict[str, Set[str]] = defaultdict(set)
    dependents: Dict[str, Set[str]] = defaultdict(set)
    file_data: Dict[str, Dict[str, Any]] = {}
    known_py_files: Dict[Path, str] = {}
    go_pkg_files: Dict[str, List[str]] = defaultdict(list)

    for root, dirs, files in os.walk(repo_root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for fname in sorted(files):
            abs_p = (Path(root) / fname).resolve()
            rel_str = str(abs_p.relative_to(repo_root)).replace("\\", "/")
            if fname.endswith(SUPPORTED_EXTENSIONS):
                if fname.endswith(".py"):
                    known_py_files[abs_p] = rel_str
                elif fname.endswith(".go") and not fname.endswith("_test.go"):
                    pkg_dir = str(Path(rel_str).parent).replace("\\", "/")
                    go_pkg_files[pkg_dir].append(rel_str)
                file_data[rel_str] = {"abs": abs_p, "name": fname}
            if len(file_data) >= max_files:
                break
        if len(file_data) >= max_files:
            break

    known_rel = set(file_data.keys())
    go_module = _read_go_module_name(repo_root)

    def _add_edge(src: str, tgt: Optional[str]) -> None:
        if tgt and tgt != src and tgt in known_rel:
            dependencies[src].add(tgt)
            dependents[tgt].add(src)

    for rel_str, meta in file_data.items():
        abs_p: Path = meta["abs"]
        if rel_str.endswith(".py"):
            try:
                tree = ast.parse(abs_p.read_text(encoding="utf-8", errors="ignore"), filename=str(abs_p))
                for node in ast.walk(tree):
                    target_cand = None
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            m_path = alias.name.replace(".", "/")
                            for cand in (repo_root / f"{m_path}.py", repo_root / m_path / "__init__.py"):
                                if cand.resolve() in known_py_files:
                                    target_cand = known_py_files[cand.resolve()]
                                    break
                            _add_edge(rel_str, target_cand)
                    elif isinstance(node, ast.ImportFrom):
                        mod = node.module or ""
                        if node.level > 0:
                            cdir = abs_p.parent
                            for _ in range(node.level - 1):
                                cdir = cdir.parent
                            t_base = cdir / mod.replace(".", "/") if mod else cdir
                            for cand in (t_base.with_suffix(".py"), t_base / "__init__.py"):
                                if cand.resolve() in known_py_files:
                                    target_cand = known_py_files[cand.resolve()]
                                    break
                        else:
                            m_path = mod.replace(".", "/")
                            for cand in (repo_root / f"{m_path}.py", repo_root / m_path / "__init__.py"):
                                if cand.resolve() in known_py_files:
                                    target_cand = known_py_files[cand.resolve()]
                                    break
                        _add_edge(rel_str, target_cand)
            except Exception:
                pass

        elif rel_str.endswith((".js", ".ts", ".jsx", ".tsx")):
            try:
                content = abs_p.read_text(encoding="utf-8", errors="ignore")
                for line in content.splitlines():
                    match = re.search(r"""(?:import|require)\s*(?:[^'"]*from\s*)?\(?['"](\.[^'"]+)['"]""", line)
                    if match:
                        imp_sub = match.group(1)
                        resolved_dir = abs_p.parent
                        for cand_ext in ("", ".ts", ".tsx", ".js", ".jsx", "/index.ts", "/index.js"):
                            cand = (resolved_dir / (imp_sub + cand_ext)).resolve()
                            if cand.is_file():
                                try:
                                    target_cand = str(cand.relative_to(repo_root)).replace("\\", "/")
                                    _add_edge(rel_str, target_cand)
                                    break
                                except Exception:
                                    pass
            except Exception:
                pass

        elif rel_str.endswith(".go") and go_module:
            try:
                content = abs_p.read_text(encoding="utf-8", errors="ignore")
                for imp in _extract_go_imports(content):
                    if imp == go_module:
                        for tgt in go_pkg_files.get(".", []):
                            _add_edge(rel_str, tgt)
                    elif imp.startswith(go_module + "/"):
                        sub_pkg = imp[len(go_module) + 1 :]
                        for tgt in go_pkg_files.get(sub_pkg, []):
                            _add_edge(rel_str, tgt)
            except Exception:
                pass

        elif rel_str.endswith(".rs"):
            try:
                content = abs_p.read_text(encoding="utf-8", errors="ignore")
                crate_src = repo_root / "src" if (repo_root / "src").is_dir() else repo_root
                for line in content.splitlines():
                    mod_m = _RS_MOD_RE.match(line)
                    if mod_m:
                        _add_edge(rel_str, _resolve_rust_module(abs_p.parent, mod_m.group(1), known_rel, repo_root))
                        continue
                    use_m = _RS_USE_RE.match(line)
                    if use_m:
                        scope, path_expr = use_m.group(1), use_m.group(2)
                        first_seg = path_expr.split("::")[0].strip("{}* ")
                        base_dir = crate_src if scope == "crate" else abs_p.parent.parent
                        if first_seg:
                            _add_edge(rel_str, _resolve_rust_module(base_dir, first_seg, known_rel, repo_root))
            except Exception:
                pass

    return file_data, dependencies, dependents


def compute_blast_tiers(
    modified_files: Dict[str, Any],
    dependents: Dict[str, Set[str]],
    file_events: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, int]:
    """Compute blast-radius tiers: 0=Epicenter, 1=Direct Ripple, 2=Transitive, 3=Inspected."""
    tier_map: Dict[str, int] = {}
    tier_0: Set[str] = set(modified_files.keys())
    for f, evs in file_events.items():
        if any(e.get("type") == "edit" for e in evs):
            tier_0.add(f)

    for f in sorted(tier_0):
        tier_map[f] = 0

    tier_1: Set[str] = set()
    for f in sorted(tier_0):
        for dep in sorted(dependents.get(f, ())):
            if dep not in tier_map:
                tier_1.add(dep)
                tier_map[dep] = 1

    for f in sorted(tier_1):
        for dep in sorted(dependents.get(f, ())):
            if dep not in tier_map:
                tier_map[dep] = 2

    for f in sorted(file_events):
        if f not in tier_map:
            tier_map[f] = 3

    return tier_map


def detect_circular_dependencies(
    nodes: Iterable[str], dependencies: Dict[str, Set[str]]
) -> List[List[str]]:
    """Detect circular dependency cycles in O(V + E) using Tarjan's SCC algorithm."""
    index = 0
    indices: Dict[str, int] = {}
    lowlink: Dict[str, int] = {}
    stack: List[str] = []
    on_stack: Set[str] = set()
    cycles: List[List[str]] = []

    sorted_nodes = sorted(set(nodes))

    def strongconnect(node: str) -> None:
        nonlocal index
        indices[node] = index
        lowlink[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)

        for neighbor in sorted(dependencies.get(node, ())):
            if neighbor not in indices:
                strongconnect(neighbor)
                lowlink[node] = min(lowlink[node], lowlink[neighbor])
            elif neighbor in on_stack:
                lowlink[node] = min(lowlink[node], indices[neighbor])

        if lowlink[node] == indices[node]:
            scc: List[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                scc.append(w)
                if w == node:
                    break
            if len(scc) > 1 or node in dependencies.get(node, ()):
                cycles.append(sorted(scc))

    for n in sorted_nodes:
        if n not in indices:
            strongconnect(n)

    return sorted(cycles, key=lambda c: (len(c), c[0]))


def suggest_cycle_breakers(
    cycles: List[List[str]],
    dependencies: Dict[str, Set[str]],
    dependents: Dict[str, Set[str]],
) -> List[Dict[str, Any]]:
    """
    Propose minimum-disruption dependency cuts to break each Tarjan SCC cycle.
    Ranks internal directed edges (u -> v) by lowest target fan-in so decoupling
    a single boundary interface resolves the circular dependency with minimal ripple.
    """
    recommendations: List[Dict[str, Any]] = []
    for idx, scc in enumerate(cycles, start=1):
        scc_set = set(scc)
        candidate_edges: List[Tuple[int, int, str, str]] = []
        for u in sorted(scc_set):
            for v in sorted(dependencies.get(u, ())):
                if v in scc_set:
                    target_fan_in = len(dependents.get(v, ()))
                    source_fan_out = len(dependencies.get(u, ()))
                    candidate_edges.append((target_fan_in, -source_fan_out, u, v))

        if not candidate_edges:
            continue

        candidate_edges.sort()
        best_fan_in, _, best_u, best_v = candidate_edges[0]
        strategy = (
            "self_import_cleanup"
            if best_u == best_v
            else ("extract_shared_protocol" if best_fan_in > 1 else "invert_dependency_interface")
        )
        recommendations.append(
            {
                "cycle_id": f"SCC-{idx:02d}",
                "scc_size": len(scc),
                "cycle_nodes": scc,
                "cut_edge": {"from": best_u, "to": best_v},
                "target_fan_in": best_fan_in,
                "strategy": strategy,
                "rationale": (
                    f"Breaking '{best_u} -> {best_v}' affects the lowest target fan-in ({best_fan_in}) "
                    f"inside {len(scc)}-node SCC; extract a thin interface/types module or invert control."
                ),
            }
        )
    return recommendations


def compute_architecture_metrics(
    file_data: Dict[str, Dict[str, Any]],
    dependencies: Dict[str, Set[str]],
    dependents: Dict[str, Set[str]],
    tier_map: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """Compute fan-in, fan-out, Martin instability, Tarjan cycles, and risk hubs."""
    tier_map = tier_map or {}
    all_files = sorted(file_data.keys())
    cycles = detect_circular_dependencies(all_files, dependencies)
    cycle_members = {member for scc in cycles for member in scc}

    per_file: Dict[str, Dict[str, Any]] = {}
    total_edges = 0
    for fpath in all_files:
        fan_out = len(dependencies.get(fpath, ()))
        fan_in = len(dependents.get(fpath, ()))
        total_edges += fan_out
        denom = fan_in + fan_out
        instability = round(fan_out / denom, 4) if denom > 0 else 0.0
        tier = tier_map.get(fpath)
        in_cycle = fpath in cycle_members
        tier_weight = {0: 3.0, 1: 2.0, 2: 1.0, 3: 0.5}.get(tier, 0.0)
        risk_score = round((fan_in * 1.5) + tier_weight + (2.5 if in_cycle else 0.0), 2)
        per_file[fpath] = {
            "fan_in": fan_in,
            "fan_out": fan_out,
            "instability": instability,
            "blast_tier": tier,
            "in_cycle": in_cycle,
            "risk_score": risk_score,
        }

    top_hubs = [
        {"file": f, **m}
        for f, m in sorted(per_file.items(), key=lambda kv: (-kv[1]["risk_score"], -kv[1]["fan_in"], kv[0]))[:10]
    ]

    tier_counts = {
        "tier_0_epicenter": sum(1 for v in tier_map.values() if v == 0),
        "tier_1_direct_ripple": sum(1 for v in tier_map.values() if v == 1),
        "tier_2_transitive": sum(1 for v in tier_map.values() if v == 2),
        "tier_3_inspected": sum(1 for v in tier_map.values() if v == 3),
    }

    cycle_breakers = suggest_cycle_breakers(cycles, dependencies, dependents)

    return {
        "total_files": len(all_files),
        "total_edges": total_edges,
        "cycle_count": len(cycles),
        "cycles": cycles,
        "cycle_breakers": cycle_breakers,
        "tier_counts": tier_counts,
        "top_hubs": top_hubs,
        "files": per_file,
    }


def analyze_workspace(
    repo_root: Path,
    modified_files: Optional[Dict[str, Any]] = None,
    file_events: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    max_files: int = 200,
) -> Dict[str, Any]:
    """Run full polyglot dependency, blast-radius, and cycle analysis on a workspace."""
    root = Path(repo_root).resolve()
    file_data, dependencies, dependents = build_workspace_graph(root, max_files=max_files)
    tier_map = compute_blast_tiers(modified_files or {}, dependents, file_events or {})
    metrics = compute_architecture_metrics(file_data, dependencies, dependents, tier_map=tier_map)
    return {
        "workspace": str(root),
        "repo": root.name,
        "tier_map": tier_map,
        "dependencies": {k: sorted(v) for k, v in sorted(dependencies.items()) if v},
        "dependents": {k: sorted(v) for k, v in sorted(dependents.items()) if v},
        "analytics": metrics,
    }
