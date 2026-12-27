# Zippto Night Owl — One-Page CFO Decision Memo

**PDF Version:** [`reports/CFO_Memo.pdf`](CFO_Memo.pdf) *(1 page, executive layout with embedded charts)*  
**TO:** Chief Financial Officer, Zippto | **FROM:** Data Analytics Team | **DATE:** 22 Nov 2026  
**Decision:** **MODIFY** — Kill unconditional free night delivery (restore ₹25 fee), keep Bengaluru, optimize Mumbai, pause/consolidate Hyderabad & Gurugram.

## 1. Executive Summary
Night delivery (00:00–04:00 IST) captures **16.89%** of post-launch orders (`29,343`, **85.72%** repeat rate) but loses **₹-631,513.43** over 8 weeks (**₹-21.52/order**; **₹-24.36/order** after refund margin clawback). Do **not** expand or roll out free delivery, and do **not** shut down blindly — **Bengaluru is already profitable at ₹25 fee (`₹+7.90/order`, `₹+75,430.20/8 wks`)**.

## 2. Three Decisive Pieces of Evidence
1. **Fixed-Cost & Basket Squeeze:** Net revenue ₹113.71 − Rider ₹58.00 − Packaging ₹7.00 − Store ₹70.23 = **₹-21.52/order** (vs Day **₹+97.17**). Average volume is **32.75 ord/SN** vs **47.2** blended break-even (**37.1** @ ₹25 fee). Only 1/16 stores (`SBEN01`) is profitable.
2. **Free-Delivery Novelty Collapse & Margin Loss:** Headline 8-week lift (**+14.85%**, `p=1.64e-10`) decayed at **-4.26 pp/week** (`p<0.0001`) to **-0.03%** in Week 16 (`p=0.9940`). Free delivery failed to move conversion (+1.67%, `p=0.38`) or AOV (+0.21%, `p=0.71`), destroying **₹-524,050.25** / 8 wks (**₹-3.41M/yr**) in variable CM.
3. **SLA Illusion, Refunds & Zero Halo:** Night refund GMV rate is **2.72%** vs Day **1.81%** (1.50×). Actual delivery time is **12.51 min** vs **9.12 min** (+37.2% slower; headline on-time looks higher only because SLA widened 10m→15m). Day orders show no halo (`+0.95%`, `p=0.28`).

## 3. City-Wise Policy Matrix (8 Weeks, Projected @ ₹25 Fee)
| City | Actual Ord/SN | Actual CM/Ord | 100% ₹25 Fee CM (8 wks) | 100% ₹25 Fee CM/Ord | Policy |
| --- | ---: | ---: | ---: | ---: | --- |
| **Bengaluru** | 44.96 | ₹-1.77 | **+₹75,430** | **+₹7.90** | **Keep @ ₹25 fee** |
| **Mumbai** | 40.06 | ₹-9.41 | −₹6,086 | −₹0.74 | **Hold & Optimize (60d)** |
| **Gurugram** | 23.39 | ₹-50.65 | −₹226,502 | −₹47.92 | **Pause / Consolidate** |
| **Hyderabad** | 22.59 | ₹-52.14 | −₹210,871 | −₹43.85 | **Pause / Consolidate** |

## 4. Risks & 30/60/90-Day Plan
- **Risks:** Fee-removal churn, SUTVA/rider slack in user-level A/B, minor pre-launch conversion A/A gap (+1.05 pp, `p=0.0017`), unmodeled refund/cancel costs, and market-exit risk in Hyderabad/Gurugram.
- **Days 1–30:** Sunset ₹0 free delivery & unbundled `NIGHT15` promo.
- **Days 15–45:** Keep Bengaluru @ ₹25 fee; consolidate Hyderabad & Gurugram (4→1–2 hubs or pause 02:00–04:00).
- **Days 30–60:** Test minimum-order free delivery (₹649+ AOV) and night fulfillment QA (refund rate `<2.0%`).
- **Days 60–90:** Stage-gate review (Mumbai ≥38 ord/SN, CM `>+₹5/ord`).
