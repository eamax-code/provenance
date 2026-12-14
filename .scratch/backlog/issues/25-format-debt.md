# 25: Format debt: 46 files + 2 ruff errors

**What to build:** one formatting commit that leaves the repo clean under `ruff format --check .` and `ruff check .`: format the 46 files below and fix the 2 `ruff check` errors (E501 in examples/client.py, lines 33, 36 and 59, and scripts/build_base_css.py, line 1).

**Why:** since 14 Dec the commit gate (scripts/gate/run_pg_gate.sh) requires every .py file it lands to pass both, so landing one of these files means formatting it whole (format on touch, PM). A clean repo would let the gate check the whole export.

**Blocked by:** AV-17 landing or being dropped (PM, 14 Dec). A sweep now would reflow files near held hunks and stop the held diff applying. None of AV-17's eight files is in this list today; keep it that way (format only your own hunks' lines in an AV-17 file).

**Status:** open (PM, 14 Dec 2026)

- [ ] After AV-17: `ruff format` the files below and fix the 2 errors, in one commit through the gate
- [ ] Then let run_pg_gate.sh check the whole export, with its test updated

Unformatted at 29821aa (`ruff format --check .`):
- app/api/routes_companies.py
- app/api/routes_exports.py
- app/api/routes_private_raises.py
- app/schemas/companies.py
- app/schemas/ownership.py
- app/schemas/statements.py
- app/schemas/timeline.py
- app/services/company_calendar.py
- app/services/corporate_tree.py
- app/services/cover_classes.py
- app/services/dividends.py
- app/services/exports.py
- app/services/filing_entities.py
- app/services/gleif_level2.py
- app/services/intel.py
- app/services/marts.py
- app/services/named_successors.py
- app/services/nonprofit_search.py
- app/services/showcase_cache.py
- app/services/timeline.py
- examples/client.py
- scripts/build_base_css.py
- scripts/eval_search_golden.py
- scripts/gen_sdks.py
- scripts/load_gleif_level2.py
- scripts/np_alt_names.py
- scripts/read_comment_letters.py
- scripts/sync_site_shell.py
- tests/integration/test_api_companies.py
- tests/integration/test_auditors.py
- tests/integration/test_brand.py
- tests/integration/test_conversation.py
- tests/integration/test_cover_classes.py
- tests/integration/test_filing_entities.py
- tests/integration/test_filing_search.py
- tests/integration/test_first_reported.py
- tests/integration/test_misattributed_hidden.py
- tests/integration/test_nonprofit_search.py
- tests/integration/test_page_budgets.py
- tests/integration/test_python_client.py
- tests/integration/test_search_and_profiles.py
- tests/integration/test_security_headers.py
- tests/integration/test_shares_splits.py
- tests/integration/test_site_pages.py
- tests/integration/test_successions.py
- tests/unit/test_chat_intents_c13.py
