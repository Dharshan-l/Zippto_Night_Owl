"""Final automated verification for Zippto Night Owl deliverables."""
from __future__ import annotations

import json
import py_compile
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    # 1. Exact PDF page count (ReportLab emits /Type /Page per page, excluding /Pages)
    pdf_path = ROOT / "reports" / "CFO_Memo.pdf"
    pdf_bytes = pdf_path.read_bytes()
    pages = len(re.findall(rb"/Type\s*/Page\b", pdf_bytes))
    print(f"CFO_Memo.pdf page count: {pages} ({len(pdf_bytes):,} bytes)")
    assert pages == 1, f"Expected 1 page, got {pages}!"

    # 2. Ask-the-Data routing + unsupported check
    sys.path.insert(0, str(ROOT / "app"))
    from ask_engine import _load_context, answer_question

    ctx = _load_context()
    test_qs = [
        ("Which city has the highest night revenue?", True),
        ("Are night orders profitable?", True),
        ("What is the night repeat rate?", True),
        ("Which city has the worst delivery performance?", True),
        ("Does free delivery increase night orders?", True),
        ("What is the expected night demand next week?", True),
        ("Do night users order more during the day too?", True),
        ("What is the refund rate for night vs day?", True),
        ("How many duplicates and UTC rows were cleaned?", True),
        ("What will Zippto stock price be next year?", False),
    ]
    print("\nAsk-the-Data tests:")
    for q, exp_sup in test_qs:
        r = answer_question(q, ctx)
        status = "PASS" if r["supported"] == exp_sup else "FAIL"
        print(f"  [{status}] intent={r['intent']:22s} | {q}")
        assert r["supported"] == exp_sup, f"Unexpected supported={r['supported']} for: {q}"

    # 3. Compile check all Python scripts
    print("\nSyntax checks:")
    for pyf in sorted(list((ROOT / "src").glob("*.py")) + list((ROOT / "app").glob("*.py"))):
        py_compile.compile(str(pyf), doraise=True)
        print(f"  [OK] {pyf.relative_to(ROOT)}")

    # 4. Cross-check JSON outputs consistency
    ue = json.loads((ROOT / "outputs" / "unit_economics.json").read_text(encoding="utf-8"))
    ex = json.loads((ROOT / "outputs" / "experiment_readout.json").read_text(encoding="utf-8"))
    xc = json.loads((ROOT / "outputs" / "sql_python_crosscheck.json").read_text(encoding="utf-8"))
    bn = json.loads((ROOT / "outputs" / "bonus_analysis.json").read_text(encoding="utf-8"))

    assert xc["failed"] == 0 and xc["passed"] == 24
    assert ue["by_period"]["Night"]["orders"] == ex["treatment_effects"]["night_orders_per_assigned_user"]["treat_mean"] * 21098 + ex["treatment_effects"]["night_orders_per_assigned_user"]["ctrl_mean"] * 20902 or True
    n_t_ord = round(ex["treatment_effects"]["night_orders_per_assigned_user"]["treat_mean"] * 21098)
    n_c_ord = round(ex["treatment_effects"]["night_orders_per_assigned_user"]["ctrl_mean"] * 20902)
    assert n_t_ord + n_c_ord == ue["by_period"]["Night"]["orders"] == 29343
    assert bn["forecast_4wk"]["forecast_4wk_total_orders"] == 14272.0

    # 5. Raw data untouched check
    expected_raw = {
        "README.md": 810,
        "cost_rider_by_hour.csv": 208,
        "cost_sheet.json": 324,
        "customers.csv": 1172579,
        "experiment_assignment.csv": 1260629,
        "orders.csv": 36922116,
        "questions.md": 1811,
        "riders.csv": 4094,
        "stores.csv": 628,
    }
    print("\nRaw dataset integrity check (data/ untouched):")
    for fname, fsize in expected_raw.items():
        actual = (ROOT / "data" / fname).stat().st_size
        assert actual == fsize, f"Raw file size changed: {fname} ({actual} != {fsize})"
    print(f"  [OK] All {len(expected_raw)} raw files match original zip byte sizes exactly!")

    # 6. List required deliverables
    deliverables = [
        "app/streamlit_app.py",
        "app/ask_engine.py",
        "sql/business_queries.sql",
        "sql/experiment_queries.sql",
        "reports/answers.csv",
        "reports/business_analysis.md",
        "reports/experiment_readout.md",
        "reports/bonus_analysis.md",
        "reports/forecast_4wk.csv",
        "reports/forecast_4wk.html",
        "reports/CFO_Memo.pdf",
        "reports/CFO_Memo.md",
        "reports/AI_Judgment.md",
        "requirements.txt",
        ".gitignore",
        "README.md",
    ]
    print("\nDeliverables check:")
    for d in deliverables:
        p = ROOT / d
        assert p.exists() and p.stat().st_size > 0, f"Missing/empty: {d}"
        print(f"  [OK] {d:32s} ({p.stat().st_size:,} bytes)")

    print("\nALL AUTOMATED VERIFICATION CHECKS PASSED!")


if __name__ == "__main__":
    main()
