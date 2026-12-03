# Electricity Workbook Inspection

## Workbook overview

- **File:** `dataset/raw/Electricity_Bills_Jan2025_Oct2026.xlsx`
- **Format / size:** Excel `.xlsx`, 34,771 bytes
- **SHA-256 at inspection:** `6156b66960af188681f5d6ff3bba9cbc3ac38f37e6fb7d8eaa45ff91191ae397`
- **Inspection date:** 2026-12-02
- **Worksheets:** 4, all visible
- **Workbook structures:** No Excel tables, external links, or defined names. Two charts are embedded on the `Charts` sheet.

The original workbook was opened read-only for inspection and was not edited. Values and notes below describe what is in this workbook; they are not independent verification against the original utility bills. The workbook says its source material was 27 bill photographs in two archives, representing 21 distinct monthly bills, but those photographs/archives were not available for comparison here.

## Worksheet-by-worksheet analysis

### `Summary`

- **Layout:** Title in row 1, explanatory note in row 2, headers in row 4, monthly rows 5–26, annual totals in rows 28–29, grand total in row 30, and average per billed month in row 31.
- **Structure:** All monthly figures are formulas linked to `Bill Details`; this is a summary view, not a separate source of readings or bills. The row-2 note says June 2026 is excluded from bill totals and averages because its bill was not provided.
- **Actual column headings (row 4):** `Month`; `Year`; `Billing From`; `Billing To`; `Import (kWh)`; `Export (kWh)`; `Net Consumption (kWh)`; `Solar Generated (kWh)`; `Fixed Charges`; `Energy Charges`; `Penalties, P&G, Interest, FPPCA & True-up`; `Tax`; `Total Bill`; `Arrears + Credits & Adj.`; `Net Payable`; `Total Bill per Net kWh (Rs)`; `Due Date`; `Remarks`.
- The per-net-kWh column is a calculated ratio, not a separately printed tariff rate.

### `Bill Details`

- **Layout:** Title and workbook-level calculation/source notes in rows 1–3, headings in row 4, and 22 monthly rows in rows 5–26.
- **Structure:** Printed/source-entered fields are mixed with calculated formula fields. The workbook explicitly says shaded rows indicate a bill was not provided; calculated units are not all direct values printed on bills.
- **Actual column headings (row 4, in order):**

  `Month`; `Year`; `Billing From`; `Billing To (Reading Date)`; `Due Date`; `Import Rdg - Present`; `Import Rdg - Previous`; `Export Rdg - Present`; `Export Rdg - Previous`; `Meter Constant`; `Import Units (kWh)`; `Export Units (kWh)`; `Net Consumption (kWh)`; `Recorded MD`; `Recorded Demand (kVA)`; `Power Factor`; `Solar Rdg - Present`; `Solar Rdg - Previous`; `Solar Generated (kWh)`; `Fixed Charges (Rs)`; `Energy Charges (Rs)`; `PF Penalty / TCS Amt (Rs)`; `MD Penalty (Rs)`; `P&G Surcharge (Rs)`; `Interest (Rs)`; `FPPCA (Rs)`; `True-up / Tariff Revision Arrears (Rs)`; `Tax (Rs)`; `Total Bill (Rs)`; `Arrears (Rs)`; `Credits & Adj. - IOD (Rs)`; `Net Payable (Rs)`; `Energy Rate (Rs/kWh)`; `Fixed Rate (Rs/kVA)`; `Check: Components - Total Bill`; `Check: Total + Arrears + Credits - Net Payable`; `Notes`.

- **Calculated fields:** `Import Units = (Import Present - Import Previous) × Meter Constant`; `Export Units = (Export Present - Export Previous) × Meter Constant`; `Net Consumption = Import Units - Export Units`; `Recorded Demand = rounded Recorded MD × Meter Constant`; `Solar Generated = (Solar Present - Solar Previous) × 160`; two formula columns compare component totals and net payable.
- The workbook-level note states that the solar multiplier is `160`. The import/export meter constant is `3000` in every monthly row.
- A free-text note identifies tariff/account category `HT2C(ii)`, sanctioned load `530 kVA`, and solar capacity `450 kWp`. This is not a dedicated per-bill tariff or meter-identity field; the utility account number is intentionally not reproduced in this report.

### `Charts`

- Contains two embedded bar charts, not a tabular dataset:
  - `Net Payable by Month (Rs)`, using `Summary!O5:O26`.
  - `Net Consumption by Month (kWh)`, using `Summary!G5:G26`.
- Cell `A49` contains a note that June 2026 appears empty because the bill was not provided.
- There are no column headings or additional chart data records on this sheet.

### `Notes & Flags`

- **Layout:** Title in row 1; topic/flag labels in column A and explanatory text in column B, beginning at row 3. It has no conventional column-header row.
- **Topics present:** `Source`; `MISSING`; `Tariff changes seen`; `P&G surcharge`; `True-up column`; `Credits & adjustments`; `Rounding`; `Verify: Dec 2025`; `Verify: Aug 2025 solar`; `Verify: Oct 2025 FPPCA`; `Verify: Apr 2025`; `Verify: Aug 2026 MD`; `Solar not read`; `Photo quality`.
- These are workbook author notes. They identify useful review leads but do not independently establish that a value matches the original bill.

## Monthly billing periods and available records

The workbook has one row for each period labelled January 2025 through October 2026. `Billing From` is the first of the named month and `Billing To (Reading Date)` is the first of the following month. Confirm whether the end date is exclusive or represents the utility's actual reading-date convention before importing.

The figures below are the workbook's calculated kWh values (import/export/net/solar) and its bill amounts. `—` means blank/not provided, not zero. June 2026 figures marked `*` come from inferred readings in the workbook, not from a June bill.

| Month / reading period | Import kWh | Export kWh | Net kWh | Solar generated kWh | Total bill (Rs) | Net payable (Rs) | Record note |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Jan 2025 · Jan 1–Feb 1 | 34,710 | 12,090 | 22,620 | 49,062.40 | 369,726 | 369,726 | Bill row present |
| Feb 2025 · Feb 1–Mar 1 | 34,920 | 11,430 | 23,490 | 47,768.00 | 373,941 | 373,941 | Bill row present |
| Mar 2025 · Mar 1–Apr 1 | 40,860 | 12,480 | 28,380 | 0.00 | 417,421 | 417,421 | Bill row present; solar marked not read |
| Apr 2025 · Apr 1–May 1 | 45,900 | 8,970 | 36,930 | 49,284.80 | 478,297 | 392,457 | Bill row present; some values reconstructed |
| May 2025 · May 1–Jun 1 | 47,211 | 7,980 | 39,231 | 42,982.40 | 479,543 | 478,661 | Bill row present |
| Jun 2025 · Jun 1–Jul 1 | 47,979 | 7,350 | 40,629 | 39,249.60 | 490,682 | 490,682 | Bill row present |
| Jul 2025 · Jul 1–Aug 1 | 42,930 | 5,850 | 37,080 | 32,161.60 | 467,224 | 467,224 | Bill row present |
| Aug 2025 · Aug 1–Sep 1 | 38,910 | 6,270 | 32,640 | 1,603.20 | 427,678 | 427,678 | Bill row present; solar reading flagged |
| Sep 2025 · Sep 1–Oct 1 | 49,860 | 7,470 | 42,390 | 37,777.60 | 508,105 | 508,105 | Bill row present |
| Oct 2025 · Oct 1–Nov 1 | 50,340 | 12,300 | 38,040 | 46,254.40 | 472,716 | 472,716 | Bill row present; FPPCA flagged |
| Nov 2025 · Nov 1–Dec 1 | 48,330 | 7,920 | 40,410 | 47,673.60 | 483,279 | 483,279 | Bill row present |
| Dec 2025 · Dec 1–Jan 1 | 50,580 | 11,130 | 39,450 | 51,371.20 | 467,086 | 467,085 | Bill row present; payable differs by Rs 1 |
| Jan 2026 · Jan 1–Feb 1 | 47,940 | 10,800 | 37,140 | 48,238.40 | 453,225 | 453,225 | Bill row present |
| Feb 2026 · Feb 1–Mar 1 | 43,440 | 7,920 | 35,520 | 46,488.00 | 448,197 | 448,197 | Bill row present |
| Mar 2026 · Mar 1–Apr 1 | 66,600 | 7,950 | 58,650 | 54,988.80 | 610,227 | 610,227 | Bill row present |
| Apr 2026 · Apr 1–May 1 | 66,240 | 7,800 | 58,440 | 53,688.00 | 657,204 | 574,543 | Bill row present; IOD credit |
| May 2026 · May 1–Jun 1 | 76,590 | 6,300 | 70,290 | 50,987.20 | 751,993 | 751,993 | Bill row present; photo flagged blurry |
| **Jun 2026 · Jun 1–Jul 1** | **64,320*** | **3,660*** | **60,660*** | **—** | **—** | **—** | **Bill missing; readings explicitly described as inferred** |
| Jul 2026 · Jul 1–Aug 1 | 62,220 | 2,070 | 60,150 | 0.00 | 639,958 | 639,958 | Bill row present; solar marked not read |
| Aug 2026 · Aug 1–Sep 1 | 46,800 | 4,350 | 42,450 | 26,364.80 | 507,109 | 507,109 | Bill row present; demand reading flagged |
| Sep 2026 · Sep 1–Oct 1 | 48,210 | 7,470 | 40,740 | 40,579.20 | 487,508 | 487,508 | Bill row present |
| Oct 2026 · Oct 1–Nov 1 | 61,980 | 6,540 | 55,440 | 41,432.00 | 615,541 | 615,541 | Bill row present |

**Availability:** 21 bill-backed monthly rows are present; June 2026 is the one missing bill period. The workbook's notes report 21 distinct bills from 27 photographs, with repeated photographs of September and October 2026 used for cross-checking. No month label or billing period is duplicated in the workbook rows. Since bill reference numbers and source photographs are not included here, duplicate source documents cannot be independently checked.

## Data quality findings

### Verified from workbook structure and arithmetic

- Import/export register values are present for all 22 rows, but June 2026 values are inferred rather than bill-backed. The workbook's month-to-month import and export readings join exactly; the June row bridges that sequence using adjacent-bill values, so this is not independent confirmation of the missing bill's readings.
- There is no separate `Total Units` field printed in the workbook. `Net Consumption` is calculated as import minus export.
- Of the 21 populated bills, component columns `T:AB` sum exactly to `Total Bill` in 14 rows. Seven rows differ by only Rs 1: Feb 2025 (-1), Oct 2025 (-1), Nov 2025 (+1), Mar 2026 (-1), Apr 2026 (-1), May 2026 (-1), and Aug 2026 (-1). The difference is `component sum - printed total`.
- `Total Bill + Arrears + Credits & Adj. - Net Payable` is zero in 20 bills. For Dec 2025 it is Rs 1: the workbook records total bill Rs 467,086 and net payable Rs 467,085.
- The workbook records a Rs 85,840 IOD credit in Apr 2025, a Rs 82,661 IOD credit in Apr 2026, and negative arrears of Rs 882 in May 2025. These affect net payable and should retain their source signs.
- Blank P&G cells in Jan–Mar 2025 are noted as absent from the older bill format. Blank true-up cells before Apr 2026 are consistent with the workbook note that the true-up line appears from Apr 2026 onward. Those blanks should not be silently converted to zero without an explicit ingestion rule.
- June 2026 has blank due date, recorded MD, power factor, solar readings, tariff rates, all bill components, total bill, arrears, credits, and net payable. Its formula results are blank where the workbook formulas are guarded by a missing bill total.

### Workbook-authored issues requiring source review

- **June 2026:** The workbook says the bill was not provided, but the `Bill Details` row contains import readings `1,179.99 → 1,201.43` and export readings `422.18 → 423.400`, which it says were taken from neighboring bills. Its formulas derive 64,320 import kWh, 3,660 export kWh, and 60,660 net kWh. These are inferred, not actual June bill records; no June bill or solar reading is available.
- **Solar register continuity:** March 2025 present `20,442.75` differs from April 2025 previous `20,787.27` by `344.52`; August 2025 present `21,820.28` differs from September 2025 previous `22,021.85` by `201.57`; July 2026 present `25,012.38` differs from August 2026 previous `25,135.33` by `122.95`. The workbook separately flags the Aug 2025 bill's handwritten `30567` note. These discrepancies need the original bills/meter records.
- **Zero solar output is ambiguous:** March 2025 and July 2026 have equal present/previous solar readings, so the formula gives 0. The workbook labels both as “solar not read”; this is not evidence that actual generation was zero.
- **Apr 2025:** The workbook says energy charges and solar units were partly smudged and reconstructed. Its component sum matches the entered total, but reconciliation does not verify the reconstructed source figures.
- **May 2026:** The workbook says the photo is blurry. Component charges sum to Rs 751,992 versus the entered total Rs 751,993, a Rs 1 difference.
- **Oct 2025 FPPCA:** The workbook notes a printed rate of `-0.16 paise` while the amount `-Rs 6,467` matches its stated `-0.17 per unit` calculation. The amount is recorded as printed in the workbook; the original bill should resolve the rate wording.
- **Aug 2026 demand:** The workbook notes recorded MD `0.0491` while a fixed-charge formula on the same bill shows `0.0494`.
- Formula columns calculate kWh and bill checks. The summary references these formulas; formula-derived values should not be treated as separately printed bill fields.

## Meter-reading interpretation

- The workbook labels previous and present import/export readings and computes their differences multiplied by `3000`. That is consistent with cumulative register readings and a meter multiplier, not with the readings themselves being monthly kWh consumption.
- Its net consumption is the calculated import units less calculated export units. This is the workbook's calculation; confirm whether it matches the utility's billed-unit convention before using it as `monthly_bills.total_units_actual`.
- Solar previous/present readings are converted using a separate workbook-level factor `160`. The implied generation is a calculated difference, not a direct field per invoice. The solar reading continuity exceptions and “not read” zero values require verification.
- These formula conventions make calculation possible for populated, reviewed readings, but do not prove meter identity, unit scaling, register rollover/reset behavior, or the accuracy of source transcriptions. Preserve raw previous/present readings and multipliers separately from derived consumption.

## Proposed mapping to the existing seven MySQL tables

| MySQL table | Candidate workbook fields | Limits / review required |
| --- | --- | --- |
| `buildings` | None reliably identified. | No building name, code, campus code, or address is present. Do not invent a building record. |
| `meters` | Labels suggest import, export, and solar-generation registers; meter function could be reviewed against `meter_function`. | No unique meter ID, meter serial, manufacturer, installation date, or explicit building association. The workbook covers one utility account and several register channels; confirm meter identities and account-to-meter relationships first. |
| `energy_readings` | `Billing To (Reading Date)`; import/export/solar present and previous readings; `Meter Constant` or solar factor `160`; calculated import/export/net/solar values; units labelled kWh for calculated values. | Preserve source registers separately from derived consumption. Source event IDs and verification status are absent. Do not load inferred June readings as verified/actual. Confirm the raw register unit and exact measurement-time meaning. |
| `monthly_bills` | `Billing From`, `Billing To (Reading Date)`, `Due Date`, tariff/rate context, `Total Bill (Rs)`, `Arrears (Rs)`, `Credits & Adj. - IOD (Rs)`, and `Net Payable (Rs)`. | `Due Date` is not a bill issue date. No explicit billed-unit total, bill reference, source status, or payment transaction/status is available. `Net Consumption` is derived, not a printed total-units field. One workbook bill appears account-level across import/export/solar registers, while the current schema requires one `meter_id`; do not arbitrarily attach the full bill to one meter. |
| `bill_line_items` | Fixed charges, energy charges, PF/TCS, MD penalty, P&G surcharge, interest, FPPCA, true-up, tax, arrears, and IOD credit columns. `Total Bill` and `Net Payable` are separate summary amounts. | Amounts can be transcribed as individual lines, but workbook headings may not preserve the exact original printed descriptions. Confirm whether arrears/credits are bill components or adjustments and how to represent absent lines. Retain the original signed amount. |
| `tariff_schedules` | Free-text account note includes `HT2C(ii)`; row-level energy and fixed rates have values. | No dedicated tariff-code column or authoritative tariff schedule document. Code/effective dates are not captured per bill; confirm before assigning a schedule. |
| `tariff_rules` | `Energy Rate (Rs/kWh)` and `Fixed Rate (Rs/kVA)`; workbook notes state Rs 8.10 / Rs 340 for Jan–Mar 2025, Rs 7.20 / Rs 350 for Apr 2025–Mar 2026, and Rs 7.00 / Rs 355 from Apr 2026. | These are workbook-observed rates, not independently verified rules. No complete slab/tier/formula details are provided. June 2026 has no rate values. |

The workbook uses `Rs` but does not provide an ISO currency code. Confirm the currency before populating `currency_code` (for example, do not infer an ISO code solely from the symbol/text). Verification status, source type, source references, and a bill identifier are also not available as structured per-row fields.

## Information that cannot be reliably extracted or verified here

- Original bill images, handwritten annotations, image quality, and whether workbook transcriptions match the source documents.
- The missing June 2026 bill and whether the inferred adjacent readings are complete/correct.
- Whether a zero solar delta means zero generation or a meter that was not read; the workbook notes suggest the latter for two periods.
- Exact meter identities, serial numbers, installation details, building/location associations, and the relationship between the three register channels and a bill/account.
- Exact bill issue dates, bill identifiers, payment status/date/method, or proof that the payable amount was paid.
- Whether `Billing To` is an inclusive billing-period end, a reading date, or another utility-specific boundary.
- A separately printed total billed kWh value, official tariff code per bill, complete tariff rules, source provenance per field, or verification state.
- The workbook says Sep/Oct 2026 duplicate photographs were cross-checked, but the original images are absent, so source-document deduplication and visual verification were not possible.

## Questions requiring manual verification

1. Can the original June 2026 invoice be obtained? Are the June import/export values merely the July bill's previous readings, or is another June reading record available?
2. What are the unique IDs/types and physical units for the import, export, and solar meters? Are `3000` and `160` the correct multipliers for every period?
3. Can the source bills resolve the solar reading hand-off differences, the handwritten Aug 2025 annotation, the Oct 2025 FPPCA rate, the Aug 2026 recorded-MD discrepancy, and the Dec 2025 Rs 1 payable difference?
4. Are Apr 2025 and May 2026 reconstructed/unclear values confirmed by another source?
5. Does one invoice cover all three register channels? If yes, what account/entity should relate that bill to its meters in the database?
6. Confirm the currency, bill period boundary convention, exact bill date/reference, official tariff code and effective dates, and whether energy charges are based on the workbook's net kWh.
7. Should blank line items represent “not present on source bill” rather than zero? Which verification states should apply to workbook-derived or reconstructed values?

## Recommendations for the next implementation phase

1. Obtain and manually verify the source invoices, particularly June 2026 and all flagged solar, FPPCA, MD, rounding, and low-quality-photo entries. Keep the original workbook and source evidence unchanged.
2. Agree on a reviewed data dictionary for register units, multipliers, timestamps, tariff effective dates, currency, charge signs, and `total_units_actual`.
3. Resolve the bill-to-meter/account relationship before writing an importer. The current `monthly_bills.meter_id` is a single-meter relation and may not model an account-level invoice covering multiple registers accurately.
4. Design an import preview/review workflow that keeps source-entered values distinct from calculated values, preserves raw readings and line descriptions, records provenance, and rejects or quarantines inferred/unverified values rather than auto-correcting them.
5. Add idempotency using verified source bill/event identifiers and duplicate checks only after original-document identity rules are agreed. Do not create a bill row for a missing period.
6. Validate every imported bill's component, total, and payable reconciliation against the reviewed source. Do not begin model training until the reviewed dataset and its quality labels are approved.

No import pipeline was implemented, no MySQL rows were inserted, and no model training was run as part of this inspection.
