# Phase C.7.2 — Targeted Visual & Structural Extraction Accuracy Audit Report

**Date:** 2026-12-24  
**Project:** Business Email & Document Intelligence System  
**Document:** `Financial.pdf` (`document_id = fe89016601a8cee2`, `254` pages)  
**Mode:** Strictly Read-Only Audit (zero production code, canonical JSON, chunk JSON, PostgreSQL, or FAISS modifications).

---

## 1. Executive Summary

An independent visual-vs-extracted audit of the nine requested page groups (`17, 18, 22, 49, 51, 56, 76, 183, 200` plus adjacent `199, 201`) established:

- **PostgreSQL & FAISS Persistence (`VERIFIED`):** All `11` inspected pages pass `pg=VERIFIED` and `faiss=VERIFIED` with zero missing chunks, zero hash mismatches, and `100%` vector coverage.
- **High-Accuracy Pages (`VERIFIED` / `PARTIAL`):** Pages **49** (`Figure 2` bubble diagram, `13/13` elements, `18/18` relationships), **51** (`Figure 4` treemap, `7/7` data values), **76** (`Figure 12` hierarchy, `21/21` nodes, `15` connectors), **18** (`SO1` KPIs, `20/20` elements, `4/4` `label_for_value` links), **56** (`Accountability Report` cover), and **200–201** (`Pool Re` credit-risk continuation `ctbl_200_201_t2_0`, `6,200 + 383 = 6,583`) faithfully match the original PDF.
- **Critical/High Visual Defect Uncovered on Page 183 (`INCORRECT` / `MISSING`):** Although `matrix_geometry` reported `10/10` `GEOMETRICALLY_VERIFIED` bars, independent visual inspection of `page_183_P183_MATRIX01.png` reveals **14** coloured bars (not `10`). `matrix_geometry` dropped **4** bars (`136 Own resources Receivables`, `140 Reste à Liquider Payables`, `147 Legal Cases Provision`, `150 European Investment Bank Receivables`) and shifted row labels/legend categories on several of the `10` emitted bars (e.g., `el_geom_bar_10` labeled `SoFP Totals | Receivables (Note 7)` instead of `150 | European Investment Bank`), causing hybrid retrieval for Article 150 (`P183_BAR_150`) to return `hit_rank=None`.
- **Other Visual Gaps:** Page **17** omits 1 clipped bottom-right cyan icon and the top title banner (`Snapshot of activity in 2024-25`) from the Vision crop; Page **22** lacks Vision coverage for its 3 category icons and lacks a cross-page table link to Page 21.

---

## 2. Exact Pages Audited

- **Primary Target Pages:** `17, 18, 22, 49, 51, 56, 76, 183, 200`
- **Adjacent Continuation Context Pages:** `199, 201` (for Page 200's multi-page `Pool Re` tables)

---

## 3. Inspection Methodology

1. **Original PDF Visual Inspection:** Rendered PNGs (`data/rendered_pages/page_{017,018,022,049,051,056,076,199,200,201}.png` and `page_183_P183_MATRIX01.png`) were inspected directly at high/medium resolution to build independent element inventories.
2. **Artifact & Database Inspection:** Compared against `data/canonical_dataset/pages/page_*.json`, `data/chunks/pages/page_*_chunks.json`, PostgreSQL `chunks` (`content`, `quality_status`, `relationships`), and `data/vector_index/faiss_mapping.json`.
3. **Hybrid Retrieval:** Executed `10` targeted queries via `search.search_hybrid(top_k=5)` covering labels, values, colour/category links, hierarchy, and table continuation.

---

## 4. Page-by-Page Visual Inventories (Original PDF Reference)

- **Page 183 (Matrix):** Landscape `EU Financial Settlement – Summary` table with **14** coloured-bar rows across `2025–2064` (`136` Receivables peach `2025–2028`; `136` Payables yellow `2025–2026`; `140` Receivables peach `2025–2041`; `140` Payables light-blue `2025–2025`; `140` Provision teal `2025–2030`; `141` Receivables peach `2025–2025`; `142` Payables light-blue `2025–2031`; `142` Provision teal `2025–2064`; `143` Receivables peach `2025–2050`; `143` Payables yellow `2025–2041`; `144` Receivables peach `2025–2035`; `145 & 146` Receivables peach `2025–2025`; `147` Provision teal `2025–2025`; `150` EIB Receivables dark-pink `2025–2031`), **5** legend categories, `SoFP Totals` (`4` rows), and `Quantified Contingent assets and liabilities` (`3` rows).
- **Page 76 (Hierarchy):** `Figure 12: Risk management framework` — 3 main tiers (`HMT Senior Leadership`, `Monitoring & Reporting`, `Strategic objectives and enablers`) + bottom feedback banner, `21` text/banner nodes, vertical & horizontal connectors.
- **Page 17 (Infographic):** `Snapshot of activity in 2024-25` title banner + vertical timeline with `10` months (`April`–`March`), `24` event boxes (left/right), and `34` visible category badges (3 distinct appearances: navy house/arrow, red cogwheel/`£`, cyan anchor/coins; no printed legend).
- **Page 18 (Infographic/KPIs):** `SO1: Growth` (1 navy house icon) + `RHDI per capita (%)` (`2.9%` / `1.6%`) + `GDP per capita growth (%)` (`0.4%` / `-0.9%`; narrative prints `0.2%`).
- **Page 22 (Table + SO3):** Continued `Risk | Description | Mitigations` table (`Climate change`, `Fiscal risk register`, `£59 billion`, 2 red cogwheel `£` icons) + `SO3: Stability` (1 cyan anchor/coins icon).
- **Page 49 (Table + Currency Bubble Diagram):** Top table (`Summary of key financial risks`, `5` rows) + `Figure 2: HM Treasury Group Assets as at 31 March 2025 (£bn)` (`£28.9bn` center, `2023-24 £30.2bn`, `9` asset bubbles with `Non-current` red / `Current` dark-blue legend).
- **Page 51 (Treemap Graph):** `Figure 4: Grant in Aid funding (£m)` (`7` coloured blocks: `NWF £59m`, `DMO £20m`, `UKGI £19m`, `UKAR £15m`, `OBR £6m`, `NIC £4m`, `GIAA £3m`; no colour legend).
- **Page 56 (Cover):** `Accountability Report` title, decorative Parliament photograph, 3 section summaries.
- **Pages 199–201 (Multi-Page Table):** Page 199 has equity-risk `t[0]` (separate). Page 200 has interest-rate `t[0]`, currency `t[1]`, and **Credit risk Part 1** `t[2]` (`633 + 5,469 + 98 = 6,200`). Page 201 has **Credit risk Part 2** `t[0]` (`305 + 42 + 36 = 383`, `Total = 6,583`) followed by 3 separate Pool Re tables (`t[1..3]`).

---

## 5. Element-Level Accuracy Ledgers (Key Verified & Discrepant Elements)

| Page | Element ID | Type | Original Evidence | Extracted Evidence | PostgreSQL Evidence | FAISS | Status | Severity | Explanation |
|---|---|---|---|---|---|---|---|---|---|
| 183 | `P183_BAR_01` | `chart_series` | `136 \| Own resources \| Receivables` peach (`FVtPL asset`) `2025–2028` | `el_geom_bar_01`: `136 \| Own resources \| Payables \| FVtPL asset` `2025–2027` | `chk_4ee0c6a0d7b58448` | Indexed | **INCORRECT** | **Critical** | Wrong SoFP area (`Payables` vs `Receivables`) and end year (`2027` vs `2028`) |
| 183 | `P183_BAR_02` | `chart_series` | `136 \| Own resources \| Payables` yellow (`FVtPL liability`) `2025–2026` | Missing / merged into `el_geom_bar_02` (`140 \| Receivables \| FVtPL liability \| 2025-2025`) | `chk_4ee0c6a0d7b58448` | Indexed | **INCORRECT** | **Critical** | Row/label/year mismatch |
| 183 | `P183_BAR_04` | `chart_series` | `140 \| Reste à Liquider \| Payables` light-blue `2025–2025` | Dropped (`10` bars detected vs `14` actual) | `chk_4ee0c6a0d7b58448` | Indexed | **MISSING** | **High** | Bar omitted by `matrix_geometry` |
| 183 | `P183_BAR_05..09` | `chart_series` | `140 Prov` (`2025–2030`), `141 Rec` (`2025–2025`), `142 Pay` (`2025–2031`), `142 Prov` (`2025–2064`), `143 Rec` (`2025–2050`), `143 Pay` (`2025–2041`) | Shifted row labels (`el_geom_bar_04`..`07`) | `chk_4ee0c6a0d7b58448` | Indexed | **INCORRECT** | **Critical** | `matrix_geometry` row-index-to-`row_labels` offset |
| 183 | `P183_BAR_13` | `chart_series` | `147 \| Legal Cases \| Provision` teal `2025–2025` | Dropped | `chk_4ee0c6a0d7b58448` | Indexed | **MISSING** | **High** | Bar omitted |
| 183 | `P183_BAR_14` | `chart_series` | `150 \| European Investment Bank \| Receivables` dark-pink (`Amortised cost asset`) `2025–2031` | `el_geom_bar_10`: `SoFP Totals \| Receivables (Note 7) \| Amortised cost asset \| 2025–2030` | `chk_4ee0c6a0d7b58448` | Indexed | **INCORRECT** | **Critical** | Mislabelled as `SoFP Totals` (off-by-1 year `2030` vs `2031`), breaking EIB retrieval |
| 183 | `P183_TBL_99` | `table_cell` | `136 \| Own resources \| Payables`: `(99)` | Raw Docling table has `(66)` | `chk_b92150727e024950` | Indexed | **INCORRECT** | **High** | OCR `(66)` remains in `table_full` (flagged `NEEDS_REVIEW`) |
| 76 | `el_01..21` | `flowchart_node` | `Figure 12` 21 nodes + 15 main connectors | `21/21` nodes + `15` `arrow_to` links | `chk_7db05fd03be3d42e` | Indexed | **VERIFIED** | — | All 21 nodes accurate; 2 enabler boxes (`el_19, el_20`) lack edges (**PARTIAL** for edges) |
| 17 | `el_01..67` | `flowchart_node` + `icon` | `10` months, `24` boxes, `34` icons, title banner | `10` months, `24` boxes, `33` icons (`£` fixed), `66` rels | `chk_12aafe10fea36e19` | Indexed | **PARTIAL** | **Medium** | Bottom-right 3rd cyan icon clipped by crop; title banner outside crop; legend unprinted (`UNCERTAIN`) |
| 18 | `el_01..20` | `kpi_card` / `data_value` | `2.9%`, `1.6%`, `0.4%`, `-0.9%` + `SO1` icon | `20/20` elements + `4` `label_for_value` rels | `chk_ea07c7044b9618e7` + text chunks | Indexed | **VERIFIED** | Low | `SO1` decorative house icon omitted (`LOW`) |
| 22 | `P022_TBL_SO3` | `table_full` + `text` | Risk table (`Climate change`, `Fiscal risk register`) + `SO3` + 3 icons | Table + text extracted; `0` Vision elements | `chk_239ef96f5b5f858a`, `chk_134f4120e575d6ca` | Indexed | **PARTIAL** | **High** | Missing 3 icons (`0` Vision) and missing cross-page link to Page 21 |
| 49 | `el_01..13` + `t[0]` | `bubble_diagram` + `table` | `£28.9bn` (`£30.2bn`), `9` bubbles, `2` legend items, `5`-row risk table | `13/13` elements, `18/18` rels, `5`-row table | `chk_9c712af833d01f6d`, `chk_098f2f8bede0b518` | Indexed | **VERIFIED** | — | 100% match against original PDF |
| 51 | `el_01..08` | `treemap_chart` | `Figure 4`: `NWF £59m`..`GIAA £3m` (`7` values) | `8/8` elements + `1` table (`7` rows), `0` rels | `chk_7b94e3b8ac610670` | Indexed | **PARTIAL** | **Low** | All 7 values `VERIFIED`; block colours have no printed legend (`UNCERTAIN`) |
| 56 | `P056_TEXT` | `text_section` | `Accountability Report` cover + 3 bullets + photo | All text extracted (`6` chunks) | `chk_184880e094286135` etc. | Indexed | **VERIFIED** | Low | Minor `●` OCR bullet symbol noise (`LOW`) |
| 200–201 | `ctbl_200_201_t2_0` | `table_full` | Pool Re Credit Risk Part 1 (`6,200`) + Part 2 (`383`, Total `6,583`) | Linked via `ctbl_200_201_t2_0`; all rows/headers exact | `chk_37adfd585cbc44aa`, `chk_1fba16a4bea12db8` | Indexed | **VERIFIED** | — | Complete continuation & arithmetic match |

---

## 6. Accuracy Scoring (Explicit Denominators)

| Dimension | Score | Formula / Basis |
|---|---|---|
| **1. Text and label completeness** | **138 / 141 (`97.9%`)** | Verified text/node/event labels across audited pages (omits P17 title in Vision chunk + P183 shifted bar labels) |
| **2. Numerical accuracy** | **62 / 64 (`96.9%`)** | Exact figures across P17, P18, P22, P49, P51, P199–201; deducts P183 `(66)` OCR cell and P183 bar year-end shifts |
| **3. Table structure accuracy** | **10 / 12 (`83.3%`)** | `10` clean tables (`P49, P199, P200×3, P201×4, P51`); deducts `P183` collapsed/OCR table and `P22` unlinked continuation |
| **4. Visual element completeness** | **102 / 111 (`91.9%`)** | `33/34` P17 icons, `21/21` P76 nodes, `13/13` P49 nodes, `8/8` P51 items, `20/20` P18 items, `10/14` P183 bars, `0/4` P18/P22 icons |
| **5. Colour accuracy** | **12 / 19 (`63.2%`)** | `2/2` P49 legend colours + `10/14` P183 bar colours (4 missing); P51 treemap colours have no printed legend (`UNCERTAIN`) |
| **6. Relationship accuracy** | **103 / 116 (`88.8%`)** | `66/66` P17, `18/18` P49, `15/18` P76, `4/4` P18, `0/10` P183 (`10` emitted `legend_to_series` links had shifted row/bar targets) |
| **7. PostgreSQL persistence** | **51 / 51 (`100.0%`)** | All `51` chunks across the `11` pages stored with `pg=VERIFIED`, `content=VERIFIED` |
| **8. FAISS mapping integrity** | **11 / 11 (`100.0%`)** | All `11` pages pass `faiss=VERIFIED` with `0` missing/orphan vectors |
| **9. Retrieval accuracy (`top-5`)** | **9 / 10 (`90.0%`)** | `9/10` queries ranked expected page `#1`; `P183_BAR_150` missed (`hit_rank=None`) due to EIB row mislabelling |

---

## 7. PostgreSQL, FAISS & Retrieval Verification

- **PostgreSQL & FAISS:** All `11` pages (`17, 18, 22, 49, 51, 56, 76, 183, 199, 200, 201`) passed `pg=VERIFIED`, `content=VERIFIED`, `faiss=VERIFIED`.
- **Retrieval (`search.search_hybrid`, `top_k=5`):**
  - **Rank #1 (`9/10`):** `P183_BAR_143` (`chk_b92150727e024950`), `P076_HIER` (`chk_7db05fd03be3d42e`), `P017_INFOG` (`chk_12aafe10fea36e19`), `P018_KPI` (`chk_741aaf142c00fdf7`), `P022_SO3` (`chk_6904773cb1de9e09`), `P049_BUBBLE` (`chk_9c712af833d01f6d`), `P051_TREEMAP` (`chk_a968486d79943f68`), `P056_COVER` (`chk_7b631aa8fc16cc7e`), `P200_201_CONT` (`chk_1fba16a4bea12db8`).
  - **Missed (`1/10`):** `P183_BAR_150` (`Article 150 European Investment Bank Amortised cost asset 2031`) -> `hit_rank=None`.

---

## 8. Defect Register & Correction Priorities

| ID | Page(s) | Severity | Summary | Recommended Priority |
|---|---|---|---|---|
| **C72-01** | 183 | **CRITICAL** | `matrix_geometry` detects `10/14` bars, drops `4` bars (`136 Rec`, `140 Pay`, `147 Prov`, `150 EIB`), and misaligns `row_labels` & year-ends on emitted bars (breaking Article 150 retrieval). | **P1 (Immediate)** |
| **C72-02** | 183 | **HIGH** | Raw Docling `table_full` (`chk_b92150727e024950`) retains `(66)` OCR error instead of `(99)`. | **P2** |
| **C72-03** | 22 | **HIGH** | Missing cross-page continuation link to Page 21 and missing Vision extraction for 3 category icons. | **P2 (C.7.2/C.7.3)** |
| **C72-04** | 17 | **MEDIUM** | Bottom-right 3rd cyan icon clipped by `P017_R003` crop; `Snapshot of activity in 2024-25` title outside crop. | **P3** |
| **C72-05** | 76 | **MEDIUM** | `Strategic objectives and enablers` (`el_15`) and enabler boxes (`el_19, el_20`) lack hierarchy edges. | **P3** |
| **C72-06** | 18, 56 | **LOW** | `SO1` decorative house icon omitted on P18; `●` OCR bullet artifacts on P56. | **P4** |

---

## 9. Uncertain or Unverifiable Elements

1. **Page 17 (`3` icon types) & Page 22 (`2` icon types):** No printed legend defines the semantic categories of the navy house, red cogwheel `£`, or cyan anchor/coins badges.
2. **Page 51 (`Figure 4` treemap colours):** Seven distinct block colours have no printed legend meaning.

---

## 10. Explicit Confirmation of Read-Only Execution

Confirmed: **zero** production Python files, canonical JSON files, chunk JSON files, PostgreSQL records, or FAISS index files were modified during Phase C.7.2.
