# PHASE D.10.6 — Critical Page-Level Extraction Completeness & Integrity Audit

**Mode:** Strictly Read-Only Audit  
**Date:** 2026-12-27

---

## 1. Executive Verdict

**VERDICT: `CRITICAL PAGES VERIFIED WITH MINOR LIMITATIONS`**

All **10 mandatory PDF page positions** (`17, 18, 22, 49, 51, 56, 76, 183, 200, 201`) of `Financial.pdf` are **completely extracted, stored in PostgreSQL (`40` chunks across the 10 pages), 100% indexed in FAISS (`214 / 214` vectors present), and 100% retrievable via `search.search_hybrid()` (`10/10` in `top_k=5`, `9/10` at Rank #1)**.

It is rated **`CRITICAL PAGES VERIFIED WITH MINOR LIMITATIONS`** (rather than `ALL CRITICAL PAGES VERIFIED COMPLETE`) solely because of **two minor metadata gaps on Page 183** (no data/values missing):
1. `source_references.printed_page_number` on the 5 Page 183 chunks is `None` (though printed page `182` is visible on the PDF).
2. `quality_status.extraction_status` on the 4 Page 183 table chunks (`chk_b92150727e024950`, `chk_7acba52bf26d4c2d`, `chk_318f1c087668a300`, `chk_133590069434eeb7`) is `"UNKNOWN"` (while the Page 183 `chart_group` chunk `chk_92dd29b4b5f26366` is `"COMPLETE"`).

---

## 2. Production Baseline Before & After

| Metric | Before Audit | After Audit | Status |
|---|---|---|---|
| PostgreSQL `documents` | `4` | `4` | Unchanged |
| PostgreSQL `chunks` | `1,459` | `1,459` | Unchanged |
| FAISS `chunks.faiss` `ntotal` | `2,592` | `2,592` | Unchanged |
| Page 183 `chart_group` chunk | `chk_92dd29b4b5f26366` | `chk_92dd29b4b5f26366` | Intact |

---

## 3. Source PDF Identity & Page Mapping

- **File:** `reference_docs/Financial.pdf` (`36,598,469` bytes, `254` pages, `0` native chars on the scanned/rendered target pages)
- **SHA-256:** `fe89016601a8cee2227c7e395a7dfa87435008db8c4ef35369` (`document_id = fe89016601a8cee2`)
- **PDF Position → Printed Page Mapping:** `17→16`, `18→17`, `22→21`, `49→48`, `51→50`, `56→55`, `76→75`, `183→182 (printed_page_number=None in DB)`, `200→199`, `201→200`.

---

## 4. Page-by-Page Extraction Inventory & Completeness

| PDF Page | Printed Page | PG Chunks (`chunk_id`s & Types) | FAISS Vectors | Completeness | Retrieval Rank (`top_k=5`) |
|---|---|---|---|---|---|
| **17** | `16` | `1` (`chk_23d16d20c1f0bd60` `infographic_group`, `COMPLETE`) | `47 / 47` | **COMPLETE** (10 months, left/right events, icons, arrows) | **#1** |
| **18** | `17` | `3` (`chk_07066f7c50a7cd2b`, `chk_287e015991fa77bf` `kpi_group`, `chk_bedbd9e86b0e0263` `kpi_overview`; all `COMPLETE`) | `6 / 6` | **COMPLETE** (`2.9%`, `1.6%`, `0.4%`, `-0.9%`, hierarchy) | **#1** |
| **22** | `21` | `4` (`chk_239ef96f5b5f858a` `table_full`, `chk_baea34dc187fcb92` `infographic_group`, `chk_410dbdf9591c573d`, `chk_ede99335ab33ecb8` `text_section`; all `COMPLETE`) | `9 / 9` | **COMPLETE** (`Climate change`, `Fiscal risk register`, `SO3`, cross-col text) | **#1** |
| **49** | `48` | `3` (`chk_098f2f8bede0b518` `table_full`, `chk_9c712af833d01f6d` `diagram_group`, `chk_a5a120cdb83ce363` `text_section`; all `COMPLETE`) | `27 / 27` | **COMPLETE** (`£28.9bn` bubble diagram, `Non-current`/`Current` legend, risk table) | **#1** |
| **51** | `50` | `4` (`chk_a7a5ae717c274a3b` `treemap_chart` + `3` `text_section`; all `COMPLETE`) | `21 / 21` | **COMPLETE** (`Figure 4: Grant in Aid funding (£m)`, all 7 blocks `NWF 59`..`GIAA 3`, DEL/AME prose) | **#1** |
| **56** | `55` | `5` (`chk_e15e51ec3a4489e4` `infographic_group` + `4` `text_section`; all `COMPLETE`) | `18 / 18` | **COMPLETE** (`Accountability Report` cover + 3 sub-sections + visual overlay) | **#1** |
| **76** | `75` | `1` (`chk_4efe043cd0e80ce0` `diagram_group`, `COMPLETE`) | `14 / 14` | **COMPLETE** (`Figure 12: Risk management framework`, 5 sections, connectors, alignment groups) | **#5** |
| **183** | `182` (`None` in DB) | `5` (`chk_92dd29b4b5f26366` `chart_group` `COMPLETE`; `chk_b92150727e024950`, `chk_7acba52bf26d4c2d` `table_row_group`; `chk_318f1c087668a300`, `chk_133590069434eeb7` `table_full`) | `52 / 52` | **COMPLETE (content) / MINOR METADATA GAP** (all 14+4+3 rows, 20 years, 14 bars, 5 legends) | **#1** |
| **200** | `199` | `7` (`chk_37adfd585cbc44aa`, `chk_797d29a0e0c86250`, `chk_b9b434a1ecc891e2` `table_full` + `4` `text_section`; all `COMPLETE`) | `7 / 7` | **COMPLETE** (`Credit risk - Pool Re` `£6,583m`, linked to p.201 via `tblgrp_aafdfc5ddd6869e1`) | **#1** |
| **201** | `200` | `7` (`chk_1fba16a4bea12db8`, `chk_2b505f1866cd49c7`, `chk_35582641cef82afa`, `chk_be0f8bd8f5f3707d` `table_full` + `3` `text_section`; all `COMPLETE`) | `13 / 13` | **COMPLETE** (`305`, `42`, `36`, `6,583` continuation from p.200 + `Liquidity risk - Pool Re` linked to p.202) | **#1** |

---

## 5–8. Original PDF vs. PostgreSQL: Tables, Charts, Diagrams & Continuity

- **Tables & Numerical Values:** All values, parentheses negatives (`(0.2)`, `(171.9)`, `(112)`, `(89)`, `(99)`, `(7,042)`, `(31,075)`), units (`£bn`, `£m`, `%`), and footnotes match the rendered original PDF images (`orig_p017.png`–`orig_p201.png`).
- **Charts & Diagrams:** `p.49` bubble diagram (`£28.9bn`), `p.51` treemap (`7/7` categories), `p.76` Figure 12 hierarchy (`5` sections + connectors), and `p.183` colour matrix (`14/14` bars, `5/5` legends, `20/20` years) are all structurally preserved.
- **Multi-Page Table Continuity (`pp. 200–201`):** `chk_37adfd585cbc44aa` (p.200) and `chk_1fba16a4bea12db8` (p.201) share `continued_table_group_id = tblgrp_aafdfc5ddd6869e1` with bidirectional `continued_table_to_page` / `continued_table_from_page` metadata and non-duplicated rows summing to `6,583` (`2024-25`) and `6,573` (`2023-24`).

---

## 9. FAISS Mapping Verification

- Every chunk across all 10 target pages (`40` chunks) has **100% vector coverage** (`214 / 214` vectors present in `chunks.faiss` `id_map`, `0` missing, `0` orphans).

---

## 10. Retrieval Results

- Read-only `search.search_hybrid(..., top_k=5)` returned the target page for **10 / 10** pages (`9/10` at **Rank #1**, `p.76` at **Rank #5**).

---

## 11–12. Findings & Affected Chunk IDs

- **Minor Metadata Gap (LOW / INFORMATIONAL):**
  - `chk_b92150727e024950`, `chk_7acba52bf26d4c2d`, `chk_318f1c087668a300`, `chk_133590069434eeb7`, `chk_92dd29b4b5f26366` (Page 183): `source_references.printed_page_number` is `None` instead of `"182"`.
  - `chk_b92150727e024950`, `chk_7acba52bf26d4c2d`, `chk_318f1c087668a300`, `chk_133590069434eeb7` (Page 183): `quality_status.extraction_status` is `"UNKNOWN"` rather than `"COMPLETE"`.

---

## 13–14. Visual Evidence & Limitations

- Rendered original PDF images (`orig_p017.png`, `orig_p018.png`, `orig_p022.png`, `orig_p049.png`, `orig_p051.png`, `orig_p056.png`, `orig_p076.png`, `orig_p200.png`, `orig_p201.png`, and `p183_upright.png`) were visually inspected against PostgreSQL chunk records.
- Live Gemini QA was not re-executed in this read-only extraction-completeness audit (already verified in prior phases D.5/D.7.4/D.10.4–D.10.5).

---

## 15. Production Data Confirmation

**Production data remained 100% untouched** (`documents=4`, `chunks=1,459`, `faiss=2,592`, `chk_92dd29b4b5f26366` intact).
