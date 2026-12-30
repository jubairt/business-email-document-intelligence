# Hardcoding and Code Generalisation Audit

**Date:** 2026-12-30  
**Scope:** Automated regex scan + manual inspection across all 21 root Python modules and `pages/1_Page_Level_Validation.py`.

---

## 1. Automated Scan Summary (Production Modules)

| Pattern Category | Total Hits | Production Hardcoding? | Details |
|---|---:|---|---|
| Document names (`Financial.pdf`, `HM Treasury`, `Financial_Review`) | 3 | **0 production** | `region_assessor.py:1020` (docstring); `verify_stage2.py:41,44` (legacy standalone script, not imported by production). |
| Specific IDs (`fe89016601a8cee2`, `chk_*`) | **0** | **0** | Clean. |
| Specific financial values (`36,533`, `28,873`, `163,470`, `65,007,462`, etc.) | 2 | **0 production** | Comments only (`answer.py:1731,1736`). |
| Specific PDF page numbers (`page_number == 183`, etc.) | **0** | **0** | Clean. |
| Fixed deadlines (`8 December 2026`, `16:00 IST`) | **0** | **0** | Clean. |
| Hardcoded test question labels (`Q1–Q9`, `QA_P183`) | 3 | **0 production** | Calendar quarters (`Q1 FY2025`, `Q4 2026`) in `answer.py:413,1601` and `document_processor.py:1809`. |
| Subtle UK/public-sector terminology (`sops`, `del`/`ame`, `hmrc`, `nao`, `trust statement`, etc.) | 3 | **1 minor generic token** | `answer.py:390` (`"del", "ame"` alongside `"headcount", "programme", "administration"` in generic discriminator set); `answer.py:727,1503` (comments only). |

## 2. Classification of Every Hit

1. **Genuine production hardcoding:** **None.** Zero production code paths depend on `Financial.pdf`, HM Treasury, specific page numbers, specific document/chunk IDs, fixed deadlines, or Q1–Q9 prompts.
2. **Legitimate generic domain logic:** Financial/audit terminology in `answer.py` (`total assets`, `uncorrected misstatements`, `reporting threshold`, currency symbols `£`/`$`/`€`/`¥`, scale suffixes `k`/`000`/`m`/`bn`) and `search.py` (`_has_statement_scope_intent`, `_score_statement_scope_adjustment`).
3. **Test fixture / legacy verification script:** `verify_stage2.py` (standalone verification script in root) and `tests/` regression fixtures (intentionally retained to protect previously validated extraction quality).
4. **Configurable default:** `.env.example` settings (`DATABASE_URL`, `GEMINI_API_KEY`, `DEFENDER_PATH`, `REFERENCE_DOCS_DIR`, `DATA_DIR`, `ENABLE_RUNTIME_VISION`, `MAX_VISION_CALLS_PER_DOC`).
5. **False positive:** Calendar quarters (`Q1`–`Q4`) and explanatory docstring/comment examples.

## 3. Conclusion

No production code modifications were needed for hardcoding removal during this final audit. All generic financial, accounting, and audit capabilities remain intact without sacrificing working accuracy.
