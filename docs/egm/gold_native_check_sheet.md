# Gold native-INR arithmetic check (J2, read-only)

Spec: [v5.0.11_native_schema_x2_x5.md](specs/v5.0.11_native_schema_x2_x5.md), job J2. Read-only: no gold, code or other file changed.

Scope: 14 tickers (DEVIT, ARFIN, RVNL, SOUTHWEST, JWL, TEXRAIL, INNOVISION, KNRCON, SIGNPOST, BCPL, VASCONEQ, RELTD, CEIGALL, SOLARWORLD) expand to 20 seq_ids in `evaluation_key.csv`, all with a non-blank `value_inr`. Also covered: the 4 `new_order` rows with a set `value_inr` and `currency_iso` none (106485155, 106667850, 106735931, 106869375), all inside the 20.

Method: PDFs read with pypdf (`data/corpora/pdf_files/<seq_id>.pdf`), page numbers as printed in the PDF. All 20 PDFs have a text layer, except the RVNL annexure page noted below. Amounts compared to `value_inr` at the printed scale (1 crore = 1e7, 1 lakh = 1e5).

Verdict counts: agrees 16, currency unknown 3, no amount printed 1, disagrees 0.

Seq_ids that disagree: none. The kill rule (more than 5 real disagreements) is not triggered.

| seq_id | ticker | value_inr in key | amount and currency as printed (page) | verdict | proposed contract_value | proposed currency | decision |
|---|---|---|---|---|---|---|---|
| 106474941 | DEVIT | 69700000 | "approx. Rs. 6.97 crores" (p2, item g); "Contract Value: Approximately ₹6.97 crores" (p1) | agrees | 69700000 | INR | |
| 106479410 | SOLARWORLD | 7253300000 | "Approximately INR 725.33 Cr. (Incl. Taxes)" (p2, Order Value) | agrees | 7253300000 | INR | |
| 106485155 | DEVIT | 19000000 | "approx. 1.90 Cr." (p2, item g); no currency symbol printed | currency unknown | 19000000 | (blank) | |
| 106492726 | RELTD | 2250000000 | "Estimated project capital expenditure of approx. Rs 225 Crore" (p2, item 7); the Rs 2.95/unit tariff is not a contract amount | agrees | 2250000000 | INR | |
| 106492808 | TEXRAIL | 29600000 | "order of Rs. 2.96 crores" and "Rs. 2.96 crores (excluding taxes)" (p1, item 7) | agrees | 29600000 | INR | |
| 106536501 | TEXRAIL | 234500000 | "Rs. 23.45 crores (excluding taxes)" (p2, item 7); p1 headline ₹27.67 crore incl. GST, ₹23.45 crore excl. GST | agrees (excl. GST basis) | 234500000 | INR | |
| 106537892 | KNRCON | 21630700000 | "2,163.07" under "Bid Project Cost/Bid Price (Rs. In Crores)", Hybrid Annuity (p1) | agrees | 21630700000 | INR | |
| 106542690 | SIGNPOST | 4500000000 | "Gross advertising revenue of approx. Rs. 450 crores over the concession tenure" (p2, item 7); ₹16.38 crore/yr fixed revenue is not used | agrees | 4500000000 | INR | |
| 106567172 | CEIGALL | 13690000000 | "combined EPC value ... approximately Rs. 1,369/- crore (inclusive of GST)" (p3); p2 item 7 gives Rs. 772 cr + Rs. 597 cr (incl. GST) | agrees (incl. GST) | 13690000000 | INR | |
| 106571707 | CEIGALL | 6030000000 | "Rs. 603.00 Crore (Bid Cost)" (p2, item 7; p3 "Valued at Rs 603 crore") | agrees | 6030000000 | INR | |
| 106578654 | RVNL | 2424986547.22 | "Cost of work is Rs 242,49,86,547.22/-" (Rs 242 crore 49 lakh 86 thousand 547.22) (p2) | agrees | 2424986547.22 | INR | |
| 106656141 | BCPL | 47230000 | "Rs 4.72 crores (Incl. GST)" (p2, Annexure table and item 14); press release on p3: "Rs.47.23 million". Key matches 47.23 million. The 4.72 crore figure is 0.06% lower, outside the 0.05% tolerance used by J4 | agrees (rounding note) | 47230000 | INR | |
| 106644023 | INNOVISION | 365729635 | "36,57,29,635/- (Rupees Thirty Six Crores Fifty Seven Lacs Twenty Nine Thousand and Six Hundred Thirty Five only)" (p2, item 7) | agrees | 365729635 | INR | |
| 106667850 | ARFIN | 3000000000 | "valued at approximately t 300 Crores (inclusive of GST)" (p2). The currency glyph extracts as "t", so the symbol cannot be confirmed from the text layer | currency unknown | 3000000000 | (blank) | |
| 106674452 | JWL | 2643200000 | "valued at Rs. 122.88 crore" and "valued at Rs. 141.44 crore" (two LoIs, p2); summed 264.32 crore matches the headline "Over Rs. 264 Crore" (p1) | agrees (sum of two orders) | 2643200000 | INR | |
| 106735931 | SOUTHWEST | 66400000 | "aggregate value of work including GST is ~ 6.64 Crores" (p1); no currency symbol printed | currency unknown | 66400000 | (blank) | |
| 106792568 | VASCONEQ | 6607900000 | "Rs. 660.79/- (Rupees Six Hundred & Sixty Crore and Seventy-Nine lakhs only) (Including Taxes)" (p1, p2) | agrees (incl. taxes) | 6607900000 | INR | |
| 106802104 | SOLARWORLD | 787500000 | "Order Value Rs. 78.75 Crore (Incl. taxes)" (p2); basic order value Rs. 75.00 crore, total Rs. 78.75 crore incl. 5% IGST | agrees (incl. taxes) | 787500000 | INR | |
| 106869375 | RVNL | 865800000 | No amount printed. p1 (LAC from NMDC) gives no value. p2 annexure has 5 images and no text layer, so its table cannot be read | no amount printed | (none; key value not found in the readable text) | (blank) | |
| 106869659 | VASCONEQ | 1950000000 | "Letter of Intent amounting to Rs. 195.00 Crore (excluding taxes)" (p1, p2) | agrees (excl. taxes) | 1950000000 | INR | |

Notes for the decision:
- Three rows (106485155, 106667850, 106735931) match in amount but print no currency symbol or a garbled one, so the currency is not confirmed. The `Cr.` / `Crores` unit is Indian, which suggests INR, but this sheet does not decide it.
- 106869375: the key value 865800000 is not supported by any readable text in the PDF. Check the image-only annexure before keeping this value.
- Tax basis differs between rows (incl. GST, incl. taxes, excl. taxes). The key appears to use the figure the filing labels as the order or contract value. Check this when `contract_value` is filled in.
- No gold was changed. The `Decision` column is for the user.
