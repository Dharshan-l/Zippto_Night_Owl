"""Exhaustive AppTest for the redesigned full-width Zippto Night Owl BI dashboard."""
from __future__ import annotations

from streamlit.testing.v1 import AppTest

APP = r"C:\Users\HP\.gemini\antigravity\scratch\zippto_night_owl\app\streamlit_app.py"
PAGES = [
    "Executive Overview",
    "Night vs Day",
    "City Analytics",
    "Customer Analytics",
    "Delivery Performance",
    "Experiment Analysis",
    "Demand Forecast",
    "Ask the Data",
]


def main() -> None:
    at = AppTest.from_file(APP, default_timeout=45)
    at.run()
    assert len(at.exception) == 0, [e.message for e in at.exception]

    # Check ZERO raw HTML/SVG code blocks leaked into rendered elements
    assert len(at.code) == 0, f"Unexpected raw code block(s) rendered: {[c.value[:80] for c in at.code]}"

    print("=== 1. ALL 8 PAGES RENDER TEST ===")
    for pg in PAGES:
        at.sidebar.button(key=f"nav_{pg}").click().run()
        assert len(at.exception) == 0, f"Exception on {pg}: {[e.message for e in at.exception]}"
        assert len(at.code) == 0, f"Raw code block leak on {pg}!"
        print(f"  [PASS] {pg}")

    print("\n=== 2. KPI ACCURACY CHECKS ===")
    at.sidebar.button(key="nav_Executive Overview").click().run()
    md = " ".join(m.value for m in at.markdown)
    for tok in ["173,726", "97.00M", "95.12M", "558.37", "+77.13", "16.89%", "84.40%", "68.90%"]:
        assert tok in md, f"Missing KPI {tok} on Executive Overview (W9-W16)!"
    print("  [PASS] Executive Overview W9-W16 KPIs exact match")

    at.sidebar.selectbox(key="f_window").set_value("All 16 Weeks (W1–W16)").run()
    assert "316,981" in " ".join(m.value for m in at.markdown)
    print("  [PASS] All 16 Weeks Q1 = 316,981 exact match")

    at.sidebar.selectbox(key="f_window").set_value("Since Launch (W9–W16)").run()
    at.sidebar.radio(key="f_period").set_value("Night").run()
    mdn = " ".join(m.value for m in at.markdown)
    for tok in ["29,343", "475.08", "-21.52", "85.72%", "80.31%", "100.00%"]:
        assert tok in mdn, f"Missing Night KPI {tok}!"
    print("  [PASS] Night W9-W16 KPIs exact match (-21.52, 85.72%, 80.31%)")

    print("\n=== 3. FILTER & EMPTY-STATE TESTS ===")
    at.sidebar.multiselect(key="f_cities").set_value(["Hyderabad"]).run()
    at.sidebar.selectbox(key="f_exp").set_value("control").run()
    at.sidebar.button(key="nav_City Analytics").click().run()
    assert len(at.exception) == 0
    print("  [PASS] Filtered City Analytics (Hyderabad + Night + control)")

    at.sidebar.selectbox(key="f_window").set_value("Custom Weeks").run()
    at.sidebar.slider(key="f_wk_slider").set_value((1, 8)).run()
    at.sidebar.button(key="nav_Executive Overview").click().run()
    assert len(at.exception) == 0
    assert any("No matching orders" in m.value for m in at.markdown)
    print("  [PASS] Empty-state guard renders cleanly (0 exceptions)")

    print("\n=== 4. ASK THE DATA CHAT & AUTO-CHARTS ===")
    at.sidebar.button(key="nav_Ask the Data").click().run()
    at.button(key="ask_sug_1").click().run()
    assert len(at.exception) == 0
    at.chat_input[0].set_value("What is Zippto stock price next year?").run()
    assert len(at.exception) == 0
    assert len(at.warning) >= 1
    print("  [PASS] Ask the Data buttons, auto-charts, and unsupported refusal")

    print("\n=== 5. EXPERIMENT & FORECAST NUMBERS ===")
    at.sidebar.button(key="nav_Experiment Analysis").click().run()
    mde = " ".join(m.value for m in at.markdown)
    assert "+14.85%" in mde and "-0.03%" in mde and "Do Not Roll Out" in mde
    at.sidebar.button(key="nav_Demand Forecast").click().run()
    mdf = " ".join(m.value for m in at.markdown)
    assert "14,272" in mdf and "3,568" in mdf and "3.24%" in mdf
    print("  [PASS] Experiment Analysis & Demand Forecast exact numbers verified")

    print("\nALL REDESIGNED ENTERPRISE BI TESTS PASSED (0 EXCEPTIONS, 0 RAW CODE LEAKS)!")


if __name__ == "__main__":
    main()
