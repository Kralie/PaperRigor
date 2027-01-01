"""Regression for the browser closure status presentation."""
import re, json, shutil, subprocess
from paperrigor.webapp import WORKBENCH_HTML

def test_closure_status_mapping_matches_backend_and_never_green_unknown():
    expected = {"verified_exact":"ok","verified_section_changed":"ok","verified_substantiated_rebuttal":"ok","verified_closed":"ok","abstained_non_textual":"P2","abstained_no_quote_provided":"P2","abstained_manual_check":"P2","missing":"P0","failed_phantom_edit":"P0","failed_unchanged_section":"P0","failed_no_v2_change":"P0","placeholder_incomplete":"P1","warning_quote_drift":"P1","warning_unsubstantiated_rebuttal":"P1","unknown":"P1"}
    m = re.search(r"function closureStatusClass\(vs\) \{.*?\n\}", WORKBENCH_HTML, re.S)
    assert m and "const pillCls = closureStatusClass(vs);" in WORKBENCH_HTML
    if shutil.which("node"):
        script = m.group() + "\nconst exp=" + json.dumps(expected) + ";for(const [s,c] of Object.entries(exp)){if(closureStatusClass(s)!==c)process.exit(1)}"
        subprocess.run(["node","-e",script],check=True)
    assert 'summary.verified_closed === summary.total_comments' in WORKBENCH_HTML
    assert "Closure not fully verified; manual check required." in WORKBENCH_HTML
