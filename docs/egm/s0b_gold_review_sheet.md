# S0b gold review sheet (user decides every row)

Status: evidence only. No gold CSV was edited. Every row needs your decision.
Run used for predictions: `benchmark_47b841cb5e1e47c6919f94b59d80c47c.json` (Text = `plain_text`, Vector = `vector`, Graph = `graph`).

## Gold-change policy (quoted from data/corpora/README.txt)

- Duration definition: "execution_months is numeric ... A blank means no separate execution duration is stated."
- 2026-12-14: "Filings that do not clearly distinguish a completion window from tenure were not relabelled."
- 2026-12-10 (SEPC 106542042): "added to the key as results_or_order_book (order-book press release, no single order value)."

## Draft event policy (for you to accept or edit)

- PPA (power purchase agreement): `new_order` only if the filing states a contract award with a value or capacity; tariff per unit is not an order value, so `value_inr` stays blank unless a total is stated. Tenure goes to `contract_period`.
- LOI (letter of intent): not an awarded order; `event = other` until an LoA/PO is filed.
- LoA (letter of award) or PO with a stated amount: `new_order`; `value_inr` = stated INR, or the stated foreign amount converted at a rate you confirm.
- L1 (lowest bidder / selected bidder): `other`, unless the filing is an award.
- Order-book press release or quantity update with no single order value: `results_or_order_book`, `value_inr` blank.
- Execution months only when a completion window is stated; tenure years are not copied into `execution_months` (README 2026-12-14).

## Group A: FX rows (10)

Currency column from evaluation_key_fields.csv; FX rate not provided. Rates are in data/corpora/fx_rates_inr.csv but none is proposed here: user to confirm rate and date.

### A1. SUBEXLTD, seq 106528782 (finding27f), PDF 106528782.pdf
- Gold: new_order; value_inr blank; execution_months blank; currency USD; contract_period 3 years.
- Predicted: Text new_order, 113175000, 36 mo; Vector same; Graph same.
- Passage: "Around USD 1.25 Million"; "The contract spans a period of 3 years."
- FX: USD 1.25M at rate R on date D (user to confirm rate and date).
- Proposed options: (a) keep gold blank value; (b) value_inr = 1.25M x R; execution months stay blank (3 years is tenure).
- User decision (2026-12-16): (b) fill at fx_rates_inr.csv filing-date rate; value_inr = 113175000 (USD 1.25M x 90.54 on 2026-02-10). Applied in v5.0.5.

### A2. STLTECH, seq 106761659 (finding27f), PDF 106761659.pdf
- Gold: new_order; value_inr blank; execution_months blank; currency USD; contract_period 3 years.
- Predicted: Text, Vector, Graph all new_order, 27472320000, no months.
- Passage: "Approximately USD 288 Million"; "can be extended by further two years with".
- FX: USD 288M at rate R on date D (user to confirm rate and date).
- Proposed options: (a) keep blank value; (b) value_inr = 288M x R.
- User decision (2026-12-16): (b) fill at fx_rates_inr.csv filing-date rate; value_inr = 27472320000 (USD 288M x 95.39 on 2026-08-29). Applied in v5.0.5.

### A3. HLEGLAS, seq 106773997 (finding27f), PDF 106773997.pdf
- Gold: new_order; value_inr blank; execution_months blank; currency Euro.
- Predicted: Text, Vector, Graph all new_order, 2264386599.6 (needs_review). This implies about 110.13 INR per EUR (derived from the prediction, not verified).
- Passage: "awarded to HST is valued at approx. Euro 20.56 million."
- FX: EUR 20.56M at rate R on date D (user to confirm rate and date).
- Proposed options: (a) keep blank value; (b) value_inr = 20.56M x R.
- User decision (2026-12-16): (b) fill at fx_rates_inr.csv filing-date rate; value_inr = 2264386600 (EUR 20.56M x 110.135535 on 2026-09-08). Applied in v5.0.5.

### A4. SEAMECLTD, seq 106471487 (finding27d), PDF 106471487.pdf
- Gold: other; value_inr blank; execution_months blank; currency USD.
- Predicted: Text, Vector, Graph all other, 293345000 (about 90.26 INR per USD, derived).
- Passage: "The Lumpsum total value of the Letter of Award is approximately USD 3.25 million exclusive of GST."
- FX: USD 3.25M at rate R on date D (user to confirm rate and date).
- Proposed options: (a) keep other with blank value; (b) event = new_order (LoA rule) and value_inr = 3.25M x R.
- User decision: ____

### A5. SEAMECLTD, seq 106862702 (finding27e), PDF 106862702.pdf
- Gold: other; value_inr blank; execution_months 5; currency USD.
- Predicted: Text, Vector other, 347541000; Graph other, 347541000 (st=other).
- Passage: "The total value of the Letter of Award is USD 3.7 million exclusive of GST."
- FX: USD 3.7M at rate R on date D (user to confirm rate and date).
- Note: gold execution_months 5 has no passage in the extracted text; please check it.
- Proposed options: (a) keep other, blank value; (b) event = new_order and value_inr = 3.7M x R; keep or blank execution_months after check.
- User decision: ____

### A6. POWERMECH, seq 106849534 (finding27d), PDF 106849534.pdf
- Gold: new_order; value_inr 4920000000; execution_months 20; currency USD.
- Predicted: Text, Vector, Graph all new_order, value None, execution 20, currency INR, needs_review.
- Passage: "Main work: USD 40,982,353 equivalent to ~ INR 386,87 Crores (excluding taxes)"; "Optional work: USD 11,136,756 equivalent to ~ INR 105.13 Crores".
- FX: filing states INR equivalents (386.87 + 105.13 = 492.00 crore); no rate proposed.
- Proposed options: (a) keep gold 4920000000 (equals the filing's INR total); (b) recompute at a rate you confirm.
- User decision: ____

### A7. HFCL, seq 106462445 (finding27f), PDF 106462445.pdf
- Gold: new_order; value_inr 6561000000; execution_months blank; currency USD.
- Predicted: Text, Vector, Graph all new_order, 6562022400, currency USD.
- Passage: "worth ~USD 72.96 million (equivalent to ~INR 656.10 crore)".
- FX: filing states the INR equivalent; difference from prediction is 1,022,400 INR.
- Proposed options: (a) keep gold 6561000000 (filing INR figure); (b) value_inr = 72.96M x R (user rate).
- User decision: ____

### A8. NEWGEN, seq 106611968 (finding27e), PDF 106611968.pdf
- Gold: new_order; value_inr 144700000; execution_months 42; currency GBP; contract_period 3.5 years.
- Predicted: Text new_order, value None, 42 mo; Vector and Graph new_order, 145040961.74, 42 mo.
- Passage: "The aggregate value of the aforesaid Agreement is GBP £1,125,608"; "(Conversion rate: - 1 GBP = INR 128.58)"; "Converted Value in INR- i.e. Rs. 14.47".
- FX: filing rate 1 GBP = INR 128.58 (filing-stated; user to confirm it is the rate to use and its date).
- Note: execution_months 42 (3.5 years) equals the stated tenure; under the 2026-12-14 README line, check whether the filing states a completion window.
- Proposed options: (a) keep 144700000; (b) recompute at confirmed rate; (c) execution_months blank if 42 is tenure only.
- User decision: ____

### A9. IONEXCHANG, seq 106528761 (finding27f), PDF 106528761.pdf
- Gold: new_order; value_inr 17300000000; execution_months blank; currency OMR; contract_period 20 years.
- Predicted: Text new_order, 17300000000 (needs_review); Vector same, ok; Graph new_order, 17297967201.32 (OMR, ok).
- Passage: "aggregating to OMR 73.46 Million for a period of twenty years"; "(approximately INR 1,730 crores for twenty years)".
- FX: filing states INR 1,730 crore; no rate proposed.
- Proposed options: (a) keep gold 17300000000 (filing INR figure); (b) recompute at confirmed OMR rate.
- User decision: ____

### A10. SAIPARENT, seq 106646041 (finding27f), PDF 106646041.pdf
- Gold: new_order; value_inr 1045000000; execution_months blank; currency USD; contract_period 10 years.
- Predicted: Text new_order, 1052700000, 120 mo; Vector and Graph new_order, 1052700000, no months.
- Passage: "received a Purchase order valued at USD 11 million at an exchange rate of Rs.95/- (Rs. 104.50 Crores)."
- FX: filing uses Rs 95 per USD (filing-stated; user to confirm the rate to use and its date).
- Note: Text predicts 120 months, which matches the 10-year tenure, not a completion window.
- Proposed options: (a) keep gold 1045000000 (filing Rs 104.50 crore); (b) recompute at confirmed rate.
- User decision: ____

## Group B: event-policy rows (8)

### B1. SEPC, seq 106542042 (finding27d), PDF 106542042.pdf
- Gold: results_or_order_book; value_inr blank; execution_months blank.
- Predicted: Text, Vector, Graph all results_or_order_book, value 104550000000 (order-book total).
- Passage: "strengthening of the consolidated order book to ₹10,455 crore as on December 31, 2025".
- Proposed options: (a) keep blank value (per 2026-12-10 README line); (b) value_inr = 104550000000 (not recommended: it is a book total, not an order value).
- User decision: ____

### B2. SEPC, seq 106525138 (finding27e), PDF 106525138.pdf
- Gold: new_order; value_inr blank; execution_months blank.
- Predicted: Text, Vector, Graph all other, value None, needs_review.
- Passage: "Sub: General Update – Receipt of Letter of Intent (LOI) from Telecommunications"; "has received a letter of intent (LOI) Ref:".
- No value in the extracted text.
- Proposed options: (a) event = other (LOI rule); (b) keep new_order with blank value.
- User decision: ____

### B3. BCLIND, seq 106746556 (finding27d), PDF 106746556.pdf
- Gold: results_or_order_book; value_inr blank; execution_months blank; qty field "2.35 cr. litres and 2.02 cr. litres".
- Predicted: Text new_order (empanelment), Vector and Graph new_order (other), value None.
- Passage: "has received an additional allocation of 2.35 cr. litres and 2.02 cr. litres respectively from Oil Marketing Companies (OMCs)".
- No value in the extracted text.
- Proposed options: (a) keep results_or_order_book (quantity update, no value); (b) event = new_order with blank value (allocation rule).
- User decision: ____

### B4. ACMESOLAR, seq 106862970 (finding27d), PDF 106862970.pdf
- Gold: new_order; value_inr blank; execution_months blank; currency Rs; tenure 25 years.
- Predicted: Text other, None (needs_review); Vector new_order, 2.76 (tariff read as value, wrong); Graph other, None.
- Passage: "a Power Purchase Agreement (PPA) with Rewa Ultra Mega Solar Limited (RUMSL)"; "Project tenure – 25 years from the date of signing of PPA"; "project, at a tariff of Rs. 2.764 per unit."
- Proposed options: (a) keep new_order with blank value (PPA rule, capacity 220 MW); (b) event = other (tariff contract, no order value).
- User decision: ____

### B5. ACMESOLAR, seq 106833479 (finding27e), PDF 106833479.pdf
- Gold: new_order; value_inr blank; execution_months blank; currency Rs; tenure 25 years.
- Predicted: Text other, None; Vector new_order, 4.37 (tariff read as value, wrong); Graph other, None.
- Passage: "a Power Purchase Agreement (PPA) with NTPC Limited (NTPC) for a Firm and"; "for a contract capacity of 400 MW under NTPC's FDRE Tranche 01."; "Project tenure – 25 years from the date of SCSD".
- Proposed options: (a) keep new_order with blank value (PPA rule); (b) event = other.
- User decision: ____

### B6. ZAGGLE, seq 106592501 (finding27e), PDF 106592501.pdf
- Gold: new_order; value_inr blank; execution_months 36; contract_period 3 years.
- Predicted: Text, Vector, Graph all other, value None, no months.
- Passage: no order value found in the PDF text. The executed-within-3-years wording and "Zaggle shall provide Zaggle Save ... to The Federal Bank Limited" come from the gold source_quote and PDF text respectively; the completion-window quote was not found in the PDF text.
- Proposed options: (a) keep new_order, blank value; execution_months 36 kept only if the completion window is confirmed (README 2026-12-14); (b) event = other if no value and no award figure is confirmed.
- User decision: ____

### B7. IRB, seq 106489266 (finding27e), PDF 106489266.pdf
- Gold: other; value_inr blank; execution_months blank; currency Rs; tenure 20 years.
- Predicted: Text and Vector new_order, 30870000000 (stage empanelment); Graph new_order, 30870000000 (needs_review).
- Passage: "regarding receipt of Letter of Award from National Highways Authority of India (NHAI) for the project"; "The Trust to pay upfront Bid Concession Fee of Rs. 3,087 Crores to NHAI for"; "revenue-linked Concession Period of 20 years."
- Note: Rs 3,087 crore is a fee payable by the Trust, not an order value.
- Proposed options: (a) keep other, blank value (LoA is an award; the fee is not a value); (b) event = new_order (LoA rule) with blank value; (c) value_inr = 30870000000 (not recommended).
- User decision: ____

### B8. DENTA, seq 106851925 (finding27e), PDF 106851925.pdf
- Gold: results_or_order_book; value_inr blank; execution_months blank.
- Predicted: Text other, None; Vector other, 7824440000; Graph new_order, 655660000 (INR, ok).
- Passage: "Robust current order book of Rs 7,824.44 million"; "Order Book Stands at ₹7,824 Million, with Continued Focus on Execution".
- Proposed options: (a) keep results_or_order_book, blank value; (b) value_inr from order-book total (not recommended).
- User decision: ____

## Passage check

- All 18 rows had a source passage in the PDF text, except ZAGGLE (B6), where no order value could be found in the extracted PDF text (see the note under B6).
- Text extracted with pypdf from pdf_files/<seq_id>.pdf. No fontTools installed; extraction still worked.
