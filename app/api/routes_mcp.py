"""MCP server over the public API (GH #22).

`POST /mcp` speaks the Model Context Protocol's Streamable HTTP transport with plain JSON
responses: JSON-RPC 2.0 for `initialize`, `ping`, `tools/list` and `tools/call`. Each tool is a
call to the documented REST endpoint, made in process with the caller's own key and address,
so the same authentication, demo limits, quotas and usage metering apply, and every result keeps
the filing URL and accession number an agent needs to cite it.

Authentication (payments stage 1, docs/contracts/mcp-auth.md): an OAuth access token
(Authorization: Bearer pvat_...) issued for this endpoint, or an API key (X-API-Key, or as a
bearer token), or nothing for the demo key while MCP_ANONYMOUS_DEMO is on. A bad OAuth token, or no
credential with the demo off, is a 401 whose WWW-Authenticate names the protected resource
metadata, so an MCP client starts the sign-in. A tool above the token's plan is a 403
insufficient_scope with a checkout_url for a person to pay. An OAuth call acts through the grant's
own key (app/api/dependencies.oauth_key_id), so the agent never holds an API key.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import DEMO_KEY, client_ip, oauth_key_id, public_origin
from app.core.errors import APIError
from app.services import nport
from app.services.fact_normalizer import SUPPORTED_METRICS
from app.services.ratios import DERIVED_METRICS

router = APIRouter(include_in_schema=False)

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "provenance", "title": "Provenance"}  # version: the app's (DX-15)
INSTRUCTIONS = (
    "Provenance answers questions about US public companies from their SEC filings, and about "
    "new listings in the UK and the EU. Every figure and filing has a source_url on "
    "sec.gov (or the regulator) and an accession number: cite them whenever you state a value. "
    "Find a company with search_companies first, then use its CIK. Values are as reported; a "
    "missing value means the filings did not contain it, not zero. Not investment advice."
)
MAX_TEXT = 60_000  # characters per tool result, so one call cannot flood the agent's context

_CIK = {
    "type": "string",
    "description": "The company: its SEC CIK (320193), or a ticker (AAPL, BRK.B), ISIN or LEI "
    "(AV-1); an ambiguous ticker returns the candidates",
}
_METRIC = {
    "type": "string",
    "enum": list(SUPPORTED_METRICS) + list(DERIVED_METRICS),
    "description": "A reported figure, or a derived one (margins, returns, free cash flow, "
    "ratios) that lists its two inputs",
}
_LIMIT = {"type": "integer", "minimum": 1, "maximum": 50, "default": 10}
_DATE = {"type": "string", "description": "YYYY-MM-DD"}

TOOLS: dict[str, dict[str, Any]] = {
    "search_companies": {
        "title": "Find a company",
        "description": "Find US public companies by ticker, CIK or name (former names and typos "
        "work). Returns each company's CIK, which the other tools take.",
        "path": "/v1/companies/search",
        "params": {"query": "q", "limit": "limit"},
        "schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Ticker, CIK or name"},
                "limit": _LIMIT,
            },  # fmt: skip
            "required": ["query"],
        },
    },
    "company_profile": {
        "title": "Company profile",
        "description": "A cited profile of one company: identity, latest annual figures, revenue "
        "by fiscal year, recent filings and leadership changes, each linked to its filing.",
        "path": "/v1/companies/{cik}/profile",
        "params": {},
        "schema": {"type": "object", "properties": {"cik": _CIK}, "required": ["cik"]},
    },
    # AV-11: the name says overview, so it calls the overview (its compact view, AV-8); the
    # profile it used to call is company_profile
    "company_overview": {
        "title": "Company overview (key statistics)",
        "description": "About thirty filed figures in one call: the latest fiscal year's "
        "revenue, income, cash flow and balance items (with the year-before change), margins, "
        "returns, trailing twelve months and the cover share count, each with its period and "
        "filing. An older year's figure is marked stale. No price, market cap or multiple.",
        "path": "/v1/companies/{cik}/overview",
        "params": {"fields": "fields", "as_of": "as_of"},
        "fixed": {"view": "compact"},
        "schema": {
            "type": "object",
            "properties": {
                "cik": _CIK,
                "fields": {
                    "type": "string",
                    "description": "Comma-separated fields to return, "
                    "e.g. revenue,net_margin,revenue_ttm (all when omitted)",
                },
                "as_of": _DATE,
            },  # fmt: skip
            "required": ["cik"],
        },
    },
    "get_figures": {
        "title": "Financial figures",
        "description": "Reported values of one metric for a company, newest first, each with its "
        "filing (source_url, accession_number, form_type, filed_date). Set as_of to see only "
        "what had been filed by that date.",
        "path": "/v1/companies/{cik}/facts",
        "params": {"metric": "metric", "period": "period", "as_of": "as_of", "limit": "limit"},
        "schema": {
            "type": "object",
            "properties": {
                "cik": _CIK,
                "metric": _METRIC,
                "period": {"type": "string", "enum": ["annual", "quarterly"], "default": "annual"},
                "as_of": _DATE,
                "limit": _LIMIT,
            },
            "required": ["cik", "metric"],
        },
    },
    "company_connections": {
        "title": "Insiders, subsidiaries and 5% holders",
        "description": "A company's connections: directors, officers and 10% owners (Forms 3, 4, "
        "5) and the other companies they report on, holders above 5% (Schedules 13D/G) and "
        "subsidiaries (exhibit 21). Each edge carries the filing it comes from; as_of uses only "
        "filings made by that date.",
        "path": "/v1/companies/{cik}/graph",
        "params": {"include": "include", "as_of": "as_of", "former": "former"},
        "schema": {
            "type": "object",
            "properties": {
                "cik": _CIK,
                "include": {
                    "type": "string",
                    "description": "Comma-separated: insiders, interlocks, subsidiaries, holders",
                },
                "as_of": _DATE,
                "former": {
                    "type": "boolean",
                    "description": "Include former insiders and holders now below 5%",
                },
            },
            "required": ["cik"],
        },
    },
    "insider_transactions": {
        "title": "Insider purchases and sales",
        "description": "Transactions reported on Forms 3, 4 and 5, newest first: who, role, "
        "code (P purchase, S sale, A award, M exercise, F tax withholding...), shares, price "
        "and holdings after, each with its filing.",
        "path": "/v1/companies/{cik}/insider-transactions",
        "params": {"code": "code", "since": "since", "as_of": "as_of", "limit": "limit"},
        "schema": {
            "type": "object",
            "properties": {
                "cik": _CIK,
                "code": {"type": "string", "description": "Comma-separated codes, e.g. P,S"},
                "since": _DATE,
                "as_of": _DATE,
                "limit": _LIMIT,
            },
            "required": ["cik"],
        },
    },
    "institutional_ownership": {
        "title": "Institutional holders (13F)",
        "description": "Institutional investment managers holding a company's shares at the "
        "latest complete quarter, from Forms 13F: holder count and change, new/added/reduced/"
        "exited counts, institutional percentage (derived from the cover-page shares "
        "outstanding) and the largest holders by value, each with its 13F filing. as_of uses "
        "only 13Fs filed by that date.",
        "path": "/v1/companies/{cik}/ownership",
        "params": {"as_of": "as_of", "limit": "limit"},
        "schema": {
            "type": "object",
            "properties": {"cik": _CIK, "as_of": _DATE, "limit": _LIMIT},
            "required": ["cik"],
        },
    },
    "company_fund_holders": {
        "title": "Fund holders (Form N-PORT)",
        "description": "Registered funds and ETFs that reported holding a company on Form "
        "N-PORT: each fund series' latest report in the window (an NPORT-P/A replaces its "
        "original) and its holdings of the company as filed: shares, value in US dollars and the "
        "percentage of the fund's net assets, long or short, each with its N-PORT filing. Each "
        "fund reports as of its own report_date, so rows are not one point in time; never add "
        "classes or funds together. Only holdings identified as the company's are shown; money "
        "market funds do not file N-PORT. as_of uses only filings made, and data sets published, "
        "by that date. Information about what funds reported, not signals. Not investment "
        "advice.",
        "path": "/v1/companies/{cik}/fund-holders",
        "params": {
            "since": "since",
            "until": "until",
            "as_of": "as_of",
            "sort": "sort",
            "limit": "limit",
        },  # fmt: skip
        "schema": {
            "type": "object",
            "properties": {
                "cik": _CIK,
                "since": {**_DATE, "description": "Report dates on or after (YYYY-MM-DD)"},
                "until": {
                    **_DATE,
                    "description": "Report dates on or before (YYYY-MM-DD); "
                    "default the latest report date with holdings",
                },  # fmt: skip
                "as_of": _DATE,
                "sort": {"type": "string", "enum": list(nport.SORTS), "default": "value"},
                "limit": _LIMIT,
            },
            "required": ["cik"],
        },
    },
    "company_statements": {
        "title": "Financial statements",
        "description": "A whole income statement, balance sheet or cash flow statement for up "
        "to 20 fiscal years (or 80 quarters): one row per line item, one cell per period, each "
        "value with its filing (source_url, accession_number and more). Values are as reported; "
        "derived rows (margins, free cash flow) and derived quarters say derived and list their "
        "inputs. A row with split_break mixes share bases across two adjacent years. as_of uses "
        "only figures filed by that date.",
        "path": "/v1/companies/{cik}/statements/{statement}",
        "params": {"period": "period", "periods": "periods", "as_of": "as_of"},
        "schema": {
            "type": "object",
            "properties": {
                "cik": _CIK,
                "statement": {"type": "string", "enum": ["income", "balance", "cash_flow"]},
                "period": {"type": "string", "enum": ["annual", "quarterly"], "default": "annual"},
                "periods": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 80,
                    "description": "Columns: up to 20 annual, 80 quarterly",
                },
                "as_of": _DATE,
            },  # fmt: skip
            "required": ["cik", "statement"],
        },
    },
    "company_dividends": {
        "title": "Company dividends",
        "description": "Dividends declared per share by fiscal year or quarter, each with its "
        "filing (10-K or 10-Q, source_url): as reported in that filing's share basis, with a "
        "split_adjusted value on today's basis from reviewed splits only. payout_ratio is "
        "derived: declared per share over diluted EPS from the same filing. Derived quarters "
        "say derived and list their inputs. No dividend yield (no prices). data is empty when "
        "no dividend per share is reported. Information, not signals.",
        "path": "/v1/companies/{cik}/dividends",
        "params": {"period": "period", "periods": "periods", "as_of": "as_of"},
        "schema": {
            "type": "object",
            "properties": {
                "cik": _CIK,
                "period": {"type": "string", "enum": ["annual", "quarterly"], "default": "annual"},
                "periods": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 80,
                    "description": "Up to 20 annual, 80 quarterly",
                },
                "as_of": _DATE,
            },  # fmt: skip
            "required": ["cik"],
        },
    },
    "company_activists": {
        "title": "Company activist stakes",
        "description": "The company's Schedule 13D filers, one entry per filer chain (a 13D and "
        "its 13D/As): the group's percent and shares as filed, the change at each amendment, "
        "current or exited, a switch from a passive 13G, and Item 4 (Purpose of Transaction) "
        "quoted as filed with the filing that states it. Structured filings since December "
        "2024. Quote purpose.excerpt only as filed, with its source_url; never summarise it. "
        "Information, not signals; not investment advice.",
        "path": "/v1/companies/{cik}/activists",
        "params": {"status": "status", "as_of": "as_of"},
        "schema": {
            "type": "object",
            "properties": {
                "cik": _CIK,
                "status": {"type": "string", "enum": ["current", "all"], "default": "current"},
                "as_of": _DATE,
            },  # fmt: skip
            "required": ["cik"],
        },
    },
    "company_fails_to_deliver": {
        "title": "Company fails-to-deliver",
        "description": "The SEC's fails-to-deliver for the company's shares, one table per "
        "symbol and share class (never add classes together), by settlement date, from July "
        "2009. quantity is the balance of shares that had failed to settle and were still "
        "outstanding on that settlement date, across all clearing members (NSCC), as the SEC "
        "publishes it: a running balance, not the day's new fails, and it does not show how old "
        "the fails are; say so whenever you quote it. A date with no row had no fails balance, "
        "or its file is not yet published. price is the previous day's close as filed; value is "
        "derived. Name the SEC file (source.file). Fails-to-deliver can occur for many reasons on "
        "both purchases and sales and are not evidence of improper short selling; never "
        "describe them as such. Information, not signals; not investment advice.",
        "path": "/v1/companies/{cik}/fails-to-deliver",
        "params": {"since": "since", "until": "until", "as_of": "as_of"},
        "schema": {
            "type": "object",
            "properties": {"cik": _CIK, "since": _DATE, "until": _DATE, "as_of": _DATE},
            "required": ["cik"],
        },
    },
    "activist_stakes": {
        "title": "Activist stakes across companies",
        "description": "Schedule 13D and 13D/A filings across companies in a window (at most "
        "366 days; the last 30 by default), newest first, each with its kind from the filer's "
        "chain: new (original 13D), switched (from a 13G), increased, decreased, exited (under "
        "5%), amended. Each row cites its filing (source_url). Information, not signals; not "
        "investment advice.",
        "path": "/v1/activists",
        "params": {
            "since": "since",
            "until": "until",
            "kind": "kind",
            "min_percent": "min_percent",
            "limit": "limit",
            "offset": "offset",
        },
        "schema": {
            "type": "object",
            "properties": {
                "since": _DATE,
                "until": _DATE,
                "kind": {
                    "type": "string",
                    "enum": ["new", "increased", "decreased", "exited", "switched", "all"],
                    "default": "new",
                },
                "min_percent": {"type": "number", "minimum": 5, "maximum": 100},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50},
                "offset": {"type": "integer", "minimum": 0, "maximum": 5000, "default": 0},
            },  # fmt: skip
        },
    },
    "company_timeline": {
        "title": "Company timeline",
        "description": "One company's history on one list, newest first: filings, 8-K events, "
        "officer and auditor changes, IPO milestones, insider activity and 13F quarters, each "
        "linking its filing. Information, not signals. as_of uses only filings made by that "
        "date.",
        "path": "/v1/companies/{cik}/timeline",
        "params": {
            "types": "types",
            "from": "from",
            "to": "to",
            "as_of": "as_of",
            "limit": "limit",
        },  # fmt: skip
        "schema": {
            "type": "object",
            "properties": {
                "cik": _CIK,
                "types": {
                    "type": "string",
                    "description": "Comma-separated: filing, 8k_item, "
                    "officer_change, auditor_change, ipo, insider, 13f_quarter",
                },
                "from": _DATE,
                "to": _DATE,
                "as_of": _DATE,
                "limit": _LIMIT,
            },  # fmt: skip
            "required": ["cik"],
        },
    },
    "executive_pay": {
        "title": "Executive pay versus performance",
        "description": "The proxy's pay-versus-performance table, as disclosed: for each fiscal "
        "year the PEO's Summary Compensation Table total and compensation actually paid, the "
        "average for the other named executives, company and peer TSR, net income and the "
        "company-selected measure, each linking its proxy. Per-executive rows are not tagged. "
        "Information, not signals. Not investment advice.",
        "path": "/v1/companies/{cik}/executive-pay",
        "params": {"as_of": "as_of"},
        "schema": {
            "type": "object",
            "properties": {"cik": _CIK, "as_of": _DATE},
            "required": ["cik"],
        },
    },  # fmt: skip
    "insider_plans": {
        "title": "Trading plans and proposed sales",
        "description": "Rule 10b5-1 and other trading plans adopted or terminated by directors "
        "and officers (Item 408(a), from 10-Q and 10-K), and Form 144 notices of proposed sale, "
        "each with the Form 4 sale that followed when one matches (the rule is in notes). "
        "Information, not signals. Not investment advice.",
        "path": "/v1/companies/{cik}/insider-plans",
        "params": {"since": "since", "as_of": "as_of", "limit": "limit"},
        "schema": {
            "type": "object",
            "properties": {"cik": _CIK, "since": _DATE, "as_of": _DATE, "limit": _LIMIT},
            "required": ["cik"],
        },
    },  # fmt: skip
    "filing_changes": {
        "title": "What changed in a 10-K",
        "description": "Risk factors and MD&A headings added, removed and reworded in an annual "
        "report against the previous one, with each section's text and both filing links. Give "
        "cik for the latest 10-K (filed by as_of), or accession for one report. Only for the "
        "companies read for this; otherwise changes_not_available with the reason.",
        "path": "/v1/companies/{cik}/changes",
        "params": {"as_of": "as_of"},
        "schema": {
            "type": "object",
            "properties": {
                "cik": _CIK,
                "as_of": _DATE,
                "accession": {
                    "type": "string",
                    "pattern": r"^\d{10}-\d{2}-\d{6}$",
                    "description": "One annual report, e.g. 0000320193-25-000079",
                },
            },
        },
    },  # fmt: skip
    "filing_section": {
        "title": "10-K item as filed",
        "description": "One 10-K item's text as filed (item 1A Risk Factors or 7 MD&A), with its "
        "heading, the primary document on EDGAR Archives (document.url) and where the text sits "
        "in the document's text as read (offsets). Quote text only as filed, with document.url; "
        "never summarise it as the filing's own words. Items 1A and 7 of the latest two 10-Ks for "
        "the companies read are held; other items are not read yet (section_not_held).",
        "path": "/v1/filings/{accession}/sections/{item}",
        "params": {},
        "schema": {
            "type": "object",
            "properties": {
                "accession": {
                    "type": "string",
                    "pattern": r"^\d{10}-\d{2}-\d{6}$",
                    "description": "One 10-K, e.g. 0000320193-26-000026",
                },
                "item": {"type": "string", "enum": ["1A", "7"]},
            },
            "required": ["accession", "item"],
        },
    },
    "company_calendar": {
        "title": "Company calendar",
        "description": "Dated items for one company: filing deadlines (derived from the filer "
        "category and the report periods, with the rule and the report that met each one), "
        "late-filing notices, IPO lock-up and quiet-period ends, and Form 144 windows.",
        "path": "/v1/companies/{cik}/calendar",
        "params": {"from": "from", "to": "to", "kinds": "kinds"},
        "schema": {
            "type": "object",
            "properties": {
                "cik": _CIK,
                "from": _DATE,
                "to": _DATE,
                "kinds": {
                    "type": "string",
                    "description": "Comma-separated: filing_deadline, "
                    "late_notice, lockup_expiry, quiet_period_end, proposed_sale_window_end",
                },
            },
            "required": ["cik"],
        },
    },  # fmt: skip
    "corporate_tree": {
        "title": "Corporate tree",
        "description": "The company's direct and ultimate accounting parents (or GLEIF's stated "
        "reason there is none), the entities that report it as their parent, and its latest "
        "exhibit 21 subsidiaries with an LEI where exactly one matches by name and "
        "jurisdiction. GLEIF Level 2 data, CC0.",
        "path": "/v1/companies/{cik}/corporate-tree",
        "params": {"children_limit": "children_limit", "subsidiaries_limit": "subsidiaries_limit"},
        "schema": {
            "type": "object",
            "properties": {"cik": _CIK, "children_limit": _LIMIT, "subsidiaries_limit": _LIMIT},
            "required": ["cik"],
        },
    },  # fmt: skip
    "comment_letters": {
        "title": "SEC comment letters",
        "description": "The SEC's comment letters to the company and its responses, grouped by "
        "review (file number), with topics tagged from a reviewed keyword list (revenue "
        "recognition, non-GAAP, segments, impairment, MD&A, ...) and whether the review closed. "
        "Each letter links its filing.",
        "path": "/v1/companies/{cik}/comment-letters",
        "params": {"since": "since", "topic": "topic", "limit": "limit"},
        "schema": {
            "type": "object",
            "properties": {
                "cik": _CIK,
                "since": _DATE,
                "limit": _LIMIT,
                "topic": {
                    "type": "string",
                    "description": "revenue_recognition, non_gaap, "
                    "segments, impairment, mdna, income_taxes, disclosure_controls, climate, "
                    "cybersecurity, crypto, going_concern, related_parties, other",
                },
            },
            "required": ["cik"],
        },
    },  # fmt: skip
    "private_raises": {
        "title": "Private raises (Form D)",
        "description": "Form D notices of exempt offerings, newest first: issuer, industry group, "
        "amount offered and sold, investors, first sale, exemptions, each linking its Form D. "
        "Filter by industry group as filed (e.g. Biotechnology, Other Technology, Pooled "
        "Investment Fund), state, min_amount (USD), from/to (filing date) and exemption, or "
        "give cik for one issuer. Self-reported by the issuer on Form D; amounts as filed.",
        "path": "/v1/private-raises",
        "params": {
            "industry": "industry",
            "state": "state",
            "min_amount": "min_amount",
            "from": "from",
            "to": "to",
            "exemption": "exemption",
            "limit": "limit",
        },
        "schema": {
            "type": "object",
            "properties": {
                "cik": _CIK,
                "industry": {"type": "string"},
                "state": {"type": "string"},
                "min_amount": {"type": "number", "minimum": 0},
                "from": _DATE,
                "to": _DATE,
                "exemption": {"type": "string", "description": "06b, 06c, 04, 3C.1, 3C.7, ..."},
                "limit": _LIMIT,
            },
        },
    },  # fmt: skip
    "company_segments": {
        "title": "Segments",
        "description": "Revenue and segment profit (operating income, or pretax income for "
        "banks) by business segment, geography and product, for up to three fiscal years, from "
        "the latest annual report; each kind says whether the segments add up to the "
        "consolidated figure (status ok or unreconciled) and links its filing.",
        "path": "/v1/companies/{cik}/segments",
        "params": {"as_of": "as_of"},
        "schema": {
            "type": "object",
            "properties": {"cik": _CIK, "as_of": _DATE},
            "required": ["cik"],
        },
    },
    "companies_going_public": {
        "title": "Companies going public",
        "description": "First-time registrants going public, newest activity first, with the "
        "stage reached (confidential DRS, filed S-1/F-1 or Form 10, amended, effective, listing "
        "8-A/CERT, priced 424B4, withdrawn) and the filing behind each milestone. EDGAR is read "
        "every hour.",
        "path": "/v1/ipos",
        "params": {
            "days": "days",
            "since": "since",
            "stage": "stage",
            "kind": "kind",
            "limit": "limit",
        },  # fmt: skip
        "schema": {
            "type": "object",
            "properties": {
                "days": {"type": "integer", "description": "Activity in the last N days (90)"},
                "since": _DATE,
                "stage": {
                    "type": "string",
                    "description": "confidential, filed, amended, effective, listing, priced "
                    "or withdrawn",
                },
                "kind": {"type": "string", "description": "ipo or spin_off"},
                "limit": _LIMIT,
            },
        },
    },
    "list_filings": {
        "title": "Recent filings",
        "description": "A company's SEC filings, newest first, with links to each filing.",
        "path": "/v1/companies/{cik}/filings",
        "params": {"form_type": "form_type", "since": "since", "limit": "limit"},
        "schema": {
            "type": "object",
            "properties": {
                "cik": _CIK,
                "form_type": {"type": "string", "description": "e.g. 10-K, 10-Q, 8-K, S-1"},
                "since": _DATE,
                "limit": _LIMIT,
            },
            "required": ["cik"],
        },
    },
    "rank_companies": {
        "title": "Rank companies by a metric",
        "description": "Companies ranked by a metric for one calendar year, optionally as known "
        "on a date. One row per company with its filing.",
        "path": "/v1/facts/screen",
        "params": {
            "metric": "metric",
            "year": "year",
            "as_of": "as_of",
            "order": "order",
            "limit": "limit",
        },  # fmt: skip
        "schema": {
            "type": "object",
            "properties": {
                "metric": _METRIC,
                "year": {"type": "integer", "minimum": 2000, "maximum": 2100},
                "as_of": _DATE,
                "order": {"type": "string", "enum": ["desc", "asc"], "default": "desc"},
                "limit": _LIMIT,
            },
            "required": ["metric", "year"],
        },
    },
    "screen_insider_trades": {
        "title": "Screen insider buys and sales",
        "description": "Open-market insider purchases (Form 4 code P) and sales (S) across "
        "companies, one row per Form 4, code and share class, with value, the 10b5-1 box, "
        "F-03 cluster buying and amendments listed. Information, not signals; not investment "
        "advice.",
        "path": "/v1/insider-transactions",
        "params": {
            "type": "type",
            "since": "since",
            "until": "until",
            "as_of": "as_of",
            "min_value": "min_value",
            "max_value": "max_value",
            "role": "role",
            "title": "title",
            "cik": "cik",
            "owner_cik": "owner_cik",
            "plan_10b5_1": "plan_10b5_1",
            "cluster": "cluster",
            "sort": "sort",
            "limit": "limit",
            "offset": "offset",
        },  # fmt: skip
        "schema": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": ["buy", "sell", "all"], "default": "all"},
                "since": _DATE,
                "until": _DATE,
                "as_of": _DATE,
                "min_value": {"type": "number", "description": "USD"},
                "max_value": {"type": "number", "description": "USD"},
                "role": {
                    "type": "string",
                    "description": "director, officer, ten_percent_owner, other (comma-separated)",
                },  # fmt: skip
                "title": {
                    "type": "string",
                    "description": "words of the officer title; "
                    "comma-separated alternatives, e.g. ceo,chief executive",
                },  # fmt: skip
                "cik": _CIK,
                "owner_cik": _CIK,
                "plan_10b5_1": {"type": "boolean"},
                "cluster": {"type": "boolean"},
                "sort": {"type": "string", "enum": ["date", "value", "filed"], "default": "date"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50},
                "offset": {"type": "integer", "minimum": 0, "maximum": 5000, "default": 0},
            },
        },
    },
    "search_managers": {
        "title": "Find fund managers (Form 13F)",
        "description": "Institutional investment managers that file Form 13F, by name or CIK, "
        "with their latest quarter, positions and value.",
        "path": "/v1/managers",
        "params": {"query": "q", "limit": "limit"},
        "schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            "required": ["query"],
        },  # fmt: skip
    },
    "manager_portfolio": {
        "title": "A fund manager's 13F portfolio",
        "description": "A manager's positions for a quarter (per company and share class), "
        "changes against the quarter before on shares (new, added, reduced, unchanged; "
        "split-adjusted), exits and quarter history, each linked to its 13F. A manager that "
        "filed only a 13F notice lists the managers reporting for it. Holdings are as of the "
        "quarter end, filed up to 45 days later. Information, not signals.",
        "path": "/v1/managers/{cik}",
        "params": {
            "quarter": "quarter",
            "as_of": "as_of",
            "sort": "sort",
            "limit": "limit",
            "offset": "offset",
        },  # fmt: skip
        "schema": {
            "type": "object",
            "properties": {
                "cik": {
                    "type": "string",
                    "description": "The manager's SEC CIK (search_managers finds it)",
                },  # fmt: skip
                "quarter": _DATE,
                "as_of": _DATE,
                "sort": {"type": "string", "enum": ["value", "change", "name"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 100},
                "offset": {"type": "integer", "minimum": 0, "maximum": 10000},
            },
            "required": ["cik"],
        },
    },
    "fund_activity": {
        "title": "Most bought or sold by funds",
        "description": "Companies ranked by how many 13F managers opened or added against "
        "reduced or exited in a quarter (shares, split-adjusted; mergers, listings and splits "
        "left out, named in the notes). Information, not signals.",
        "path": "/v1/managers/activity",
        "params": {
            "quarter": "quarter",
            "direction": "direction",
            "min_holders": "min_holders",
            "limit": "limit",
        },  # fmt: skip
        "schema": {
            "type": "object",
            "properties": {
                "quarter": _DATE,
                "direction": {"type": "string", "enum": ["bought", "sold"], "default": "bought"},
                "min_holders": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 20},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50},
            },
        },
    },
    "search_filings": {
        "title": "Search inside filings",
        "description": "Full-text search over stored filing sections (10-K risk factors and "
        "MD&A, prospectus sections, earnings releases, 8-K officer changes): words by stem, "
        '"quoted phrases" exactly as written, `or`, `-` to exclude. Each hit has its filing, '
        "a snippet and the sec.gov/Archives document; coverage says what is searchable.",
        "path": "/v1/search/filings",
        "params": {
            "query": "q",
            "cik": "cik",
            "form": "form",
            "section": "section",
            "filed_from": "filed_from",
            "as_of": "filed_to",
            "sort": "sort",
            "limit": "limit",
            "offset": "offset",
        },  # fmt: skip
        "schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": 'e.g. "going concern" tariffs'},
                "cik": _CIK,
                "form": {"type": "string", "description": "comma-separated, e.g. 10-K,S-1"},
                "section": {
                    "type": "string",
                    "description": "annual_report, prospectus, "
                    "earnings_release, 8k_officers, or an item code",
                },  # fmt: skip
                "filed_from": _DATE,
                "as_of": _DATE,
                "sort": {"type": "string", "enum": ["date", "relevance"], "default": "date"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
                "offset": {"type": "integer", "minimum": 0, "maximum": 500, "default": 0},
            },
            "required": ["query"],
        },
    },
    "recent_events": {
        "title": "Event feed",
        "description": "New SEC filings, officer changes from 8-K item 5.02 and listing events, "
        "in order. event_type narrows to what a filing means: sec.ipo_priced (an IPO's final "
        "prospectus), sec.restatement (8-K 4.02), "
        "sec.auditor_change (4.01), sec.bankruptcy (1.03), sec.material_agreement (1.01), "
        "sec.acquisition_completed (2.01), sec.change_in_control (5.01), sec.results (2.02), "
        "sec.shareholder_vote (5.07), sec.late_filing (NT 10-K/Q), sec.deregistration "
        "(Form 15), sec.delisting (Form 25), sec.tender_offer (SC TO-T), sec.merger_proxy "
        "(DEFM14A), sec.officer_change. Pass next_cursor back as after to continue. For webhook "
        "alerts on these types across companies, a Builder key can POST /v1/type-watches.",
        "path": "/v1/events",
        "params": {
            "types": "types",
            "event_type": "event_type",
            "cik": "cik",
            "form_type": "form_type",
            "since": "since",
            "after": "after",
            "limit": "limit",
        },  # fmt: skip
        "schema": {
            "type": "object",
            "properties": {
                "types": {
                    "type": "string",
                    "description": "filing, leadership, listing (comma-separated)",
                },  # fmt: skip
                "event_type": {
                    "type": "string",
                    "description": "Comma-separated, e.g. sec.restatement,sec.bankruptcy",
                },
                "cik": _CIK,
                "form_type": {"type": "string"},
                "since": {
                    "type": "string",
                    "description": "ISO 8601 time, e.g. 2026-11-01T00:00:00Z",
                },
                "after": {"type": "string", "description": "next_cursor from the last call"},
                "limit": _LIMIT,
            },
        },
    },
    "listing_events": {
        "title": "New listings in the UK and the EU",
        "description": "New listings, delistings and suspensions on covered venues. A "
        "new_listing is an instrument first traded on a venue, not an IPO determination.",
        "path": "/v1/markets/events",
        "params": {
            "event_type": "event_type",
            "region": "region",
            "mic": "mic",
            "since": "since",
            "limit": "limit",
        },  # fmt: skip
        "schema": {
            "type": "object",
            "properties": {
                "event_type": {
                    "type": "string",
                    "description": "One event type per call",
                    "enum": [
                        "new_listing",
                        "delisting",
                        "suspended",
                        "reinstated",
                        "modified",
                        "ipo",
                    ],
                },  # fmt: skip
                "region": {"type": "string", "enum": ["europe", "uk"]},
                "mic": {"type": "string", "description": "Venue MIC, e.g. XLON"},
                "since": _DATE,
                "limit": _LIMIT,
            },
        },
    },
}


# AV-15: the earnings, shares, splits, market calendar and Form 25 tools
TOOLS.update({
    "company_earnings": {
        "title": "Earnings releases",
        "description": "A company's reported results by quarter or year: revenue, net income and "
        "EPS from its filings, each with the release or report it came from. No estimates.",
        "path": "/v1/companies/{cik}/earnings",
        "params": {"period": "period", "limit": "limit", "as_of": "as_of"},
        "schema": {"type": "object", "properties": {
            "cik": _CIK, "period": {"type": "string", "enum": ["quarterly", "annual"]},
            "limit": _LIMIT, "as_of": _DATE}, "required": ["cik"]},
    },
    "company_shares": {
        "title": "Shares outstanding",
        "description": "Shares outstanding over time as the company reports them (cover page and "
        "statements), each with its filing; split-adjusted where a split is known.",
        "path": "/v1/companies/{cik}/shares",
        "params": {"period": "period", "from": "from", "as_of": "as_of"},
        "schema": {"type": "object", "properties": {
            "cik": _CIK, "period": {"type": "string", "enum": ["quarterly", "annual"]},
            "from": _DATE, "as_of": _DATE}, "required": ["cik"]},
    },
    "company_splits": {
        "title": "Stock splits",
        "description": "Each stock split as the company's own filing states it, quoted, with its "
        "announcement 8-K and the XBRL ratio where found.",
        "path": "/v1/companies/{cik}/splits",
        "params": {"as_of": "as_of"},
        "schema": {"type": "object", "properties": {"cik": _CIK, "as_of": _DATE},
                   "required": ["cik"]},
    },
    "market_calendar": {
        "title": "Market calendar",
        "description": "What happens across every company in a date range (at most 92 days): "
        "earnings releases filed and expected, filing deadlines, late notices, IPOs, splits.",
        "path": "/v1/calendar/market",
        "params": {"from": "from", "to": "to", "kinds": "kinds", "limit": "limit"},
        "schema": {"type": "object", "properties": {
            "from": _DATE, "to": _DATE,
            "kinds": {"type": "string",
                      "description": "earnings,filing_deadline,late_notice,ipo,split"},
            "limit": _LIMIT}},
    },
    "company_form25": {
        "title": "Form 25 notices",
        "description": "Each Form 25 removing a class of securities from an exchange, with the "
        "class as filed (notes, warrants, preferred ...). Only a common stock class means the "
        "shares left the exchange.",
        "path": "/v1/companies/{cik}/form25",
        "params": {"as_of": "as_of", "limit": "limit"},
        "schema": {"type": "object", "properties": {"cik": _CIK, "as_of": _DATE, "limit": _LIMIT},
                   "required": ["cik"]},
    },
})  # fmt: skip

# AV-15: the company argument is `company` (a CIK, ticker, ISIN or LEI); `cik` still works
_COMPANY = {"type": "string",
            "description": "CIK (320193), ticker (AAPL), ISIN or LEI; an ambiguous ticker lists "
            "the candidates"}  # fmt: skip
for _t in TOOLS.values():
    _props = _t["schema"]["properties"]
    if _props.get("cik") is _CIK:
        _t["schema"]["properties"] = {
            ("company" if k == "cik" else k): (_COMPANY if k == "cik" else v)
            for k, v in _props.items()}  # fmt: skip
        _t["schema"]["required"] = ["company" if r == "cik" else r
                                    for r in _t["schema"].get("required", [])]  # fmt: skip
        _t["company_arg"] = True

# AV-15: toolsets. tools/list shows the core set unless the connection asks for more
# (/mcp?toolsets=core,ownership, or all; or the X-MCP-Toolsets header); every tool can be called.
TOOLSETS: dict[str, tuple[str, list[str]]] = {
    "core": ("Find a company, its key figures, statements, filings and timeline",
             ["search_companies", "company_overview", "get_figures", "company_statements",
              "list_filings", "company_timeline"]),
    "financials": ("Profile, dividends, segments, earnings, shares, splits and rankings",
                   ["company_profile", "company_dividends", "company_segments",
                    "company_earnings", "company_shares", "company_splits", "rank_companies"]),
    "ownership": ("Insiders, 13F managers, fund holders, activists, pay and the corporate tree",
                  ["company_connections", "insider_transactions", "institutional_ownership",
                   "company_fund_holders", "screen_insider_trades", "insider_plans",
                   "search_managers", "manager_portfolio", "fund_activity", "company_activists",
                   "activist_stakes", "executive_pay", "corporate_tree"]),
    "filings": ("Filing text, changes, search, comment letters, Form 25, fails-to-deliver, "
                "private raises",
                ["filing_changes", "filing_section", "search_filings", "comment_letters",
                 "company_form25", "company_fails_to_deliver", "private_raises"]),
    "events": ("Recent events, listing events, company and market calendars, IPOs",
               ["recent_events", "listing_events", "company_calendar", "market_calendar",
                "companies_going_public"]),
}  # fmt: skip
DEFAULT_TOOLSETS = ("core",)
LIST_TOOLSETS = {
    "name": "list_toolsets",
    "title": "List toolsets",
    "description": "More tools, by topic (financials, ownership, filings, events). Any tool "
    "can be called by name.",
    "inputSchema": {"type": "object", "properties": {}},
    "outputSchema": {"type": "object", "properties": {"toolsets": {"type": "array"},
                                                      "enabled": {"type": "array"},
                                                      "how": {"type": "string"}}},
    "annotations": {"readOnlyHint": True, "openWorldHint": False},
}  # fmt: skip


def enabled_toolsets(request: Request) -> list[str]:
    raw = request.query_params.get("toolsets") or request.headers.get("x-mcp-toolsets") or ""
    asked = [t.strip().lower() for t in raw.split(",") if t.strip()]
    if "all" in asked:
        return list(TOOLSETS)
    return [t for t in asked if t in TOOLSETS] or list(DEFAULT_TOOLSETS)


def list_toolsets(request: Request) -> dict[str, Any]:
    on = enabled_toolsets(request)
    return {
        "toolsets": [
            {"name": n, "description": d, "tools": tools, "enabled": n in on}
            for n, (d, tools) in TOOLSETS.items()
        ],  # fmt: skip
        "enabled": on,
        "how": "Connect with /mcp?toolsets=" + ",".join(TOOLSETS) + " (or all) to list them; "
        "any tool can be called by name without listing it.",
    }


def _json_types(p: dict) -> list[str]:
    if "type" in p:
        t = p["type"]
        return t if isinstance(t, list) else [t]
    if "$ref" in p or "allOf" in p:
        return ["object"]
    out: list[str] = []
    for alt in p.get("anyOf") or p.get("oneOf") or []:
        for t in _json_types(alt):
            if t not in out:
                out.append(t)
    return out


def _response_refs(app, path: str) -> list[str]:
    """The names of the documented (DX-4) models of a GET route's 200, from the app's OpenAPI
    (two when the route answers in a full or a compact view)."""
    op = (app.openapi().get("paths", {}).get(path) or {}).get("get") or {}
    content = (op.get("responses", {}).get("200") or {}).get("content", {})
    schema = (content.get("application/json") or {}).get("schema", {})
    alts = schema.get("anyOf") or schema.get("oneOf") or [schema]
    return [x["$ref"].rsplit("/", 1)[-1] for x in alts if "$ref" in x]


def _tool_refs(app, name: str) -> list[str]:
    """The models a tool gets back: a tool that always asks for the compact view gets only it."""
    refs = _response_refs(app, TOOLS[name]["path"])
    if (TOOLS[name].get("fixed") or {}).get("view") == "compact":
        refs = [r for r in refs if r.startswith("Compact")] or refs
    return refs


def route_models(app, name: str) -> list[type]:
    """The pydantic models a tool's route documents for its 200."""
    from pydantic import BaseModel

    wanted, found, todo = set(_tool_refs(app, name)), {}, [BaseModel]
    while todo:
        cls = todo.pop()
        todo.extend(cls.__subclasses__())
        if cls.__name__ in wanted and cls.__module__.startswith("app."):
            found.setdefault(cls.__name__, cls)
    return [found[r] for r in _tool_refs(app, name) if r in found]


def output_schema(app, name: str) -> dict[str, Any] | None:
    """A compact JSON Schema of the tool's result, from its route's documented model (DX-4): the
    top-level fields and their JSON types (nested objects and arrays as such), so tools/list stays
    small; the full model is the route's schema in /openapi.json. Company tools add
    resolved_from."""
    cache = app.state.__dict__.setdefault("mcp_output_schemas", {})
    if name in cache:
        return cache[name]
    tool = TOOLS[name]
    comps = app.openapi()["components"]["schemas"]
    props: dict[str, dict] = {}
    open_ended = False  # a compact view adds each field asked for as a key of its own
    for ref in _tool_refs(app, name):
        open_ended = open_ended or comps[ref].get("additionalProperties") is True
        for k, p in comps[ref].get("properties", {}).items():
            types = props.setdefault(k, {"types": []})["types"]
            types.extend(t for t in _json_types(p) if t not in types)
    schema = None
    if props:
        out = {k: ({"type": v["types"][0] if len(v["types"]) == 1 else v["types"]}
                   if v["types"] else {}) for k, v in props.items()}  # fmt: skip
        if tool.get("company_arg"):  # the API's `resolved` is moved to resolved_from
            out.pop("resolved", None)
            out["resolved_from"] = {"type": "object"}
        schema = {"type": "object", "properties": out}
        if open_ended:
            schema["additionalProperties"] = True
    cache[name] = schema
    return schema


def tool_list(request: Request) -> list[dict[str, Any]]:
    names = [n for ts in enabled_toolsets(request) for n in TOOLSETS[ts][1]]
    out = []
    for name in names:
        t = TOOLS[name]
        item = {
            "name": name,
            "title": t["title"],
            "description": t["description"],
            "inputSchema": t["schema"],
            "annotations": {"readOnlyHint": True, "openWorldHint": False},
        }
        schema = output_schema(request.app, name)
        if schema:
            item["outputSchema"] = schema
        out.append(item)
    return [*out, LIST_TOOLSETS]


def _rpc_error(rid: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def _result(rid: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _sent_key(request: Request) -> str:
    """The key the caller sent, from X-API-Key or a bearer token; "" when none (a Basic or an
    empty Bearer header carries no key, QA F-096)."""
    key = request.headers.get("x-api-key")
    auth = request.headers.get("authorization", "")
    if not key and auth.lower().startswith("bearer "):
        key = auth[7:].strip()
    return key or ""


def _caller_key(request: Request) -> str:
    """The caller's key from X-API-Key or a bearer token; the public demo key otherwise."""
    return _sent_key(request) or DEMO_KEY


def _dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _text(payload: Any) -> str:
    """The result as JSON within MAX_TEXT, and always valid JSON: a statement keeps its latest
    columns, a list its first rows, with a "truncated" note saying how to ask for the rest."""
    text = _dumps(payload)
    if len(text) <= MAX_TEXT:
        return text
    too_large = _dumps({"truncated": "The result is too large; ask for fewer rows with limit."})
    if not isinstance(payload, dict):
        return too_large
    p = dict(payload)
    if isinstance(p.get("columns"), list) and isinstance(p.get("rows"), list):
        p["rows"] = [dict(r) for r in p["rows"]]
        while len(text) > MAX_TEXT and len(p["columns"]) > 1:
            p["columns"] = p["columns"][1:]
            for r in p["rows"]:
                r["cells"] = r.get("cells", [])[1:]
            p["truncated"] = (
                f"Only the latest {len(p['columns'])} periods fit in one result; ask for fewer "
                "with periods, or earlier ones with as_of."
            )
            text = _dumps(p)
    elif isinstance(p.get("data"), list):
        p["data"] = list(p["data"])
        while len(text) > MAX_TEXT and len(p["data"]) > 1:
            p["data"] = p["data"][: max(1, len(p["data"]) * 3 // 4)]
            p["truncated"] = (
                f"Only the first {len(p['data'])} rows fit in one result; ask for fewer with limit."
            )
            text = _dumps(p)
    return text if len(text) <= MAX_TEXT else too_large


async def call_tool(request: Request, name: str, args: dict[str, Any]) -> dict[str, Any]:
    tool = TOOLS[name]
    schema = tool["schema"]
    args = dict(args)
    if tool.get("company_arg"):  # AV-15: `company`, and `cik` as it was before
        if "cik" in args and "company" not in args:
            args["company"] = args.pop("cik")
        if args.get("company") not in (None, ""):
            args["cik"] = args.pop("company")
    known = set(schema["properties"]) | ({"cik"} if tool.get("company_arg") else set())
    missing = [k for k in schema.get("required", [])
               if args.get("cik" if k == "company" else k) in (None, "")]  # fmt: skip
    if missing:
        raise ValueError(f"missing argument: {', '.join(missing)}")
    unknown = sorted(set(args) - known)
    if unknown:
        raise ValueError(f"unknown argument: {', '.join(unknown)}")
    path = tool["path"]
    if name == "filing_changes" and args.get("accession"):
        acc = str(args["accession"]).strip()
        if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", acc):
            raise ValueError("accession must look like 0000320193-25-000079")
        path = f"/v1/filings/{acc}/changes"
    elif name == "filing_changes" and not args.get("cik"):
        raise ValueError("give cik or accession")
    if name == "private_raises" and args.get("cik"):
        path = f"/v1/companies/{_company_arg(args)}/private-raises"
    if "{cik}" in path:
        path = path.replace("{cik}", _company_arg(args))
    if "{accession}" in path:  # Q-09
        acc = str(args["accession"]).strip()
        if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", acc):
            raise ValueError("accession must look like 0000320193-26-000026")
        item = str(args["item"]).strip().upper()
        if item not in ("1A", "7"):
            raise ValueError("item must be 1A or 7")
        path = path.replace("{accession}", acc).replace("{item}", item)
    if "{statement}" in path:
        statement = str(args["statement"])
        if statement not in ("income", "balance", "cash_flow"):
            raise ValueError("statement must be income, balance or cash_flow")
        path = path.replace("{statement}", statement)
    params = {
        api: str(args[arg]).lower() if isinstance(args[arg], bool) else args[arg]
        for arg, api in tool["params"].items()
        if args.get(arg) not in (None, "")
    }
    params.update(tool.get("fixed") or {})  # always sent (company_overview: view=compact)
    transport = httpx.ASGITransport(app=request.app, client=(client_ip(request), 0))
    async with httpx.AsyncClient(transport=transport, base_url="http://mcp.internal") as http:
        headers = {"X-Provenance-Channel": "mcp"}
        if getattr(request.state, "mcp_principal", None) is None:
            headers["X-API-Key"] = _caller_key(request)  # OAuth: the grant's key, by context
        r = await http.get(path, params=params, headers=headers)
    try:
        body = r.json()
    except ValueError:
        body = {"error": {"code": "bad_response", "message": "The API returned no JSON."}}
    if r.status_code >= 400 or r.status_code == 202:
        err = body.get("error") or {}
        message = err.get("message") or f"HTTP {r.status_code}"
        if r.status_code == 202:
            message = "The company is being loaded; try again in a minute."
        return {
            "content": [{"type": "text", "text": f"{err.get('code', r.status_code)}: {message}"}],
            "isError": True,
        }
    if isinstance(body, dict) and tool.get("company_arg") and args.get("cik") not in (None, ""):
        resolved = body.pop("resolved", None)  # the API's own resolution of a ticker, ISIN, LEI
        raw = str(args["cik"]).strip()
        if resolved is None and raw.isdigit() and len(raw) <= 10:
            resolved = {"input": raw, "cik": raw.zfill(10), "matched_by": "cik"}
        if resolved is not None:
            body = {**body, "resolved_from": resolved}
    text = _text(body)
    result: dict[str, Any] = {"content": [{"type": "text", "text": text}], "isError": False}
    if isinstance(body, dict):
        result["structuredContent"] = json.loads(text)  # the same object the text holds
    return result


async def handle(request: Request, msg: Any) -> dict[str, Any] | None:
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        return _rpc_error(
            msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid request"
        )
    rid, method, params = msg.get("id"), msg["method"], msg.get("params") or {}
    if rid is None:  # a notification, e.g. notifications/initialized: nothing to answer
        return None
    if method == "initialize":
        asked = params.get("protocolVersion")
        version = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        return _result(
            rid,
            {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {**SERVER_INFO, "version": request.app.state.settings.app_version},
                "instructions": INSTRUCTIONS,
            },
        )
    if method == "ping":
        return _result(rid, {})
    if method == "tools/list":
        return _result(rid, {"tools": tool_list(request)})
    if method == "tools/call":
        name = params.get("name")
        if name == "list_toolsets":
            body = list_toolsets(request)
            return _result(rid, {"content": [{"type": "text", "text": _dumps(body)}],
                                 "structuredContent": body, "isError": False})  # fmt: skip
        if name not in TOOLS:
            return _rpc_error(rid, -32602, f"Unknown tool: {name}")
        if (short := await _plan_short(request, name)) is not None:
            return _result(rid, short)
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return _rpc_error(rid, -32602, "arguments must be an object")
        try:
            return _result(rid, await call_tool(request, name, args))
        except ValueError as exc:
            return _result(rid, {"content": [{"type": "text", "text": str(exc)}], "isError": True})
    return _rpc_error(rid, -32601, f"Method not found: {method}")


def _company_arg(args: dict) -> str:
    """A CIK, ticker, ISIN or LEI (AV-1): the replayed request resolves it like any caller's."""
    from app.services.identifiers import looks_like_identifier

    company = str(args["cik"]).strip()
    if not looks_like_identifier(company):
        raise ValueError(
            "cik must be a CIK (digits, e.g. 320193), a ticker (AAPL), an ISIN or an LEI"
        )
    return company.replace("/", "-")  # BRK/B: a slash would end the path segment


MAX_BODY = 256 * 1024  # a JSON-RPC message is small; refuse anything larger before reading it
MAX_BATCH = 20  # SEC-01 L-2: each call replays an API request; a batch is not a bulk channel


# Tools that need a paid plan: an OAuth caller below it gets a 403 insufficient_scope with a
# checkout_url (step-up), an API-key caller an error result naming the plan. Empty at launch:
# every tool is on every plan, and the plans differ in limits (owner's call to change).
TOOL_PLANS: dict[str, str] = {}


def _rank(plan: str) -> int:
    from app.core.plans import PLAN_RANK

    return PLAN_RANK.index(plan) if plan in PLAN_RANK else -1  # demo: below Free


class _NeedsPlan(Exception):
    def __init__(self, plan: str):
        self.plan = plan


def _metadata_url(request: Request) -> str:
    origin = public_origin(request, request.app.state.settings)
    return origin + "/.well-known/oauth-protected-resource"


def _challenge(
    request: Request, error: str | None = None, scope: str = "mcp", description: str | None = None
) -> str:
    parts = [f'resource_metadata="{_metadata_url(request)}"', f'scope="{scope}"']
    if error:
        parts.insert(0, f'error="{error}"')
    if description:
        parts.append(f'error_description="{description}"')
    return "Bearer " + ", ".join(parts)


def _authenticate(request: Request):
    """The OAuth principal, None for the API-key and demo paths, or an APIError (401)."""
    from app.db.session import session_factory
    from app.services.oauth.tokens import ACCESS_PREFIX, REFRESH_PREFIX, validate_access

    settings = request.app.state.settings
    auth = request.headers.get("authorization", "")
    bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    if bearer.startswith((ACCESS_PREFIX, REFRESH_PREFIX)):  # a refresh token is no access
        db = session_factory()()
        try:
            resource = public_origin(request, settings) + "/mcp"
            principal, why = validate_access(db, settings, bearer, resource)
            db.commit()  # the agents' key follows the account's plan (QA F-022)
        finally:
            db.close()
        if principal is None:
            return APIError(
                401,
                "invalid_token",
                "The access token is invalid, expired or not for this server; sign in again.",
                headers={"WWW-Authenticate": _challenge(request, "invalid_token", description=why)},
            )
        return principal
    if bearer or request.headers.get("x-api-key") or settings.mcp_anonymous_demo:
        return None  # an API key (checked by each replayed call), or the demo key
    return APIError(
        401,
        "unauthorized",
        "Sign in: this MCP server takes OAuth access tokens (or an API key in X-API-Key).",
        headers={"WWW-Authenticate": _challenge(request)},
    )


def _key_plan(request: Request) -> str:
    """The plan of the API key an MCP call came with (demo: below every plan)."""
    from sqlalchemy import select

    from app.core.security import hash_api_key
    from app.db.models import ApiKey
    from app.db.session import session_factory

    raw = _caller_key(request)
    if raw == DEMO_KEY or len(raw) > 200:
        return "demo"
    db = session_factory()()
    try:
        pepper = request.app.state.settings.api_key_pepper
        key = db.scalar(select(ApiKey).where(ApiKey.key_hash == hash_api_key(raw, pepper)))
    finally:
        db.close()
    return key.plan if key is not None and key.is_active else "demo"


async def _plan_short(request: Request, name: str) -> dict[str, Any] | None:
    """None when the caller's plan has the tool; an error result for an API key below it; for
    an OAuth caller below it, _NeedsPlan (the route answers 403)."""
    need = TOOL_PLANS.get(name)
    if need is None:
        return None
    principal = getattr(request.state, "mcp_principal", None)
    if principal is not None:
        if f"mcp:{need}" in principal.scope and _rank(principal.plan) >= _rank(need):
            return None
        raise _NeedsPlan(need)
    if _rank(await run_in_threadpool(_key_plan, request)) >= _rank(need):
        return None
    from app.api.routes_upgrade import checkout_page_url

    url = checkout_page_url(public_origin(request, request.app.state.settings), need)
    text = f"plan_upgrade_required: {name} needs the {need} plan or above. Upgrade at {url}"
    return {"content": [{"type": "text", "text": text}], "isError": True}


def _step_up(request: Request, need: str) -> APIError:
    from app.api.routes_upgrade import checkout_page_url
    from app.services.oauth.tokens import scopes_for_plan

    principal = request.state.mcp_principal
    origin = public_origin(request, request.app.state.settings)
    paid = _rank(principal.plan) >= _rank(need)  # the plan is there; the token predates it
    then = (
        "Sign in again to refresh the agent's access."
        if paid
        else "A person on the account can upgrade at checkout_url, then sign the agent in again."
    )
    return APIError(
        403,
        "insufficient_scope",
        f"This tool needs the {need} plan. {then}",
        headers={
            "WWW-Authenticate": _challenge(
                request,
                "insufficient_scope",
                " ".join(scopes_for_plan(need)),
                f"needs the {need} plan",
            )
        },
        details={
            "required_plan": need,
            "required_scope": f"mcp:{need}",
            "checkout_url": None if paid else checkout_page_url(origin, need),
        },
    )


@router.post("/mcp")
async def mcp(request: Request):
    principal = None
    settings = request.app.state.settings
    if settings.oauth_on:
        found = await run_in_threadpool(_authenticate, request)
        if isinstance(found, APIError):
            raise found
        principal = found
    elif not settings.mcp_anonymous_demo and not _sent_key(request):
        # QA F-083/F-096: the demo flag holds with OAuth off too; a call that sent no key (none,
        # or a header that carries none) would run on the demo key
        raise APIError(401, "missing_api_key", "Provide your API key in the X-API-Key header.")
    request.state.mcp_principal = principal
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BODY:
        return JSONResponse(_rpc_error(None, -32600, "Request too large"), status_code=413)
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            return JSONResponse(_rpc_error(None, -32600, "Request too large"), status_code=413)
    try:
        payload = json.loads(body or b"null")
    except ValueError:
        return JSONResponse(_rpc_error(None, -32700, "Parse error"), status_code=400)
    # an OAuth call's replayed requests act as the grant's key (never a key the agent holds)
    bound = oauth_key_id.set(principal.api_key_id) if principal is not None else None
    try:
        if isinstance(payload, list):
            if not payload or len(payload) > MAX_BATCH:
                message = (
                    f"A batch holds 1 to {MAX_BATCH} messages; send more in separate requests."
                )
                return JSONResponse(_rpc_error(None, -32600, message), status_code=400)
            answers = [a for a in [await handle(request, m) for m in payload] if a is not None]
            return JSONResponse(answers) if answers else Response(status_code=202)
        answer = await handle(request, payload)
    except _NeedsPlan as need:
        raise _step_up(request, need.plan) from None
    finally:
        if bound is not None:
            oauth_key_id.reset(bound)
    return JSONResponse(answer) if answer is not None else Response(status_code=202)


@router.get("/mcp")
def mcp_stream():
    # No server-initiated messages: the transport allows answering GET with 405.
    return Response(status_code=405, headers={"Allow": "POST"})
