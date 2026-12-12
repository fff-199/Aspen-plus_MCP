"""Unified Rich CLI (Core 3) for terminal agents, CI/CD gates, and batch pipelines."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from rich.console import Console
from rich.table import Table
import typer

from .sdk import AspenAuto

app = typer.Typer(
    name="aspen-cli",
    help="Multi-core Aspen Plus V14 Agent Automation CLI (knowledge, thermo, preflight, diagnostics).",
    no_args_is_help=True,
)
console = Console()


def _emit_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


@app.command()
def health(
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output"),
) -> None:
    """Check readiness of KB, recon catalogs, Help FTS5 DB, LocalDB/APED, and pure-ASCII staging."""
    res = AspenAuto().health()
    if as_json:
        _emit_json(res)
        return
    table = Table(title=f"aspen-auto Environment Health ({res['status']})")
    table.add_column("Check", style="cyan")
    table.add_column("Value", style="green")
    for k, v in res["checks"].items():
        table.add_row(k, str(v))
    console.print(table)


@app.command()
def components(
    names: list[str] = typer.Argument(..., help="Component names, formulas, or CAS numbers"),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output"),
) -> None:
    """Resolve components in LocalDB (APV140/APESV140/NISTV140) and validate <=8-char CIDs."""
    res = AspenAuto().lookup_components(names)
    if as_json:
        _emit_json(res)
        return
    table = Table(title=f"Component Lookup ({res['found_count']}/{res['count']} found)")
    table.add_column("Query")
    table.add_column("Found")
    table.add_column("CID (<=8)")
    table.add_column("Databank Name")
    table.add_column("Primary DB")
    table.add_column("Warnings")
    for c in res["components"]:
        table.add_row(
            c["query"],
            "YES" if c["found"] else "NO",
            c.get("suggested_cid", ""),
            str(c.get("databank_name", "")),
            str(c.get("primary_db", "")),
            "; ".join(c.get("warnings", [])),
        )
    console.print(table)


@app.command()
def schema(
    block: Optional[str] = typer.Option(None, "--block", "-b", help="Block name filter, e.g. RADFRAC, RCSTR"),
    query: Optional[str] = typer.Option(None, "--query", "-q", help="Variable name substring"),
    limit: int = typer.Option(30, "--limit", "-n"),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output"),
) -> None:
    """Search the 9,832-variable Engine\\Dat schema dictionary."""
    res = AspenAuto().lookup_schema(block=block, query=query, limit=limit)
    if as_json:
        _emit_json(res)
        return
    table = Table(title=f"Schema Variables ({res['returned_variables']} shown)")
    table.add_column("Target", style="cyan")
    table.add_column("Variable", style="bold")
    table.add_column("Type")
    for v in res["variables"]:
        table.add_row(str(v["target"]), str(v["name"]), str(v["type"]))
    console.print(table)


@app.command()
def block(
    block_type: Optional[str] = typer.Option(None, "--type", "-t", help="Block type, e.g. RADFRAC, FLUIDBED"),
    status: Optional[str] = typer.Option(None, "--status", help="VERIFIED / HARVESTED / EXAMPLE_SNIPPET / XML_SCHEMA_ONLY"),
    query: Optional[str] = typer.Option(None, "--query", "-q"),
    limit: int = typer.Option(20, "--limit", "-n"),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output"),
) -> None:
    """Inspect 74 Aspen Plus block recipes, coverage status, and verified .inp snippets."""
    res = AspenAuto().get_block_recipe(block_type=block_type, status=status, query=query, limit=limit)
    if as_json:
        _emit_json(res)
        return
    for b in res["blocks"]:
        console.print(f"[bold cyan]{b['blockType']}[/bold cyan]  [{b['status']}]  examples={b.get('exampleInstancesCount', 0)}")
        if b.get("verified_snippet"):
            console.print(b["verified_snippet"], style="green")


@app.command()
def kop(
    model: Optional[str] = typer.Option(None, "--model", "-m", help="Property model name, e.g. PITZER, BK10"),
    query: Optional[str] = typer.Option(None, "--query", "-q"),
    limit: int = typer.Option(15, "--limit", "-n"),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output"),
) -> None:
    """Query the 129-model KOP option-code semantic dictionary."""
    res = AspenAuto().lookup_kop(model=model, query=query, limit=limit)
    if as_json:
        _emit_json(res)
        return
    console.print_json(json.dumps(res, ensure_ascii=False))


@app.command("help-search")
def help_search(
    query: str = typer.Argument(..., help="FTS5 search query over 9,740 V14 Help topics"),
    subsystem: Optional[str] = typer.Option(None, "--subsystem", "-s"),
    examples: bool = typer.Option(False, "--examples", help="Search 127 example PDFs instead"),
    limit: int = typer.Option(10, "--limit", "-n"),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output"),
) -> None:
    """Search local extracted Aspen Plus V14 official Help FTS5 corpus."""
    res = AspenAuto().search_help(query=query, subsystem=subsystem, limit=limit, examples_only=examples)
    if as_json:
        _emit_json(res)
        return
    for i, r in enumerate(res["results"], 1):
        title = r.get("title") or r.get("pdf_name") or r.get("rel_path")
        console.print(f"{i}. [bold cyan]{title}[/bold cyan] ({r.get('subsystem', 'pdf')}) -> {r.get('md_path', r.get('pdf_path', ''))}")
        if r.get("snippet"):
            console.print(f"   {r['snippet']}")


@app.command("dead-ends")
def dead_ends(
    target: str = typer.Argument(..., help="File path (.inp/.py/.md) or raw text to screen"),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output"),
) -> None:
    """Screen a plan, script, or .inp file against all 12 confirmed Aspen V14 dead ends & traps."""
    p = Path(target)
    text = p.read_text(encoding="utf-8", errors="ignore") if p.exists() and p.is_file() else target
    rep = AspenAuto().check_dead_ends(text)
    if as_json:
        _emit_json(rep.model_dump(mode="json"))
    else:
        if rep.clean:
            console.print("[bold green]PASS:[/bold green] No confirmed dead ends detected.")
        else:
            for h in rep.hits:
                console.print(f"[bold red]DEAD-END #{h.id} ({h.name})[/bold red]: {h.why_dead}")
                console.print(f"  -> Alternative: {h.recommended_alternative}")
        for rem in rep.iron_rule_reminders:
            console.print(f"[yellow]Reminder:[/yellow] {rem}")
    raise typer.Exit(code=0 if rep.clean else 2)


@app.command("thermo-select")
def thermo_select(
    comps: list[str] = typer.Argument(..., help="Component list, e.g. THF H2O"),
    temp_c: float = typer.Option(80.0, "--temp-c"),
    temp_max_c: Optional[float] = typer.Option(None, "--temp-max-c"),
    pres_bar: float = typer.Option(1.013, "--pres-bar"),
    process: str = typer.Option("general", "--process"),
    phases: str = typer.Option("AUTO", "--phases"),
    top_n: int = typer.Option(5, "--top-n"),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output"),
) -> None:
    """Recommend top Aspen Plus property methods with SQL BIP coverage & starter .inp."""
    res = AspenAuto().select_property_method(
        comps,
        temp_c=temp_c,
        temp_max_c=temp_max_c,
        pres_bar=pres_bar,
        process=process,
        phases=phases,
        top_n=top_n,
    )
    if as_json:
        _emit_json(res)
        return
    table = Table(title=f"Property Method Recommendations ({', '.join(comps)})")
    table.add_column("Rank")
    table.add_column("OptionSet", style="bold cyan")
    table.add_column("Score")
    table.add_column("BIP Coverage")
    table.add_column("Warnings")
    for m in res["recommended_methods"]:
        table.add_row(
            str(m["rank"]),
            str(m["option_set"]),
            str(m["score"]),
            f"{m.get('primary_param') or '-'} {m.get('bip_coverage')}",
            "; ".join(m.get("warnings", [])[:2]),
        )
    console.print(table)


@app.command("thermo-explain")
def thermo_explain(
    opset: str = typer.Argument(..., help="OptionSet name, e.g. NRTL-HOC, ELECNRTL"),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output"),
) -> None:
    """Inspect 4-layer architecture of any of the 161 Aspen Plus OptionSets."""
    res = AspenAuto().explain_property_method(opset)
    if as_json:
        _emit_json(res)
        return
    console.print(res["raw_summary_text"])


@app.command()
def preflight(
    file: Path = typer.Argument(..., help="Path to .inp or .bkp model file"),
    modules: str = typer.Option("auto", "--modules", help="auto | all | comma list of syntax,prop,elec,reactor,solids"),
    phases: str = typer.Option("AUTO", "--phases"),
    emit_patch: bool = typer.Option(True, "--emit-patch/--no-emit-patch"),
    apply_patch: Optional[Path] = typer.Option(None, "--apply-patch", help="Write patched .inp to this path"),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output"),
    no_strict: bool = typer.Option(False, "--no-strict", help="Always exit 0"),
) -> None:
    """Run unified Step 5.5 preflight guardrail (syntax + prop + elec + reactor + solids) & auto-patcher."""
    rep = AspenAuto().preflight_file(
        file,
        modules=modules,
        phases=phases,
        emit_patch=emit_patch,
        apply_patch_to=apply_patch,
    )
    if as_json:
        _emit_json(rep.model_dump(mode="json"))
    else:
        color = {"PASS": "green", "INFO": "cyan", "WARN": "yellow", "CRITICAL": "red"}[rep.overall_status.value]
        console.print(
            f"[bold {color}]Preflight {rep.overall_status.value}[/bold {color}] "
            f"| file={Path(rep.file).name} | modules={','.join(rep.modules_run)} "
            f"| CRITICAL={rep.severity_counts.get('CRITICAL', 0)} "
            f"WARN={rep.severity_counts.get('WARN', 0)} INFO={rep.severity_counts.get('INFO', 0)} ({rep.elapsed_sec}s)"
        )
        for i, f in enumerate(rep.findings, 1):
            console.print(f"  {i}. [{f.severity.value:8s}] ({f.module}:{f.axis}) {f.code} {f.target}")
            console.print(f"     {f.message}")
            if f.fix:
                console.print(f"     Fix: {f.fix}", style="dim")
        if rep.applied_patch_file:
            console.print(f"[green]Patched .inp written to:[/green] {rep.applied_patch_file}")
    raise typer.Exit(code=0 if no_strict else rep.exit_code)


@app.command("diagnose-rep")
def diagnose_rep(
    rep_file: Path = typer.Argument(..., help="Path to Aspen Plus .rep file"),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output"),
) -> None:
    """Parse an Aspen .rep file into structured errors, warnings, and Layer 1-4 repair suggestions."""
    res = AspenAuto().diagnose_rep(rep_file)
    if as_json:
        _emit_json(res)
        return
    console.print(
        f"[bold]REP Status:[/bold] {res['status']} | severe={res['severe_error_count']} "
        f"errors={res['error_count']} warnings={res['warning_count']}"
    )
    for s in res["repair_suggestions"]:
        console.print(f"  [yellow]{s['code']}[/yellow]: {s['fix']}")


@app.command("diag-radfrac")
def diag_radfrac(
    rep_file: Path = typer.Argument(..., help="Path to RadFrac .rep file"),
    block: Optional[str] = typer.Option(None, "--block", "-b"),
    as_json: bool = typer.Option(True, "--json/--no-json"),
) -> None:
    """Run RadFrac health diagnostics + stage telemetry (45 + 47) on a .rep file."""
    res = AspenAuto().diagnose_radfrac(rep_file, block=block)
    _emit_json(res)


@app.command("diag-vlle")
def diag_vlle(
    rep_file: Path = typer.Argument(..., help="Path to 3-phase VLLE .rep file"),
    block: Optional[str] = typer.Option(None, "--block", "-b"),
) -> None:
    """Run 3-phase VLLE & decanter diagnostics (48) on a .rep file."""
    _emit_json(AspenAuto().diagnose_vlle(rep_file, block=block))


@app.command("diag-hydraulics")
def diag_hydraulics(
    rep_file: Path = typer.Argument(..., help="Path to tray hydraulics .rep file"),
    block: Optional[str] = typer.Option(None, "--block", "-b"),
) -> None:
    """Run Bennett-83 tray hydraulics & 5-boundary safe load diagram diagnostics (49)."""
    _emit_json(AspenAuto().diagnose_hydraulics(rep_file, block=block))


@app.command("diag-ratesep")
def diag_ratesep(
    rep_file: Path = typer.Argument(..., help="Path to RateSep .rep file"),
    block: Optional[str] = typer.Option(None, "--block", "-b"),
) -> None:
    """Run RateSep non-equilibrium mass-transfer diagnostics (60)."""
    _emit_json(AspenAuto().diagnose_ratesep(rep_file, block=block))


@app.command("run-model")
def run_model(
    file: Path = typer.Argument(..., help="Path to .inp or .bkp model file"),
    auto_patch: bool = typer.Option(True, "--auto-patch/--no-auto-patch", help="Auto-inject SI BIP/PPVAL patch on CRITICAL"),
    export_rep: Optional[Path] = typer.Option(None, "--export-rep", help="Export .rep to this path (supports Chinese/spaces)"),
    export_bkp: Optional[Path] = typer.Option(None, "--export-bkp", help="Save solved .bkp to this path"),
    visible: bool = typer.Option(True, "--visible/--headless"),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output"),
) -> None:
    """One-shot managed run: Step 5.5 preflight -> STA COM open -> Run2 -> Mass/Atom balance verify -> export."""
    eng = AspenAuto()
    try:
        opened = eng.open_session(file, preflight_gate=True, auto_patch_inp=auto_patch, visible=visible)
        if not opened.get("opened"):
            if as_json:
                _emit_json(opened)
            else:
                console.print(f"[bold red]BLOCKED:[/bold red] {opened.get('reason')}")
            raise typer.Exit(code=2)
        run_res = eng.run_session()
        bal = eng.verify_session_balances()
        exports: dict[str, Any] = {}
        if export_rep:
            exports["rep"] = eng.export_session("rep", export_rep)
        if export_bkp:
            exports["bkp"] = eng.export_session("bkp", export_bkp)
        payload = {"open": opened, "run": run_res, "balances": bal, "exports": exports}
        if as_json:
            _emit_json(payload)
        else:
            h = run_res["health"]
            console.print(
                f"[bold green]Run {h['classification']}[/bold green] in {run_res['elapsed_sec']}s "
                f"| PER_ERROR={h['PER_ERROR']} UOSSTAT2={h['UOSSTAT2']} | Balance={bal['status']}"
            )
    finally:
        eng.close_session()


@app.command("compile-ir")
def compile_ir(
    ir_json: Path = typer.Argument(..., help="Path to FlowsheetIR JSON file"),
    out_inp: Optional[Path] = typer.Option(None, "--out", "-o", help="Write compiled .inp to this path"),
    no_preflight: bool = typer.Option(False, "--no-preflight", help="Skip integrated Step 5.5 preflight/BIP patch"),
    as_json: bool = typer.Option(False, "--json", help="Emit structured JSON summary"),
) -> None:
    """Compile a declarative Flowsheet IR JSON into verified .inp + COM patch plan."""
    ir_data = json.loads(ir_json.read_text(encoding="utf-8"))
    res = AspenAuto().compile_flowsheet(ir_data, run_preflight=not no_preflight, write_inp_to=out_inp)
    if as_json:
        _emit_json(res)
    else:
        console.print(
            f"[bold green]Compiled[/bold green] auto_patched_bips={res['auto_patched_bips']} "
            f"| com_patches={len(res['com_patch_plan'])}"
        )
        if res["written_path"]:
            console.print(f"Written: {res['written_path']}")
        else:
            console.print(res["inp_text"])


@app.command("prune-template")
def prune_template(
    inp_file: Path = typer.Argument(..., help="Official .inp template containing a REACTIONS block"),
    rxn_set: str = typer.Option(..., "--rxn-set", help="REACTIONS set ID (e.g. MEOH-SYN)"),
    keep: list[int] = typer.Option(..., "--keep", help="Reaction number(s) to keep"),
    out_inp: Optional[Path] = typer.Option(None, "--out", "-o"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Verbatim-preserving reaction pruner for official LHHW/complex .inp templates."""
    res = AspenAuto().prune_reactions(inp_file, rxn_set_id=rxn_set, keep_rxn_nos=keep, write_to=out_inp)
    if as_json:
        _emit_json({k: v for k, v in res.items() if k != "inp_text"})
    else:
        console.print(
            f"[green]Pruned {res['rxn_set_id']}[/green]: kept={res['kept_reactions']} "
            f"removed_sentences={res['removed_sentences']} excised_fragments={res['excised_fragments']}"
        )


@app.command("build-and-run")
def build_and_run_cmd(
    ir_json: Path = typer.Argument(..., help="FlowsheetIR JSON file"),
    deliver_dir: Optional[Path] = typer.Option(None, "--deliver-dir", "-d", help="Write full Step 9 delivery bundle here"),
    model_name: str = typer.Option("aspen_model", "--name"),
    visible: bool = typer.Option(True, "--visible/--headless"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """End-to-end closed-loop CLI: IR -> Preflight/BIP patch -> COM Run -> Repair loop -> Balances -> Step 9 Delivery."""
    ir_data = json.loads(ir_json.read_text(encoding="utf-8"))
    res = AspenAuto().build_and_run(
        ir_data,
        deliver_dir=deliver_dir,
        model_name=model_name,
        visible=visible,
        close_after=True,
    )
    if as_json:
        _emit_json(res)
    else:
        console.print(
            f"[bold green]Build-and-Run {res['status']}[/bold green] "
            f"| repair_rounds={res['repair_rounds_used']} | balance={res['balances']['status']}"
        )
        if res.get("delivery"):
            console.print(f"Delivered {res['delivery']['artifact_count']} artifacts -> {res['delivery']['output_dir']}")


@app.command("init-index")
def init_index(
    engine_dat_dir: Optional[Path] = typer.Option(None, "--engine-dat", help="Optional override path to Aspen Engine\\Dat directory"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Scan your own local licensed Aspen Plus Engine\\Dat\\*.xml files to build a local variable dictionary cache."""
    res = AspenAuto().init_local_index(engine_dat_dir=engine_dat_dir)
    if as_json:
        _emit_json(res)
    else:
        console.print(
            f"[bold green]Indexed[/bold green] {res['total_variables']} variables across "
            f"{res['block_files']} block XMLs -> {res['output_path']}"
        )



@app.command("diagnose-rep")
def diagnose_rep_cmd(
    rep_file: Path = typer.Argument(..., help="Path to Aspen .rep file"),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output"),
) -> None:
    """Parse an Aspen .rep file into structured 4-layer errors, warnings, and repair actions."""
    res = AspenAuto().diagnose_rep(rep_file)
    if as_json:
        _emit_json(res)
        return
    console.print(
        f"[bold]REP Status: {res['status']}[/bold] | severe={res['severe_error_count']} "
        f"errors={res['error_count']} warnings={res['warning_count']}"
    )
    for rec in res["repair_recommendations"]:
        console.print(f"  - [{rec['layer']}] {rec['code']}: {rec['action']}")


@app.command("diag-column")
def diag_column_cmd(
    rep_file: Path = typer.Argument(..., help="Path to Aspen .rep file"),
    kind: str = typer.Option("radfrac", "--kind", "-k", help="radfrac | vlle | hydraulics | ratesep"),
    block: Optional[str] = typer.Option(None, "--block", "-b"),
    as_json: bool = typer.Option(True, "--json/--no-json"),
) -> None:
    """Run specialized column diagnostics (radfrac / vlle / hydraulics / ratesep) on a .rep file."""
    aspen = AspenAuto()
    k = kind.lower().strip()
    if k == "radfrac":
        res = aspen.diagnose_radfrac(rep_file, block=block)
    elif k == "vlle":
        res = aspen.diagnose_vlle(rep_file, block=block)
    elif k == "hydraulics":
        res = aspen.diagnose_hydraulics(rep_file, block=block)
    elif k == "ratesep":
        res = aspen.diagnose_ratesep(rep_file, block=block)
    else:
        raise typer.BadParameter(f"Unknown kind: {kind}")
    if as_json:
        _emit_json(res)
    else:
        console.print_json(json.dumps(res, ensure_ascii=False))


@app.command("run-model")
def run_model_cmd(
    model_file: Path = typer.Argument(..., help="Path to .inp or .bkp model file"),
    export_rep: Optional[Path] = typer.Option(None, "--export-rep", help="Optional .rep destination"),
    save_bkp: Optional[Path] = typer.Option(None, "--save-bkp", help="Optional .bkp destination"),
    no_preflight: bool = typer.Option(False, "--no-preflight", help="Skip Step 5.5 preflight gate"),
    visible: bool = typer.Option(True, "--visible/--headless"),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output"),
) -> None:
    """One-shot disciplined Live COM run: Preflight -> Open -> Run2 -> Balance Verify -> Export."""
    aspen = AspenAuto()
    try:
        opened = aspen.open_session(
            model_file,
            visible=visible,
            enforce_preflight=not no_preflight,
            auto_apply_patch=True,
        )
        run_res = aspen.run_session()
        streams = aspen.extract_streams(include_components=True)
        blocks = aspen.extract_blocks()
        balances = aspen.verify_session_balances()
        exports: dict[str, Any] = {}
        if export_rep is not None:
            exports["rep"] = aspen.export_session(export_rep, kind="rep")
        if save_bkp is not None:
            exports["bkp"] = aspen.export_session(save_bkp, kind="bkp")
        payload = {
            "open": opened,
            "run": run_res,
            "balances": balances,
            "stream_count": streams["count"],
            "block_count": blocks["count"],
            "exports": exports,
        }
        if as_json:
            _emit_json(payload)
        else:
            console.print(
                f"[bold green]Run {run_res['health']['classification']}[/bold green] "
                f"in {run_res['elapsed_sec']}s | PER_ERROR={run_res['health']['PER_ERROR']} "
                f"| Balances={balances['overall_status']}"
            )
    finally:
        aspen.close_session()



@app.command("diagnose-rep")
def diagnose_rep(
    rep_file: Path = typer.Argument(..., help="Path to Aspen Plus .rep report file"),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output"),
) -> None:
    """Parse an Aspen Plus .rep report into structured errors, warnings, and 4-layer repair recipes."""
    res = AspenAuto().diagnose_rep(rep_file)
    if as_json:
        _emit_json(res)
        return
    console.print(
        f"[bold]{res['status']}[/bold] | severe={res['severe_error_count']} errors={res['error_count']} warnings={res['warning_count']}"
    )
    for err in (res["severe_errors"] + res["errors"])[:10]:
        console.print(f"  [red]ERROR:[/red] {err}")
    for rec in res["repair_recommendations"]:
        console.print(f"  [cyan]{rec['code']}[/cyan] ({rec['layer']}): {rec['action']}")


@app.command("diag-radfrac")
def diag_radfrac(
    rep_file: Path = typer.Argument(..., help="Path to RadFrac .rep file"),
    block: Optional[str] = typer.Option(None, "--block", "-b"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run RadFrac health diagnostics + telemetry on a .rep report."""
    res = AspenAuto().diagnose_radfrac(rep_file, block=block)
    if as_json:
        _emit_json(res)
        return
    console.print_json(json.dumps(res["health"], ensure_ascii=False))


@app.command("diag-hydraulics")
def diag_hydraulics(
    rep_file: Path = typer.Argument(..., help="Path to tray-rating .rep file"),
    block: Optional[str] = typer.Option(None, "--block", "-b"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run Bennett-83 tray hydraulics & operating envelope diagnostics."""
    res = AspenAuto().diagnose_hydraulics(rep_file, block=block)
    if as_json:
        _emit_json(res)
        return
    if res.get("ascii_diagram"):
        console.print(res["ascii_diagram"])
    else:
        console.print_json(json.dumps(res, ensure_ascii=False))


@app.command("diag-ratesep")
def diag_ratesep(
    rep_file: Path = typer.Argument(..., help="Path to RateSep .rep file"),
    block: Optional[str] = typer.Option(None, "--block", "-b"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run RateSep non-equilibrium mass-transfer diagnostics."""
    res = AspenAuto().diagnose_ratesep(rep_file, block=block)
    if as_json:
        _emit_json(res)
        return
    console.print_json(json.dumps(res, ensure_ascii=False))


@app.command("run-model")
def run_model(
    model_file: Path = typer.Argument(..., help="Path to .inp or .bkp model file"),
    auto_patch: bool = typer.Option(True, "--auto-patch/--no-auto-patch", help="Auto-apply Step 5.5 SI BIP patch on .inp"),
    visible: bool = typer.Option(True, "--visible/--headless"),
    export_rep: Optional[Path] = typer.Option(None, "--export-rep", help="Export .rep to this path"),
    save_bkp: Optional[Path] = typer.Option(None, "--save-bkp", help="Save solved .bkp to this path"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """One-shot disciplined simulation run: Preflight -> STA COM Open -> Run2 -> Balance Verify -> Export -> Close."""
    eng = AspenAuto()
    try:
        opened = eng.open_session(
            model_file,
            visible=visible,
            run_preflight=True,
            auto_patch_preflight=auto_patch,
        )
        if not opened.get("opened"):
            if as_json:
                _emit_json(opened)
            else:
                console.print(f"[red]Blocked:[/red] {opened.get('message')}")
            raise typer.Exit(code=2)
        run_res = eng.run_session()
        balances = eng.verify_session_balances()
        exports: dict[str, Any] = {}
        if export_rep:
            exports["rep"] = eng.export_session(export_rep, kind="rep")
        if save_bkp:
            exports["bkp"] = eng.export_session(save_bkp, kind="bkp")
        payload = {"open": opened, "run": run_res, "balances": balances, "exports": exports}
        if as_json:
            _emit_json(payload)
        else:
            h = run_res["health"]
            console.print(
                f"[bold green]{h['classification']}[/bold green] | PER_ERROR={h['PER_ERROR']} "
                f"| UOSSTAT2={h['UOSSTAT2']} | elapsed={run_res['elapsed_sec']}s | balance={balances['verdict']}"
            )
    finally:
        eng.close_session()

