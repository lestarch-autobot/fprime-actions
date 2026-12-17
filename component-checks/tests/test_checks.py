"""Unit tests for the component-checks scripts.

Run with:  python3 component-checks/tests/test_checks.py

No external dependencies.  Each test prints OK or FAIL and the runner
exits 1 on any failure.
"""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import traceback
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS_DIR = HERE.parent / "scripts"
COMMON_SCRIPTS = HERE.parent.parent / "coverage-common" / "scripts"
FIXTURES = HERE / "fixtures"
WIDGET = FIXTURES / "Svc" / "Widget"

sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.insert(0, str(COMMON_SCRIPTS))

import _fpp  # noqa: E402
import _requirements  # noqa: E402
import check_build_warnings  # noqa: E402
import check_command_handlers  # noqa: E402
import check_coverage_threshold  # noqa: E402
import check_dp_priorities  # noqa: E402
import check_dp_priority_configurable  # noqa: E402
import check_fpp_generate  # noqa: E402
import check_include_dependencies  # noqa: E402
import check_leaks  # noqa: E402
import check_port_handlers  # noqa: E402
import check_req_commands  # noqa: E402
import check_req_data_products  # noqa: E402
import check_req_design_mapping  # noqa: E402
import check_req_events  # noqa: E402
import check_req_parameters  # noqa: E402
import check_req_parent_trace  # noqa: E402
import check_req_ports  # noqa: E402
import check_req_telemetry  # noqa: E402
import check_req_verification  # noqa: E402
import check_sdd  # noqa: E402
import _doxygen  # noqa: E402
import check_sm_actions  # noqa: E402
import check_static_analysis  # noqa: E402
import check_topology_build  # noqa: E402
import check_ut_artifacts  # noqa: E402
import check_ut_include_dependencies  # noqa: E402
import run_checks  # noqa: E402
from _tiers import checklist_tier, checks_summary_tier  # noqa: E402

FAILURES: list[str] = []


def check(name: str, condition: bool, extra: str = "") -> None:
    if condition:
        print(f"OK   {name}")
    else:
        print(f"FAIL {name} {extra}")
        FAILURES.append(name)


def run(main, argv) -> tuple[int, str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = main(argv)
    return code, buf.getvalue()


def test_fpp_parsing() -> None:
    model = _fpp.load_module_model(WIDGET)
    check("fpp: commands", sorted(model.commands) == ["SET_PRIORITY", "START", "STOP"])
    check("fpp: telemetry", model.telemetry == ["WidgetCount"])
    check("fpp: events", sorted(model.events) == ["WidgetError", "WidgetStarted"])
    check("fpp: parameters", model.parameters == ["THRESHOLD"])
    check("fpp: records", model.records == ["WidgetRecord"])
    check(
        "fpp: containers",
        [(c.name, c.has_default_priority) for c in model.containers]
        == [("WidgetContainer", True), ("OrphanContainer", False)],
    )
    check(
        "fpp: input ports",
        [(p.name, p.kind) for p in model.input_ports] == [("run", "async"), ("dataIn", "sync")],
    )
    check("fpp: output ports", [p.name for p in model.output_ports] == ["dataOut"])
    machines = {m.name: m.actions for m in model.state_machines}
    check("fpp: state machine actions", machines.get("DeviceSm") == ["doStart", "doStop"])


def test_requirements_parsing() -> None:
    reqs = _requirements.load_requirements([WIDGET / "docs" / "sdd.md"])
    check("reqs: count", len(reqs) == 7, f"got {len(reqs)}")
    by_id = {r.req_id: r for r in reqs}
    check("reqs: parent parsed", by_id["WID-001"].parent == "SYS-010")
    check("reqs: verification parsed", by_id["WID-004"].verification == "Analysis")
    check("reqs: missing parent empty", by_id["WID-007"].parent == "")


def test_requirement_checks() -> None:
    for name, mod in (
        ("R1 commands", check_req_commands),
        ("R2 telemetry", check_req_telemetry),
        ("R3 events", check_req_events),
        ("R4 parameters", check_req_parameters),
        ("R5 data products", check_req_data_products),
        ("R6 ports", check_req_ports),
    ):
        code, out = run(mod.main, ["--module", str(WIDGET)])
        check(f"{name}: passes", code == 0, out)

    code, out = run(check_req_parent_trace.main, ["--module", str(WIDGET)])
    check("R7: fails on WID-007", code == 1 and "WID-007" in out, out)

    code, out = run(check_req_verification.main, ["--module", str(WIDGET)])
    check("R8: passes", code == 0, out)

    with tempfile.TemporaryDirectory() as tmp:
        mod_dir = Path(tmp) / "Svc" / "Widget"
        shutil.copytree(WIDGET, mod_dir)
        sdd = mod_dir / "docs" / "sdd.md"
        sdd.write_text(sdd.read_text().replace("| Analysis", "| TBD"))
        code, out = run(check_req_verification.main, ["--module", str(mod_dir)])
        check("R8: fails on missing method", code == 1 and "WID-004" in out, out)

    # Remove a requirement reference -> R1 fails
    with tempfile.TemporaryDirectory() as tmp:
        mod_dir = Path(tmp) / "Svc" / "Widget"
        shutil.copytree(WIDGET, mod_dir)
        sdd = mod_dir / "docs" / "sdd.md"
        sdd.write_text(sdd.read_text().replace("START and STOP", "begin and halt"))
        code, out = run(check_req_commands.main, ["--module", str(mod_dir)])
        check("R1: fails on untraced command", code == 1 and "START" in out, out)


def test_design_checks() -> None:
    code, out = run(check_port_handlers.main, ["--module", str(WIDGET)])
    check("D1: passes", code == 0, out)

    code, out = run(check_command_handlers.main, ["--module", str(WIDGET)])
    check("D2: passes", code == 0, out)

    code, out = run(check_sm_actions.main, ["--module", str(WIDGET)])
    check("D3: fails on doStop", code == 1 and "doStop" in out, out)

    code, out = run(check_dp_priorities.main, ["--module", str(WIDGET)])
    check("D4: fails on OrphanContainer", code == 1 and "OrphanContainer" in out, out)

    code, out = run(check_req_design_mapping.main, ["--module", str(WIDGET)])
    check("D5: fails on WID-007", code == 1 and "WID-007" in out, out)

    with tempfile.TemporaryDirectory() as tmp:
        mod_dir = Path(tmp) / "Svc" / "Widget"
        shutil.copytree(WIDGET, mod_dir)
        cpp = mod_dir / "Widget.cpp"
        cpp.write_text(cpp.read_text().replace("STOP_cmdHandler", "IGNORED"))
        code, out = run(check_command_handlers.main, ["--module", str(mod_dir)])
        check("D2: fails on missing handler", code == 1 and "STOP" in out, out)

        cpp.write_text(cpp.read_text().replace("dataIn_handler", "IGNORED"))
        code, out = run(check_port_handlers.main, ["--module", str(mod_dir)])
        check("D1: fails on missing handler", code == 1 and "dataIn" in out, out)


def test_implementation_checks() -> None:
    code, out = run(check_include_dependencies.main, ["--module", str(WIDGET)])
    check("I1: fails on Fw/Buffer", code == 1 and "Fw/Buffer" in out, out)
    check("I1: Os accepted", "'Os'" not in out, out)

    code, out = run(check_dp_priority_configurable.main, ["--module", str(WIDGET)])
    check("I3: passes via SET_PRIORITY", code == 0, out)

    with tempfile.TemporaryDirectory() as tmp:
        mod_dir = Path(tmp) / "Svc" / "Widget"
        shutil.copytree(WIDGET, mod_dir)
        fpp = mod_dir / "Widget.fpp"
        fpp.write_text(fpp.read_text().replace("SET_PRIORITY(priority: U32)", "SET_MODE(mode: U32)"))
        code, out = run(check_dp_priority_configurable.main, ["--module", str(mod_dir)])
        check(
            "I3: fails without priority knob",
            code == 1 and "WidgetContainer" in out and "OrphanContainer" in out,
            out,
        )

    # System/platform and same-module includes are not F´ dependencies
    dep = check_include_dependencies.dependency_of
    for include in ("sys/socket.h", "arpa/inet.h", "linux/gpio.h", "mach/mach.h", "openssl/evp.h"):
        check(f"I1: system include skipped ({include})", dep(include) is None)
    check("I1: F´ include mapped", dep("Fw/Types/Assert.hpp") == "Fw/Types")
    check("I1: test helper maps to module", dep("Drv/Ip/test/ut/SocketTestHelper.hpp") == "Drv/Ip")
    check("I1: root umbrella header skipped", dep("Fw/FPrimeBasicTypes.hpp") is None)
    check(
        "I1: directly-included source skipped",
        dep("FppTest/component/common/typed.cpp") is None,
    )

    # Ancestor umbrellas and non-target shared directories are not reportable
    reportable = check_include_dependencies.is_reportable_dependency
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        module = root / "FppTest" / "component" / "queued"
        module.mkdir(parents=True)
        shared = root / "FppTest" / "component" / "common"
        shared.mkdir()
        target = root / "Fw" / "Buffer"
        target.mkdir(parents=True)
        (target / "CMakeLists.txt").write_text("register_fprime_module()\n")
        check(
            "I1: non-target shared dir not reportable",
            not reportable("FppTest/component/common", module),
        )
        check(
            "I1: registered target dir reportable",
            reportable("Fw/Buffer", module),
        )
        check(
            "I1: ancestor umbrella not reportable",
            not reportable("FppTest", module),
        )
        own_config = module / "QueuedConfig"
        own_config.mkdir()
        (own_config / "CMakeLists.txt").write_text("register_fprime_config()\n")
        check(
            "I1: module's own config subdir not reportable",
            not reportable("QueuedConfig", module),
        )

    # I2 in log mode
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "build.log"
        log.write_text("foo.cpp:10:5: warning: unused variable 'x' [-Wunused]\nok\n")
        code, out = run(
            check_build_warnings.main, ["--module", str(WIDGET), "--log", str(log)]
        )
        check("I2: fails on warning in log", code == 1 and "unused variable" in out, out)
        log.write_text("all good\n")
        code, out = run(
            check_build_warnings.main, ["--module", str(WIDGET), "--log", str(log)]
        )
        check("I2: passes on clean log", code == 0, out)


def test_static_analysis_check() -> None:
    sarif = {
        "runs": [
            {
                "tool": {"driver": {"rules": [
                    {"id": "cpp/rule-a", "properties": {"security-severity": "8.0"}},
                    {"id": "cpp/rule-b"},
                ]}},
                "results": [
                    {
                        "ruleId": "cpp/rule-a",
                        "level": "warning",
                        "message": {"text": "bad thing"},
                        "locations": [{"physicalLocation": {
                            "artifactLocation": {"uri": "Svc/Widget/Widget.cpp"},
                            "region": {"startLine": 3},
                        }}],
                    },
                    {
                        "ruleId": "cpp/rule-b",
                        "level": "note",
                        "message": {"text": "minor"},
                        "locations": [{"physicalLocation": {
                            "artifactLocation": {"uri": "Svc/Widget/Widget.cpp"},
                            "region": {"startLine": 4},
                        }}],
                    },
                    {
                        "ruleId": "cpp/rule-b",
                        "level": "error",
                        "message": {"text": "elsewhere"},
                        "locations": [{"physicalLocation": {
                            "artifactLocation": {"uri": "Svc/Other/Other.cpp"},
                            "region": {"startLine": 5},
                        }}],
                    },
                ],
            }
        ]
    }
    with tempfile.TemporaryDirectory() as tmp:
        sarif_path = Path(tmp) / "results.sarif"
        sarif_path.write_text(json.dumps(sarif))
        code, out = run(
            check_static_analysis.main,
            ["--module", "Svc/Widget", "--sarif", str(sarif_path)],
        )
        check("I4: fails on error finding", code == 1 and "rule-a" in out, out)
        check("I4: ignores other module", "Other" not in out, out)
        check("I4: low below threshold", "minor" not in out, out)
        code, out = run(
            check_static_analysis.main,
            ["--module", "Svc/Widget", "--sarif", str(sarif_path),
             "--severity-threshold", "low"],
        )
        check("I4: low threshold catches note", code == 1 and "minor" in out, out)


def test_unit_testing_checks() -> None:
    code, out = run(check_ut_include_dependencies.main, ["--module", str(WIDGET)])
    check("U3: passes (STest covers STest/Pick)", code == 0, out)

    with tempfile.TemporaryDirectory() as tmp:
        mod_dir = Path(tmp) / "Svc" / "Widget"
        shutil.copytree(WIDGET, mod_dir)
        cmake = mod_dir / "CMakeLists.txt"
        cmake.write_text(cmake.read_text().replace("STest", "Removed"))
        code, out = run(check_ut_include_dependencies.main, ["--module", str(mod_dir)])
        check("U3: fails on undeclared dependency", code == 1 and "STest/Pick" in out, out)

    # U4 leak regex (sole leak detector on the valgrind output path)
    leak_out = "==1== definitely lost: 8 bytes in 1 blocks\n==1== ERROR SUMMARY: 2 errors"
    check("U4: leak regex matches", len(check_leaks._LEAK_RE.findall(leak_out)) == 2)
    clean_out = "==1== definitely lost: 0 bytes\n==1== ERROR SUMMARY: 0 errors"
    check("U4: leak regex clean", not check_leaks._LEAK_RE.findall(clean_out))

    with tempfile.TemporaryDirectory() as tmp:
        artifacts = Path(tmp)
        code, out = run(
            check_ut_artifacts.main,
            ["--module", "Svc/Widget", "--artifacts-dir", str(artifacts)],
        )
        check("U1: fails when missing", code == 1, out)
        target = artifacts / "Svc" / "Widget" / "coverage"
        target.mkdir(parents=True)
        (target / "summary.json").write_text("{}")
        (target / "index.html").write_text("<html></html>")
        code, out = run(
            check_ut_artifacts.main,
            ["--module", "Svc/Widget", "--artifacts-dir", str(artifacts)],
        )
        check("U1: passes when present", code == 0, out)

        cov = Path(tmp) / "cov-summary.json"
        cov.write_text(json.dumps({"line_total": 100, "line_covered": 91}))
        code, out = run(
            check_coverage_threshold.main,
            ["--module", "Svc/Widget", "--summary-json", str(cov)],
        )
        check("U5: passes above threshold", code == 0, out)
        code, out = run(
            check_coverage_threshold.main,
            ["--module", "Svc/Widget", "--summary-json", str(cov), "--threshold", "95"],
        )
        check("U5: fails below threshold", code == 1 and "91.00%" in out, out)


def test_build_level_checks_offline() -> None:
    # D6 skips cleanly when fpp-check is unavailable
    import shutil as _shutil

    original_which = _shutil.which
    _shutil.which = lambda _name: None
    try:
        code, out = run(check_fpp_generate.main, ["--module", str(WIDGET)])
    finally:
        _shutil.which = original_which
    check("D6: skips without fpp-check", code == 0 and "SKIP" in out, out)

    # C1 topology-instantiation scan (pure text path)
    topo = "instance widget: Svc.Widget base id 0x100\n"
    check("C1: instance found", check_topology_build.instantiated_in("Widget", topo))
    check(
        "C1: commented instance ignored",
        not check_topology_build.instantiated_in("Widget", "# " + topo),
    )
    check(
        "C1: name in comment ignored",
        not check_topology_build.instantiated_in("Widget", "@ Widget goes here\n"),
    )


def _rows(**changed: str) -> list:
    """A checklist with every row YES, except the ones given as ``i5_3="NO"``."""
    rows = {"1.1": "YES", "2.1": "N/A", "3.37": "YES", "4.5": "YES", "5.2": "YES", "5.3": "YES", "5.4": "YES", "5.5": "YES"}
    rows.update({key[1:].replace("_", "."): status for key, status in changed.items()})
    return [{"id": item_id, "status": status, "stale": False} for item_id, status in rows.items()]


def test_checklist_tier() -> None:
    check("checklist tier: all rows hold", checklist_tier(_rows()) == "platinum")
    check("checklist tier: no checklist is silver", checklist_tier([]) == "silver" and checklist_tier(None) == "silver")
    check("checklist tier: CI fails is ungraded", checklist_tier(_rows(i5_5="NO")) == "ungraded")
    for item in ("i1_1", "i2_1", "i4_5", "i5_2"):
        check(f"checklist tier: NO in critical {item} is silver", checklist_tier(_rows(**{item: "NO"})) == "silver")
        check(
            f"checklist tier: UNCHECKED in critical {item} is silver",
            checklist_tier(_rows(**{item: "UNCHECKED"})) == "silver",
        )
    check("checklist tier: CI UNCHECKED is silver", checklist_tier(_rows(i5_5="UNCHECKED")) == "silver")
    missing_ci = [row for row in _rows() if row["id"] != "5.5"]
    check("checklist tier: CI row missing is silver", checklist_tier(missing_ci) == "silver")
    check("checklist tier: unknown status reads UNCHECKED", checklist_tier(_rows(i1_1="PASSED")) == "silver")
    check("checklist tier: less critical NO is gold", checklist_tier(_rows(i3_37="NO")) == "gold")
    check("checklist tier: less critical UNCHECKED is gold", checklist_tier(_rows(i3_37="UNCHECKED")) == "gold")
    check("checklist tier: close-out NO is gold", checklist_tier(_rows(i5_4="NO")) == "gold")
    check("checklist tier: REVIEW caps at gold", checklist_tier(_rows(i1_1="REVIEW")) == "gold")
    check("checklist tier: no hardware run caps at gold", checklist_tier(_rows(i5_3="REVIEW")) == "gold")
    check("checklist tier: hardware NO caps at gold", checklist_tier(_rows(i5_3="NO")) == "gold")
    missing_hw = [row for row in _rows() if row["id"] != "5.3"]
    check("checklist tier: hardware row missing caps at gold", checklist_tier(missing_hw) == "gold")
    check("checklist tier: hardware N/A by the tool caps at gold", checklist_tier(_rows(i5_3="N/A")) == "gold")
    for kind in ("review", "override"):
        decided = _rows(i5_3="N/A")
        next(row for row in decided if row["id"] == "5.3")["kind"] = kind
        check(f"checklist tier: hardware N/A by {kind} is platinum", checklist_tier(decided) == "platinum")
    check("checklist tier: N/A elsewhere never counts", checklist_tier(_rows(i1_1="N/A", i4_5="N/A")) == "platinum")
    stale = _rows()
    stale[0]["stale"] = True
    check("checklist tier: STALE caps at gold", checklist_tier(stale) == "gold")
    check(
        "checks summary: rows grade the badge",
        checks_summary_tier({"passed": 1, "failed": 9, "checklist": {"items": _rows()}}) == "platinum",
    )
    check(
        "checklist tier: statuses read in any case",
        checklist_tier([*_rows(), {"id": "5.5", "status": "no"}]) == "ungraded",
    )
    import catalog

    bad = {"passed": "x", "checklist": {"items": _rows(), "rows": {"YES": "x", "NO": None}}}
    check("catalog: malformed counts read as 0", catalog._checks_label(bad) == "0 YES")
    check("catalog: malformed check counts read as 0", catalog._checks_label({"passed": "x"}).endswith("0/0"))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "summary.json"
        path.write_text(json.dumps({"artifact": "sdd", "tier": "ungraded"}))
        check("catalog: an SDD summary cannot be ungraded", catalog.load_sdd_summary(path) is None)
    check(
        "checks summary: no checklist is silver whatever the checks say",
        checks_summary_tier({"passed": 10, "failed": 0}) == "silver"
        and checks_summary_tier({"passed": 0, "failed": 10}) == "silver"
        and checks_summary_tier(None) == "silver",
    )


_SDD_TEXT = "The component manages widget processing."
_PORT_TABLE = "| Port | Kind |\n| --- | --- |\n| dataIn | sync input |"


def _sdd_doc(*sections: tuple) -> str:
    """An SDD of ``(heading, body)`` sections under a title."""
    parts = ["# Svc::Widget Component"]
    for heading, body in sections:
        parts += [heading, body]
    return "\n\n".join(parts) + "\n"


def _full_sdd(**replaced: str) -> str:
    """A complete SDD for the Widget fixture; ``replaced`` swaps a section body ("" drops the section)."""
    ground = "\n\n".join(
        f"### {kind.replace('_', ' ').title()}\n\n| Name | Description |\n| --- | --- |\n| x | y |"
        for kind in ("commands", "telemetry", "events", "parameters", "data_products")
    )
    bodies = {
        "introduction": _SDD_TEXT,
        "requirements": "| Requirement | Description |\n| --- | --- |\n| WID-001 | It works |",
        "design": "### 3.1 Ports\n\n" + _PORT_TABLE,
        "ground_interface": ground,
        "example_uses": "```mermaid\nsequenceDiagram\n```",
        "idiosyncrasies": "| Documented | Observed |\n| --- | --- |",
        "tests": "- Unit test list",
    }
    bodies.update(replaced)
    return _sdd_doc(
        *(
            (f"## {i}. {name.replace('_', ' ').title()}", body)
            for i, (name, body) in enumerate(bodies.items(), start=1)
            if body
        )
    )


def test_sdd_grading() -> None:
    th = check_sdd.SddThresholds()
    model = _fpp.load_module_model(WIDGET)

    def tier(text, with_model=True, thresholds=th):
        return check_sdd.grade_sdd(text, thresholds, model if with_model else None)["tier"]

    check("sdd: missing is bronze", check_sdd.grade_sdd(None, th) == {"tier": "bronze", "has_sdd": False})

    headings_only = "# Title\n\n## 1. Introduction\n\n## 2. Design\n"
    check("sdd: headings-only is bronze", tier(headings_only) == "bronze")

    template = _sdd_doc(("## 1. Introduction", "TBD"), ("## 2. Design", "TODO: fill me"))
    graded = check_sdd.grade_sdd(template, th)
    check("sdd: placeholder-only template is bronze", graded["tier"] == "bronze", str(graded))
    check("sdd: placeholder hits counted", graded["placeholder_hits"] == 2, str(graded))

    # Silver: has an introduction.  A short one is enough; no word count.
    check("sdd: a short introduction is silver", tier(_sdd_doc(("## Introduction", "Works."))) == "silver")
    check("sdd: an overview is an introduction", tier(_sdd_doc(("## 1. Overview", "Works."))) == "silver")
    check("sdd: text under the title is an introduction", tier("# Svc::Widget\n\nWorks.\n\n## Notes\n\nx\n") == "silver")
    check(
        "sdd: an unfilled introduction heading is not replaced by title text",
        tier("# Svc::Widget\n\nWorks.\n\n## Introduction\n\nTBD\n") == "bronze",
    )
    check(
        "sdd: long prose without an introduction stays bronze",
        tier(_sdd_doc(("## Notes", " ".join([_SDD_TEXT] * 100)))) == "bronze",
    )
    check(
        "sdd: ordinary words are not placeholders",
        tier(_sdd_doc(("## Introduction", "A placeholder CRC; fill in the member. This needs to be done."))) == "silver",
    )
    check(
        "sdd: an Overview inside Design is not the introduction",
        tier("# X\n\n## Design\n\n### Overview\n\nhi\n", with_model=False) == "bronze",
    )
    check(
        "sdd: a heading merely holding 'overview' does not replace the title text",
        tier("# X\n\nReal intro text here.\n\n## Design Overview\n\nTODO\n", with_model=False) == "silver",
    )
    check("sdd: lower-case tbd is a placeholder", tier(_sdd_doc(("## Introduction", "tbd"))) == "bronze")
    commented = "# Title\n\n## Introduction\n\n<!-- Describe the\ncomponent -->\n\n## Design\n\n<!-- x -->\n\n| | |\n|---|---|\n| | |\n"
    check("sdd: a template of comments and empty tables is bronze", tier(commented) == "bronze")

    # Gold: intro + design + port table; requirements and ground tables may be missing.
    gold = _sdd_doc(("## 1. Introduction", _SDD_TEXT), ("## 2. Design", "### 2.1 Ports\n\n" + _PORT_TABLE))
    graded = check_sdd.grade_sdd(gold, th, model)
    check("sdd: intro, design and port table is gold", graded["tier"] == "gold", str(graded))
    check("sdd: table kinds detected", graded["table_kinds"] == ["ports"], str(graded))
    check(
        "sdd: missing lists what platinum lacks",
        "requirements table" in graded["missing"] and "idiosyncrasies table" in graded["missing"],
        str(graded),
    )
    check("sdd: no intro is bronze", tier(_sdd_doc(("## Design", "### Ports\n\n" + _PORT_TABLE))) == "bronze")
    check(
        "sdd: the title is not the design section",
        tier("# Widget Software Design Document\n\n## Overview\n\nhi\n", with_model=False) == "silver",
    )
    check(
        "sdd: a filled Design Notes does not mask an unwritten Design",
        tier(_sdd_doc(("## Overview", "hi"), ("## Design", "TODO"), ("## Design Notes", "text")), with_model=False)
        == "silver",
    )
    for header in ("| OS | Support |", "| Requirement | Supports |", "| Architecture | Reported |"):
        doc = _sdd_doc(("## Overview", "hi"), ("## Design", header + "\n| --- | --- |\n| a | b |"))
        check(f"sdd: {header} is not a port table", tier(doc) == "silver")
    short_divider = gold.replace("| --- | --- |", "|:-:|--|")
    check("sdd: short table dividers are tables", tier(short_divider) == "gold")
    inline_fence = gold.replace(_SDD_TEXT, "```inline```")
    check("sdd: a one-line code span does not open a fence", tier(inline_fence) == "gold")

    def ports_of(fpp: str) -> bool:
        parsed = _fpp.FppModel()
        _fpp.parse_fpp_text(fpp, parsed)
        return parsed.component_has_ports

    check("fpp: interface ports are not component ports", not ports_of("interface I { sync input port a: P }"))
    check("fpp: component port", ports_of("passive component C { output port a: P }"))
    check("fpp: imported interface declares ports", ports_of("passive component C {\n import Time\n}"))
    check("fpp: component without ports", not ports_of("passive component C { event E() severity activity low }"))
    page = check_sdd.render_page("Os", graded, ref="r", commit="c", generated_at="t", subdirectory="docs/sdd")
    check("sdd page: link depth follows the subdirectory", 'href="../../../grades.html#sdd-gold"' in page)
    check(
        "sdd: design filled only by a subsection counts",
        tier(_sdd_doc(("## Overview", _SDD_TEXT), ("## Design", "### Ports\n\n" + _PORT_TABLE))) == "gold",
    )
    check(
        "sdd: placeholder inside design is silver",
        tier(gold.replace("### 2.1 Ports", "### 2.0 State\n\nTBD\n\n### 2.1 Ports")) == "silver",
    )
    no_ports = _sdd_doc(("## 1. Introduction", _SDD_TEXT), ("## 2. Design", _SDD_TEXT))
    check("sdd: declared ports without a port table is silver", tier(no_ports) == "silver")
    check("sdd: no port table needed without a model", tier(no_ports, with_model=False) == "gold")
    check(
        "sdd: a table inside a code fence is not a table",
        tier(no_ports.replace("## 2. Design\n\n" + _SDD_TEXT, "## 2. Design\n\n```\n" + _PORT_TABLE + "\n```")) == "silver",
    )

    # Platinum: all sections, all tables, idiosyncrasies table even when empty.
    graded = check_sdd.grade_sdd(_full_sdd(), th, model)
    check("sdd: complete document is platinum", graded["tier"] == "platinum" and graded["missing"] == [], str(graded))
    for name in ("requirements", "ground_interface", "example_uses", "idiosyncrasies", "tests"):
        check(f"sdd: no {name} section is gold", tier(_full_sdd(**{name: ""})) == "gold")
    check("sdd: requirements without a table is gold", tier(_full_sdd(requirements=_SDD_TEXT)) == "gold")
    check("sdd: idiosyncrasies without a table is gold", tier(_full_sdd(idiosyncrasies="None.")) == "gold")
    check(
        "sdd: a declared kind without its table is gold",
        tier(_full_sdd(ground_interface="### Commands\n\n| Name | Description |\n| --- | --- |\n| x | y |")) == "gold",
    )

    custom = check_sdd.sdd_thresholds({"sdd": {"sections": ["Introduction", "Design", "Change Log"]}})
    check("sdd: config sections", custom.sections == ("introduction", "design", "change log"))
    check("sdd: configured section required for platinum", tier(_full_sdd(), thresholds=custom) == "gold")
    check(
        "sdd: bad or retired config keeps the default",
        check_sdd.sdd_thresholds({"sdd": {"sections": "all", "gold_words": 9}}) == th,
    )


def test_doxygen_mapping() -> None:
    check(
        "doxygen: page mangling",
        _doxygen.doxygen_class_page("Svc::CommandDispatcherImpl")
        == "class_svc_1_1_command_dispatcher_impl.html",
    )
    check(
        "doxygen: nested namespaces",
        _doxygen.doxygen_class_page("Svc::Ccsds::ApidManager")
        == "class_svc_1_1_ccsds_1_1_apid_manager.html",
    )
    check(
        "doxygen: underscore escaped",
        _doxygen.doxygen_class_page("Fw::My_Type") == "class_fw_1_1_my___type.html",
    )
    classes = _doxygen.find_component_classes(WIDGET)
    check("doxygen: widget class found", classes == ["Svc::Widget"], str(classes))


def test_run_checks_and_catalog() -> None:
    import catalog

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        shutil.copytree(FIXTURES, root)
        dest = Path(tmp) / "dest"
        modules_jsonl = Path(tmp) / "modules.jsonl"
        modules_jsonl.write_text(json.dumps({"path": "Svc/Widget", "has_ut": True}) + "\n")

        extra = Path(tmp) / "extra.jsonl"
        extra.write_text(
            json.dumps(
                {
                    "id": "U5",
                    "name": "Sufficient code coverage",
                    "category": "unit-testing",
                    "module": "Svc/Widget",
                    "status": "pass",
                    "failures": [],
                    "detail": "line coverage 91.00% (threshold 80.00%)",
                }
            )
            + "\n"
        )

        code, out = run(
            run_checks.main,
            [
                "--root", str(root),
                "--dest", str(dest),
                "--modules-jsonl", str(modules_jsonl),
                "--extra-results", str(extra),
                "--ref", "devel",
                "--commit", "abc1234def",
            ],
        )
        check("run_checks: exit 0 (publish mode)", code == 0, out)

        summary_path = dest / "Svc" / "Widget" / "checks" / "summary.json"
        check("run_checks: summary written", summary_path.is_file())
        summary = json.loads(summary_path.read_text())
        ids = {c["id"] for c in summary["checks"]}
        check("run_checks: static checks recorded", {"R1", "R7", "D4", "I1", "U3"} <= ids)
        check("run_checks: extra results merged", "U5" in ids)
        check(
            "run_checks: counts",
            summary["passed"] == 12 and summary["failed"] == 5 and summary["skipped"] == 0,
            json.dumps(
                {
                    "passed": summary["passed"],
                    "failed": summary["failed"],
                    "skipped": summary["skipped"],
                }
            ),
        )
        page = (dest / "Svc" / "Widget" / "checks" / "index.html").read_text()
        check("run_checks: page has fail badge", "status-fail" in page)

        bogus = Path(tmp) / "bogus.jsonl"
        bogus.write_text(json.dumps({"id": "X9", "module": "Svc/Nope", "status": "pass"}) + "\n")
        code, out = run(
            run_checks.main,
            [
                "--root", str(root),
                "--dest", str(dest),
                "--modules-jsonl", str(modules_jsonl),
                "--extra-results", str(bogus),
                "--ref", "devel",
                "--commit", "abc1234def",
            ],
        )
        ids2 = {c["id"] for c in json.loads(summary_path.read_text())["checks"]}
        check("run_checks: unknown-module result dropped", code == 0 and "X9" not in ids2, out)

        rendered = run_checks.render_module_page(
            "Svc/Widget",
            [{"id": "Z1", "name": "Z", "category": "requirements", "status": "bogus"}],
            ref="devel",
            commit="abc1234def",
            generated_at="2026-01-01T00:00:00Z",
        )
        check(
            "render_module_page: unknown status sanitized to skip",
            "status-skip" in rendered and "status-bogus" not in rendered,
        )

        code, _ = run(
            run_checks.main,
            [
                "--root", str(root),
                "--dest", str(dest),
                "--modules-jsonl", str(modules_jsonl),
                "--gate",
            ],
        )
        check("run_checks: --gate exits 1", code == 1)

        # Tool results: the tool's checks replace the static ones and its checklist is published.
        tool = Path(tmp) / "tool"
        (tool / "Svc" / "Widget").mkdir(parents=True)
        (tool / "Svc" / "Widget" / "checklist.md").write_text("# Checklist\n")
        (tool / "Svc" / "Widget" / "checklist.json").write_text(
            json.dumps(
                {
                    "tool": {"version": "9.9"},
                    "summary": {"YES": 3, "NO": 1},
                    "items": [
                        {"id": "1.1", "status": "YES", "notes": []},
                        {"id": "4.5", "status": "NO", "notes": ["U5 fail"]},
                        {"id": "5.4", "status": "YES", "kind": "review", "notes": ["STALE: sources changed; re-review."]},
                    ],
                    "codeql": {
                        "ran": True,
                        "tool": "clang-tidy",
                        "autocode_findings": 4,
                        "suppressed": {"cpp/x": [{"file": "a.cpp", "line": 1}]},
                        "findings": {
                            "cpp/fprime/a": [],
                            "cpp/fprime/b": [
                                {"rule": "cpp/fprime/b", "file": "Svc/Widget/W.cpp", "line": 7, "message": "<bad>"},
                                {"rule": "cpp/fprime/b", "file": "Svc/Widget/W.cpp", "line": 9, "message": "m", "severity": "error"},
                                {"rule": "cpp/fprime/b", "file": "Svc/Widget/W.cpp", "line": 8, "message": "m", "severity": "low"},
                            ],
                        },
                    },
                    "checks": {
                        "U1": {"id": "U1", "category": "unit-testing", "status": "pass"},
                        "ZZ": {"id": "ZZ", "category": "not-a-category", "status": "pass"},
                    },
                }
            )
        )
        code, out = run(
            run_checks.main,
            [
                "--root", str(root), "--dest", str(dest), "--modules-jsonl", str(modules_jsonl),
                "--tool-results", str(tool), "--commit", "abc1234def", "--repo-url", "https://example.test/o/r/",
            ],
        )
        published = json.loads(summary_path.read_text())
        check(
            "run_checks: tool checks published",
            code == 0 and [c["id"] for c in published["checks"]] == ["U1"],
            out,
        )
        check(
            "run_checks: tool row counts recorded",
            published["checklist"]
            == {
                "rows": {"YES": 3, "NO": 1},
                "tool_version": "9.9",
                "items": [
                    {"id": "1.1", "status": "YES", "stale": False, "kind": ""},
                    {"id": "4.5", "status": "NO", "stale": False, "kind": ""},
                    {"id": "5.4", "status": "YES", "stale": True, "kind": "review"},
                ],
            },
        )
        check("run_checks: badge graded from the checklist rows", checks_summary_tier(published) == "silver")
        check(
            "run_checks: checklist published",
            (dest / "Svc" / "Widget" / "checklist" / "checklist.md").is_file()
            and "Component Development Checklist" in (summary_path.parent / "index.html").read_text(),
        )
        page = (summary_path.parent / "index.html").read_text()
        check(
            "run_checks: the page is the checklist rows, not the tool's checks",
            all(f"<code>{row}</code>" in page for row in ("1.1", "4.5", "5.4")) and "<code>U1</code>" not in page,
            page,
        )
        tidy = dest / "Svc" / "Widget" / "static-analysis"
        tidy_summary = json.loads((tidy / "summary.json").read_text())
        check(
            "run_checks: clang-tidy findings published per module and overall",
            tidy_summary
            == {
                "findings": 3,
                "by_severity": {"error": 1, "medium": 1, "low": 1},
                "worst": "error",
                "tier": "silver",
                "dismissed": 1,
                "label": "Static Analysis (Checklist) [clang-tidy]",
                "graded": True,
            }
            and "Svc/Widget/W.cpp:7" in (tidy / "index.html").read_text()
            and "&lt;bad&gt;" in (tidy / "index.html").read_text()
            and json.loads((dest / "static-analysis" / "summary.json").read_text())["findings"] == 3
            and (tidy / "index.html").read_text().index("W.cpp:9") < (tidy / "index.html").read_text().index("W.cpp:7"),
            tidy_summary,
        )
        link = '<a href="https://example.test/o/r/blob/abc1234def/Svc/Widget/W.cpp#L7"><code>Svc/Widget/W.cpp:7</code></a>'
        check(
            "run_checks: clang-tidy findings link to their source line, per module and overall",
            link in (tidy / "index.html").read_text() and link in (dest / "static-analysis" / "index.html").read_text(),
        )
        finding = {"file": "Svc/Widget/W.cpp", "line": 7}
        check(
            "run_checks: no source link without a repository, a commit, or a path inside the repository",
            all(
                "<a " not in text
                for text in (
                    run_checks.source_link(finding, "", "abc"),
                    run_checks.source_link(finding, "https://example.test/o/r", ""),
                    run_checks.source_link({"file": "/usr/include/x.h", "line": 1}, "https://example.test/o/r", "abc"),
                    run_checks.source_link({"file": "../x.h", "line": 1}, "https://example.test/o/r", "abc"),
                )
            )
            and run_checks.source_link({"file": "A b/<x>.hpp"}, "https://example.test/o/r", "abc")
            == '<a href="https://example.test/o/r/blob/abc/A%20b/%3Cx%3E.hpp"><code>A b/&lt;x&gt;.hpp:0</code></a>',
        )
        code, _ = run(
            run_checks.main,
            ["--root", str(root), "--dest", str(dest), "--modules-jsonl", str(modules_jsonl), "--tool-results", str(Path(tmp) / "none")],
        )
        check(
            "run_checks: stale clang-tidy results removed",
            not tidy.exists() and not (dest / "static-analysis").exists(),
        )
        check(
            "run_checks: stale checklist removed, static checks used",
            code == 0
            and not (dest / "Svc" / "Widget" / "checklist").exists()
            and "R1" in {c["id"] for c in json.loads(summary_path.read_text())["checks"]},
        )

        # SDD grades published: Widget has an SDD, Empty does not
        (root / "Svc" / "Empty").mkdir(parents=True)
        sdd_modules_jsonl = Path(tmp) / "sdd-modules.jsonl"
        sdd_modules_jsonl.write_text(
            json.dumps({"path": "Svc/Widget", "has_ut": True}) + "\n"
            + json.dumps({"path": "Svc/Empty", "has_ut": False}) + "\n"
        )
        code, _ = run(
            check_sdd.main,
            [
                "--root", str(root),
                "--dest", str(dest),
                "--modules-jsonl", str(sdd_modules_jsonl),
                "--ref", "devel",
                "--commit", "abc1234def",
            ],
        )
        check("check_sdd: exit 0", code == 0)
        sdd_summary = json.loads((dest / "Svc" / "Widget" / "sdd" / "summary.json").read_text())
        check("check_sdd: widget summary", sdd_summary["has_sdd"] and sdd_summary["tier"] in ("bronze", "silver"))
        check("check_sdd: sdd.md copied", (dest / "Svc" / "Widget" / "sdd" / "sdd.md").is_file())
        check(
            "check_sdd: rendered url",
            sdd_summary.get("rendered_url")
            == "https://fprime.jpl.nasa.gov/devel/Svc/Widget/docs/sdd/",
            str(sdd_summary.get("rendered_url")),
        )
        check(
            "check_sdd: doxygen links",
            sdd_summary.get("doxygen")
            == [{
                "name": "Svc::Widget",
                "url": "https://fprime.jpl.nasa.gov/devel/docs/reference/api/cpp/html/"
                       "class_svc_1_1_widget.html",
            }],
            str(sdd_summary.get("doxygen")),
        )
        sdd_page = (dest / "Svc" / "Widget" / "sdd" / "index.html").read_text()
        check("check_sdd: page rendered link", "rendered view" in sdd_page and "sdd.md" in sdd_page)
        check("check_sdd: page doxygen link", "class_svc_1_1_widget.html" in sdd_page)
        empty_summary = json.loads((dest / "Svc" / "Empty" / "sdd" / "summary.json").read_text())
        check(
            "check_sdd: missing SDD is bronze",
            empty_summary["tier"] == "bronze" and empty_summary["has_sdd"] is False,
        )
        check("check_sdd: no sdd.md when missing", not (dest / "Svc" / "Empty" / "sdd" / "sdd.md").exists())

        # Catalog picks up the checks summary
        code, _ = run(
            catalog.main,
            [
                "--dest", str(dest),
                "--modules-jsonl", str(modules_jsonl),
                "--ref", "devel",
                "--commit", "abc1234def",
            ],
        )
        check("catalog: exit 0", code == 0)
        index = (dest / "index.html").read_text()
        check("catalog: Checklist column", "<th class=\"cell\">Checklist</th>" in index)
        check("catalog: checks link", "Svc/Widget/checks/index.html" in index)
        cat = json.loads((dest / "catalog.json").read_text())
        entry = cat["modules"][0]
        check("catalog: checks entry", entry["checks"] is not None)
        check("catalog: checks tier", entry["tiers"]["checks"] == "silver", entry["tiers"]["checks"])
        check("catalog: sdd entry", entry["sdd"] is not None and entry["sdd"]["has_sdd"])
        check("catalog: sdd tier", entry["tiers"]["sdd"] == sdd_summary["tier"], entry["tiers"]["sdd"])
        check("catalog: overall is the lowest tier", entry["tiers"]["overall"] == "bronze", str(entry["tiers"]))
        module_page = (dest / "Svc" / "Widget" / "index.html").read_text()
        check("catalog: module page Checklist row", "<td>Checklist</td>" in module_page)
        check(
            "catalog: module page SDD row",
            "<td>Software Description Document</td>" in module_page
            and "sdd/index.html" in module_page,
        )
        check(
            "catalog: module page rendered SDD link",
            "https://fprime.jpl.nasa.gov/devel/Svc/Widget/docs/sdd/" in module_page,
        )
        check(
            "catalog: module page Doxygen row",
            "<td>API Documentation (Doxygen)</td>" in module_page
            and "class_svc_1_1_widget.html" in module_page,
        )


def main() -> int:
    tests = [
        test_fpp_parsing,
        test_requirements_parsing,
        test_requirement_checks,
        test_design_checks,
        test_implementation_checks,
        test_static_analysis_check,
        test_unit_testing_checks,
        test_build_level_checks_offline,
        test_checklist_tier,
        test_sdd_grading,
        test_doxygen_mapping,
        test_run_checks_and_catalog,
    ]
    for test in tests:
        try:
            test()
        except Exception:  # noqa: BLE001
            print(f"FAIL {test.__name__} raised:")
            traceback.print_exc()
            FAILURES.append(test.__name__)
    if FAILURES:
        print(f"\n{len(FAILURES)} failure(s): {', '.join(FAILURES)}")
        return 1
    print("\nAll tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
