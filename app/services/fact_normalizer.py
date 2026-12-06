"""Normalize SEC company-facts XBRL JSON into canonical metrics.

Mapping is versioned (MAPPING_VERSION). Rules (see AGENTS.md §6):
- Absent facts stay absent; values are never defaulted to 0; sign is preserved.
- Every candidate tag's observations are kept. The highest-precedence tag with data for a
  given (unit, period) is "preferred" and gets `ok`; alternates get `ambiguous_mapping`.
  If candidate tags disagree on value for the same period within the same filing, the
  preferred one is also `ambiguous_mapping`. Conflicts are judged per filing (1.1.0), so a
  later restatement never changes the quality of an earlier filing's observation and
  point-in-time (`as_of`) answers carry the status that was true on that date.
- Period class is derived from the actual duration, not from the SEC `fp` label, so a
  year-to-date 6/9-month fact is never presented as a quarter.
- Quarter derivation by subtraction is explicit, opt-in at query time, and marked
  derived=true with the source observations recorded.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

MAPPING_VERSION = "1.6.1"
# 1.2.0: twelve months in a quarterly report is "ttm", not annual.
# 1.3.0: thirty metrics across the income statement, balance sheet and cash flow; industry
#        fallback tags (banks, utilities, REITs); each metric's unit kind is checked; cover-page
#        facts (dei); IFRS (ifrs-full).
# 1.4.0: total-first revenue; precedence judged within each filing; contract revenue below the
#        total is a component, not a conflict.
# 1.4.1: periods that cannot be right (before EDGAR, 1993, or more than two years after their
#        filing) are stored as suspicious_period; in a total-first metric a zero candidate beside
#        a nonzero one in the same filing is set aside, not a conflict (Flowserve tags Revenues 0
#        beside its contract revenue); utilities' RegulatedOperatingRevenue is a revenue fallback
#        (ONE Gas tags nothing else since 2023).
# 1.5.0: revenue tags that disagree in one filing are settled by the filing's income statement
#        when it shows exactly one revenue line labelled as a total (rules_1_5_0); banks (SIC
#        6000-6199) reporting in IFRS take the income statement's total income line as revenue,
#        under a total-income label guard. Filings before 2021 are unchanged.
# 1.6.0: profit_loss (S-08), net income including noncontrolling interests (ProfitLoss), its own
#        metric and statement row as filed, never a candidate for net_income (which stays the
#        parent's share: ProfitLoss includes noncontrolling interests, and their absence cannot be
#        proven from tags); dividends per share (DIVIDEND_CONCEPTS, stored in dividend_facts) are
#        part of the versioned mapping from this version.

EDGAR_START = date(1993, 1, 1)


def is_suspicious_period(period_end: date, filed_date: date | None) -> bool:
    """A period that cannot be right: ending before EDGAR began (1993), or more than two years
    after the filing that reported it (a typo in a date context, a founding year)."""
    return period_end < EDGAR_START or (
        filed_date is not None and period_end > filed_date + timedelta(days=730)
    )


def _m(
    label,
    statement,
    period_type,
    unit,
    candidates,
    fallbacks=(),
    taxonomy="us-gaap",
    components=None,
):
    return {
        # Total-first metrics: candidates after the first may be components of it (contract
        # revenue within total revenues), so a smaller value is not a conflict; a larger one
        # is, except from the tags listed (revenue including assessed taxes may exceed it).
        "components": components,
        "label": label,
        "statement": statement,  # income | balance | cash_flow | cover
        "period_type": period_type,
        "unit": unit,  # currency | per_share | shares
        "candidates": list(candidates),
        "fallbacks": list(fallbacks),
        "taxonomy": taxonomy,
    }


# For each metric, `candidates` are ordered by precedence (first wins when several cover the
# same period, and disagreement between them inside one filing is flagged). `fallbacks` are
# industry formats used only for a period no candidate covers; they never mark a candidate as
# conflicting. Different concepts are not substituted: attributable-to-parent net income,
# cash including restricted cash, or general-and-administrative alone for SG&A stay out.
CONCEPT_MAP: dict[str, dict[str, Any]] = {
    # Income statement
    "revenue": _m(
        "Revenue",
        "income",
        "duration",
        "currency",
        [
            "Revenues",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
        ],
        # banks report total net revenue; utilities report regulated plus unregulated revenue,
        # or regulated revenue alone (ONE Gas)
        [
            "RevenuesNetOfInterestExpense",
            "RegulatedAndUnregulatedOperatingRevenue",
            "RegulatedOperatingRevenue",
        ],
        components={"may_exceed": ["RevenueFromContractWithCustomerIncludingAssessedTax"]},
    ),
    "cost_of_revenue": _m(
        "Cost of revenue",
        "income",
        "duration",
        "currency",
        ["CostOfRevenue", "CostOfGoodsAndServicesSold"],
        ["CostOfGoodsSold"],
    ),
    "gross_profit": _m("Gross profit", "income", "duration", "currency", ["GrossProfit"]),
    "r_and_d": _m(
        "Research and development",
        "income",
        "duration",
        "currency",
        ["ResearchAndDevelopmentExpense"],
        ["ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"],
    ),
    "sga": _m(
        "Selling, general and administrative",
        "income",
        "duration",
        "currency",
        ["SellingGeneralAndAdministrativeExpense"],
    ),
    "operating_income": _m(
        "Operating income", "income", "duration", "currency", ["OperatingIncomeLoss"]
    ),
    "interest_expense": _m(
        "Interest expense",
        "income",
        "duration",
        "currency",
        ["InterestExpense", "InterestExpenseNonoperating"],
        # the 2024 taxonomy's tag for banks and REITs, whose interest is an operating cost
        ["InterestExpenseOperating", "InterestExpenseDebt"],
    ),
    "net_interest_income": _m(
        "Net interest income", "income", "duration", "currency", ["InterestIncomeExpenseNet"]
    ),
    "pretax_income": _m(
        "Income before taxes",
        "income",
        "duration",
        "currency",
        [
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"
        ],
        [
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"
        ],
    ),
    "income_tax": _m("Income tax", "income", "duration", "currency", ["IncomeTaxExpenseBenefit"]),
    # NetIncomeLoss is the only candidate on purpose: attributable-to-parent and
    # available-to-common variants are different concepts and are not substituted.
    "net_income": _m("Net income", "income", "duration", "currency", ["NetIncomeLoss"]),
    # 1.6.0 (S-08): as filed, never a substitute for net_income
    "profit_loss": _m(
        "Net income including noncontrolling interests",
        "income",
        "duration",
        "currency",
        ["ProfitLoss"],
    ),  # fmt: skip
    "eps_basic": _m(
        "EPS, basic",
        "income",
        "duration",
        "per_share",
        ["EarningsPerShareBasic"],
        ["EarningsPerShareBasicAndDiluted"],
    ),
    "eps_diluted": _m(
        "EPS, diluted",
        "income",
        "duration",
        "per_share",
        ["EarningsPerShareDiluted"],
        ["EarningsPerShareBasicAndDiluted"],
    ),
    "shares_basic_weighted": _m(
        "Weighted average shares, basic",
        "income",
        "duration",
        "shares",
        ["WeightedAverageNumberOfSharesOutstandingBasic"],
        ["WeightedAverageNumberOfShareOutstandingBasicAndDiluted"],
    ),
    "shares_diluted_weighted": _m(
        "Weighted average shares, diluted",
        "income",
        "duration",
        "shares",
        ["WeightedAverageNumberOfDilutedSharesOutstanding"],
        ["WeightedAverageNumberOfShareOutstandingBasicAndDiluted"],
    ),
    "d_and_a": _m(
        "Depreciation and amortization",
        "income",
        "duration",
        "currency",
        ["DepreciationDepletionAndAmortization"],
        ["DepreciationAndAmortization"],
    ),
    # Balance sheet
    "cash_and_equivalents": _m(
        "Cash and equivalents",
        "balance",
        "instant",
        "currency",
        ["CashAndCashEquivalentsAtCarryingValue"],
    ),
    "current_assets": _m("Current assets", "balance", "instant", "currency", ["AssetsCurrent"]),
    "total_assets": _m("Total assets", "balance", "instant", "currency", ["Assets"]),
    "current_liabilities": _m(
        "Current liabilities", "balance", "instant", "currency", ["LiabilitiesCurrent"]
    ),
    "total_liabilities": _m("Total liabilities", "balance", "instant", "currency", ["Liabilities"]),
    "long_term_debt": _m(
        "Long-term debt",
        "balance",
        "instant",
        "currency",
        ["LongTermDebtNoncurrent"],
        # noncurrent debt reported together with finance leases (Exxon and others)
        ["LongTermDebtAndCapitalLeaseObligations"],
    ),
    "long_term_debt_current": _m(
        "Long-term debt due within a year",
        "balance",
        "instant",
        "currency",
        ["LongTermDebtCurrent"],
    ),
    "stockholders_equity": _m(
        "Stockholders' equity", "balance", "instant", "currency", ["StockholdersEquity"]
    ),
    "retained_earnings": _m(
        "Retained earnings",
        "balance",
        "instant",
        "currency",
        ["RetainedEarningsAccumulatedDeficit"],
    ),
    # Cash flow statement (payments are positive as reported)
    "operating_cash_flow": _m(
        "Operating cash flow",
        "cash_flow",
        "duration",
        "currency",
        ["NetCashProvidedByUsedInOperatingActivities"],
    ),
    "capex": _m(
        "Capital expenditure",
        "cash_flow",
        "duration",
        "currency",
        ["PaymentsToAcquirePropertyPlantAndEquipment"],
        ["PaymentsToAcquireProductiveAssets"],
    ),
    "dividends_paid": _m(
        "Dividends paid",
        "cash_flow",
        "duration",
        "currency",
        ["PaymentsOfDividends"],
        ["PaymentsOfDividendsCommonStock"],
    ),
    "share_repurchases": _m(
        "Share repurchases",
        "cash_flow",
        "duration",
        "currency",
        ["PaymentsForRepurchaseOfCommonStock"],
    ),
    "sbc": _m(
        "Stock-based compensation",
        "cash_flow",
        "duration",
        "currency",
        ["ShareBasedCompensation"],
        ["AllocatedShareBasedCompensationExpense"],
    ),
    # Cover page of the 10-K/10-Q (dei taxonomy, launch plan D-02). Shares outstanding are dated
    # at the cover date, after the period end; multi-class companies report them per class with
    # dimensions, which the SEC's company facts leave out, so those companies have none.
    "shares_outstanding": _m(
        "Shares outstanding (cover page)",
        "cover",
        "instant",
        "shares",
        ["EntityCommonStockSharesOutstanding"],
        taxonomy="dei",
    ),
    "public_float": _m(
        "Public float (cover page)",
        "cover",
        "instant",
        "currency",
        ["EntityPublicFloat"],
        taxonomy="dei",
    ),
}

# IFRS (ifrs-full) tags for the same metrics (launch plan D-04): (candidates, fallbacks). Foreign
# private issuers file 20-F in IFRS; currency is kept as reported, never converted. Net income is
# profit attributable to owners of the parent, the meaning of us-gaap NetIncomeLoss. A filing uses
# one taxonomy, so IFRS tags never conflict with US GAAP tags of the same filing.
IFRS_MAP: dict[str, tuple[list[str], list[str]]] = {
    "revenue": (["Revenue", "RevenueFromContractsWithCustomers"], ["RevenueFromSaleOfGoods"]),
    "cost_of_revenue": (["CostOfSales"], []),
    "gross_profit": (["GrossProfit"], []),
    "r_and_d": (["ResearchAndDevelopmentExpense"], []),
    "sga": (["SellingGeneralAndAdministrativeExpense"], []),
    "operating_income": (["ProfitLossFromOperatingActivities"], []),
    "interest_expense": (["InterestExpense"], ["FinanceCosts"]),
    "pretax_income": (["ProfitLossBeforeTax"], []),
    "income_tax": (["IncomeTaxExpenseContinuingOperations"], []),
    "net_income": (["ProfitLossAttributableToOwnersOfParent"], []),
    "profit_loss": (["ProfitLoss"], []),  # 1.6.0
    "eps_basic": (["BasicEarningsLossPerShare"], []),
    "eps_diluted": (["DilutedEarningsLossPerShare"], []),
    "shares_basic_weighted": (["WeightedAverageShares"], []),
    "shares_diluted_weighted": (["AdjustedWeightedAverageShares"], []),
    "d_and_a": (["DepreciationAndAmortisationExpense"], []),
    "cash_and_equivalents": (["CashAndCashEquivalents"], []),
    "current_assets": (["CurrentAssets"], []),
    "total_assets": (["Assets"], []),
    "current_liabilities": (["CurrentLiabilities"], []),
    "total_liabilities": (["Liabilities"], []),
    "long_term_debt": (["NoncurrentPortionOfNoncurrentBorrowings"], ["LongtermBorrowings"]),
    "long_term_debt_current": (["CurrentPortionOfLongtermBorrowings"], []),
    "stockholders_equity": (["EquityAttributableToOwnersOfParent"], []),
    "retained_earnings": (["RetainedEarnings"], []),
    "operating_cash_flow": (["CashFlowsFromUsedInOperatingActivities"], []),
    "capex": (["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"], []),
    "dividends_paid": (
        ["DividendsPaidClassifiedAsFinancingActivities"],
        ["DividendsPaidToEquityHoldersOfParentClassifiedAsFinancingActivities"],
    ),
    "share_repurchases": (["PaymentsToAcquireOrRedeemEntitysShares"], []),
    "sbc": (["AdjustmentsForSharebasedPayments"], []),
}

# Q-04: dividends declared per share, normalized by this same code into dividend_facts (kept out of
# CONCEPT_MAP: its own table); part of the versioned mapping from 1.6.0.
DIVIDEND_CONCEPTS = {
    "dividends_per_share": _m(
        "Dividends declared per share", "dividends", "duration", "per_share",
        ["CommonStockDividendsPerShareDeclared"],
        # Q-04c (PM): cash paid, then partnerships' distributions per unit (declared, paid)
        ["CommonStockDividendsPerShareCashPaid",
         "DistributionMadeToLimitedPartnerDistributionsDeclaredPerUnit",
         "DistributionMadeToLimitedPartnerDistributionsPaidPerUnit"],
    ),
}  # fmt: skip
# Q-04c: IFRS filers' dividends recognised as distributions per share (the "paid" tag is held: in
# a check it carried filers' scale slips and other figures)
IFRS_MAP["dividends_per_share"] = (["DividendsRecognisedAsDistributionsToOwnersPerShare"], [])
# Q-04c: what each tag measures, shown per row; payout only on the first two
DIVIDEND_BASIS = {
    "CommonStockDividendsPerShareDeclared": "declared",
    "DividendsRecognisedAsDistributionsToOwnersPerShare": "recognised in the period (IFRS)",
    "CommonStockDividendsPerShareCashPaid": "cash paid",
    "DistributionMadeToLimitedPartnerDistributionsDeclaredPerUnit": "distributions per unit",
    "DistributionMadeToLimitedPartnerDistributionsPaidPerUnit": "distributions per unit",
}
PAYOUT_BASES = ("declared", "recognised in the period (IFRS)")

# Q-04 (PM, 2026-11-25): per-share values that add up within a fiscal year on one share basis,
# so a quarter may be derived from them; EPS and weighted shares never are
ADDITIVE_PER_SHARE = frozenset({"dividends_per_share"})

SUPPORTED_METRICS = tuple(CONCEPT_MAP.keys())
METRIC_LABELS = {m: spec["label"] for m, spec in CONCEPT_MAP.items()}
METRIC_UNIT_KIND = {m: spec["unit"] for m, spec in CONCEPT_MAP.items()}
DEFAULT_UNIT = {"currency": "USD", "per_share": "USD/shares", "shares": "shares"}
TAXONOMIES = ("us-gaap", "ifrs-full")

ANNUAL_FORMS = {"10-K", "10-K/A", "10-KT", "10-KT/A", "20-F", "20-F/A", "40-F", "40-F/A"}
QUARTERLY_FORMS = {"10-Q", "10-Q/A", "10-QT", "10-QT/A"}

ANNUAL_DAYS = (350, 380)
QUARTER_DAYS = (80, 100)


@dataclass
class NormalizedFact:
    metric: str
    value: Decimal | None
    unit: str
    currency: str | None
    period_start: date | None
    period_end: date
    period_type: str
    period_class: str
    fiscal_year: int | None
    fiscal_period: str | None
    form_type: str | None
    filed_date: date | None
    accession_number: str | None
    source_tag: str
    source_taxonomy: str
    source_url: str
    mapping_version: str
    quality_status: str
    derived: bool = False
    derivation: dict | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def observation_key(self) -> str:
        parts = [
            self.metric,
            self.source_taxonomy,
            self.source_tag,
            self.unit,
            self.period_start.isoformat() if self.period_start else "",
            self.period_end.isoformat(),
            self.accession_number or "",
            "derived" if self.derived else "reported",
        ]
        return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()

    def source_payload_hash(self) -> str:
        return hashlib.sha256(
            json.dumps(
                {
                    "tag": self.source_tag,
                    "unit": self.unit,
                    "start": self.period_start.isoformat() if self.period_start else None,
                    "end": self.period_end.isoformat(),
                    "val": str(self.value) if self.value is not None else None,
                    "accn": self.accession_number,
                    "fy": self.fiscal_year,
                    "fp": self.fiscal_period,
                    "form": self.form_type,
                    "filed": self.filed_date.isoformat() if self.filed_date else None,
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()


def parse_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def parse_value(value: Any) -> tuple[Decimal | None, bool]:
    """Return (decimal_or_none, ok). ok=False means the source value was unparseable."""
    if value is None:
        return None, False
    if isinstance(value, bool):
        return None, False
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None, False
    if not d.is_finite():
        return None, False
    return d, True


def _is_currency(code: str) -> bool:
    return len(code) == 3 and code.isalpha() and code.isupper()


def additive_unit(unit: str | None) -> bool:
    """A duration value in this unit adds up over periods: a plain currency, not shares, a
    per-share value or a ratio."""
    return bool(unit) and _is_currency(unit)


def currency_from_unit(unit: str) -> str | None:
    """The ISO currency of a plain currency unit ("USD") or a per-share one ("USD/shares")."""
    if not unit:
        return None
    if _is_currency(unit):
        return unit
    head, sep, tail = unit.partition("/")
    if sep and tail == "shares" and _is_currency(head):
        return head
    return None


def unit_kind(unit: str) -> str | None:
    """currency, per_share or shares; None for anything else (pure numbers, other ratios)."""
    if not unit:
        return None
    if _is_currency(unit):
        return "currency"
    if unit == "shares":
        return "shares"
    head, sep, tail = unit.partition("/")
    if sep and tail == "shares" and _is_currency(head):
        return "per_share"
    return None


def default_unit(metric: str) -> str:
    return DEFAULT_UNIT[METRIC_UNIT_KIND.get(metric, "currency")]


def reporting_unit(rows, metric: str) -> str | None:
    """The unit a company reports a metric in (D-04): the unit of its latest period; where a
    convenience translation shares that period, the unit with more periods wins, then the
    metric's default (USD). `rows` are facts of one company and metric."""
    seen: dict[str, tuple] = {}
    for r in rows:
        last, ends = seen.get(r.unit, (date.min, set()))
        ends.add(r.period_end)
        seen[r.unit] = (max(last, r.period_end), ends)
    if not seen:
        return None
    default = default_unit(metric)
    return max(seen, key=lambda u: (seen[u][0], len(seen[u][1]), u == default))


def currency_symbol(unit: str | None) -> str:
    """'$' for USD (and no unit); 'EUR ' for a unit in another currency, per share included."""
    cur = (unit or "USD").split("/")[0]
    return "$" if cur in ("USD", "shares", "pure") else f"{cur} "


# A negative amount reads "−$1.0 million": the minus sign (U+2212) before the currency, never
# "$-1.0 million" (C-07). Every text rendering of money uses it.
MINUS = "\u2212"


def display_value(value: Decimal | float, metric: str, unit: str | None = None) -> str:
    """A figure as a reader says it: $391.0 billion, $6.08 per share, 15.4 billion shares;
    EUR 36.8 billion in a company's own currency (D-04); −$1.0 million when negative."""
    x = float(value)
    kind = METRIC_UNIT_KIND.get(metric, "currency")
    sym = currency_symbol(unit)
    if kind == "per_share":
        return f"{MINUS}{sym}{abs(x):,.2f} per share" if x < 0 else f"{sym}{x:,.2f} per share"
    sign, a = (MINUS if x < 0 else ""), abs(x)
    for div, word in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if a >= div:
            n = f"{a / div:,.1f} {word}"
            break
    else:
        n = f"{a:,.0f}"
    return f"{sign}{n} shares" if kind == "shares" else f"{sign}{sym}{n}"


def classify_duration(start: date, end: date) -> str:
    days = (end - start).days + 1
    if ANNUAL_DAYS[0] <= days <= ANNUAL_DAYS[1]:
        return "annual"
    if QUARTER_DAYS[0] <= days <= QUARTER_DAYS[1]:
        return "quarterly"
    if 160 <= days <= 290:
        return "ytd"
    return "other"


def classify_instant(form: str | None, fp: str | None) -> str:
    if form in ANNUAL_FORMS and (fp or "").upper() == "FY":
        return "annual"
    if form in QUARTERLY_FORMS:
        return "quarterly"
    if form in ANNUAL_FORMS:
        return "annual"
    return "other"


def _filing_url(cik: str, accession: str | None, base: str) -> str:
    from app.services.sec_client import company_facts_url, filing_index_url

    if accession:
        return filing_index_url(cik, accession, base)
    return company_facts_url(cik)


PART_TOLERANCE = Decimal("0.99")  # R-01: a total within 1% below another tag (rounding)


def rounded(v: Decimal) -> bool:
    """A figure given to three significant digits or fewer ("approximately $8.1 billion")."""
    digits = str(abs(int(v))).rstrip("0")
    return bool(v) and len(digits) <= 3


def not_above(total: Decimal, other: Decimal | None) -> bool:
    """R-01: whether another revenue tag's figure leaves `total` able to be the total: not above
    it, or above only as a rounded figure within 1% (NextEra's notes: "approximately $8.1
    billion" beside $8,090 million). Hallador's $203,829 thousand total beside its coal sales of
    $202,764 thousand is not rounded: coal sales are a part."""
    if other is None or total >= other:
        return True
    return rounded(other) and total >= other * PART_TOLERANCE


def rules_1_6_1() -> bool:
    """R-01: the company's revenue tag first."""
    return tuple(int(x) for x in MAPPING_VERSION.split(".")) >= (1, 6, 1)


def rules_1_5_0() -> bool:
    """Mapping 1.5.0's rules (the income-statement tie-breaker, IFRS bank total income) run only
    when the mapping version says so, so code on disk before the pass never writes them under an
    older version."""
    return tuple(int(x) for x in MAPPING_VERSION.split(".")) >= (1, 5, 0)


# 1.5.0: an IFRS bank's total income line, after interest expense, as the bank labels it; only
# where the filing's own income statement shows the tag under a total-income label
BANK_REVENUE_TAGS = ("RevenueAndOperatingIncome", "GrossProfit")


def normalize_company_facts(
    payload: dict,
    cik: str,
    www_base: str = "https://www.sec.gov",
    statement: dict | None = None,
    concepts: dict | None = None,
) -> list[NormalizedFact]:
    """Normalize the SEC companyfacts payload for one company into canonical facts.

    `statement` (mapping 1.5.0): {"tags": {accession: {tag: label}}, "bank": bool}, the revenue
    tags each filing shows on its income statement with its labels (app.services.statement_tags)
    and whether the company is a bank or financial holding company by SIC."""
    facts_root = payload.get("facts") if isinstance(payload, dict) else None
    if not isinstance(facts_root, dict):
        return []
    v150 = rules_1_5_0() and statement is not None
    shown = (statement or {}).get("tags") or {}

    results: list[NormalizedFact] = []
    for metric, spec in (CONCEPT_MAP if concepts is None else concepts).items():
        expected_ptype = spec["period_type"]
        tags = _ordered_tags(metric, spec)
        company_tag = (statement or {}).get("revenue_tag") if metric == "revenue" else None
        if v150 and company_tag and rules_1_6_1():
            # R-01: the company's revenue tag (its latest 10-K's income-statement total) and any
            # total line a filing shows on its income statement count as primaries even where
            # they are industry fallbacks (NextEra's operating revenues over the contract revenue
            # its notes give, rounded); _apply_precedence decides per filing
            from app.services.statement_tags import is_total

            lines = {company_tag} | {
                t
                for tags_shown in shown.values()
                for t, label in tags_shown.items()
                if is_total(label)
            }
            tags = [("us-gaap", company_tag, False)] + [
                (tx, t, fb and t not in lines) for tx, t, fb in tags if t != company_tag
            ]
        else:
            company_tag = None
        if v150 and metric == "revenue" and (statement or {}).get("bank"):
            # banks and credit institutions only (SIC 6000-6199): a biotech's "total operating
            # income" (argenx) or a bullion trust's "total income" (Sprott) is not revenue
            tags = tags + [("ifrs-full", t, True) for t in BANK_REVENUE_TAGS]
        primary = sum(1 for _, _, fallback in tags if not fallback)
        candidate_facts: list[tuple[int, NormalizedFact]] = []
        for precedence, (taxonomy, tag, _) in enumerate(tags):
            tax = facts_root.get(taxonomy)
            concept = tax.get(tag) if isinstance(tax, dict) else None
            if not isinstance(concept, dict):
                continue
            units = concept.get("units")
            if not isinstance(units, dict):
                continue
            for unit, observations in units.items():
                if not isinstance(observations, list):
                    continue
                for obs in observations:
                    nf = _normalize_observation(
                        metric,
                        expected_ptype,
                        taxonomy,
                        tag,
                        unit,
                        obs,
                        cik,
                        www_base,
                        spec.get("unit"),
                    )
                    if nf is None:
                        continue
                    if v150 and metric == "revenue" and tag in BANK_REVENUE_TAGS:
                        from app.services.statement_tags import is_total_income

                        if not is_total_income((shown.get(nf.accession_number) or {}).get(tag)):
                            continue  # not this filing's total income line
                        nf.notes.append("bank total income line, as labelled on the income "
                                        "statement")  # fmt: skip
                    candidate_facts.append((precedence, nf))
        _apply_precedence(candidate_facts, primary, spec.get("components"),
                          shown if v150 and metric == "revenue" else None,
                          company_tag=company_tag)  # fmt: skip
        results.extend(nf for _, nf in candidate_facts)
    for nf in results:
        if nf.quality_status != "invalid_source_value" and is_suspicious_period(
            nf.period_end, nf.filed_date
        ):
            nf.quality_status = "suspicious_period"
            nf.notes.append("period before 1993 or more than two years after its filing")
    return results


def _ordered_tags(metric: str, spec: dict) -> list[tuple[str, str, bool]]:
    """(taxonomy, tag, is_fallback) in precedence order: every primary tag (US GAAP, then IFRS)
    before every fallback."""
    if spec["taxonomy"] != "us-gaap":
        return [(spec["taxonomy"], t, False) for t in spec["candidates"]] + [
            (spec["taxonomy"], t, True) for t in spec["fallbacks"]
        ]
    ifrs_c, ifrs_f = IFRS_MAP.get(metric, ([], []))
    return (
        [("us-gaap", t, False) for t in spec["candidates"]]
        + [("ifrs-full", t, False) for t in ifrs_c]
        + [("us-gaap", t, True) for t in spec["fallbacks"]]
        + [("ifrs-full", t, True) for t in ifrs_f]
    )


def _normalize_observation(
    metric: str,
    expected_ptype: str,
    taxonomy: str,
    tag: str,
    unit: str,
    obs: Any,
    cik: str,
    www_base: str,
    expected_unit: str | None = None,
) -> NormalizedFact | None:
    if not isinstance(obs, dict):
        return None
    end = parse_date(obs.get("end"))
    if end is None:
        return None  # a fact without a period end cannot be placed in time; skipped
    start = parse_date(obs.get("start"))
    notes: list[str] = []
    value, ok = parse_value(obs.get("val"))
    accession = obs.get("accn") if isinstance(obs.get("accn"), str) else None
    form = obs.get("form") if isinstance(obs.get("form"), str) else None
    filed = parse_date(obs.get("filed"))
    fy = (
        obs.get("fy")
        if isinstance(obs.get("fy"), int) and not isinstance(obs.get("fy"), bool)
        else None
    )
    fp = obs.get("fp") if isinstance(obs.get("fp"), str) else None

    if start is not None:
        period_type = "duration"
        period_class = classify_duration(start, end)
        if period_class == "annual" and form in QUARTERLY_FORMS:
            # Trailing twelve months to a quarter end (Amazon reports them): not a fiscal year.
            period_class = "ttm"
    else:
        period_type = "instant"
        period_class = classify_instant(form, fp)

    if period_type != expected_ptype:
        notes.append(f"source period type {period_type} differs from expected {expected_ptype}")
    wrong_unit = expected_unit is not None and unit_kind(str(unit)) != expected_unit
    if wrong_unit:
        notes.append(f"unit {unit} is not the {expected_unit} unit this metric is reported in")

    if not ok:
        quality = "invalid_source_value"
    elif period_type != expected_ptype or wrong_unit:
        quality = "ambiguous_mapping"
    elif not (accession and form and filed and fy is not None and fp):
        quality = "partial"
        notes.append("one or more of accession, form, filed date, fiscal year/period missing")
    else:
        quality = "ok"

    return NormalizedFact(
        metric=metric,
        value=value,
        unit=str(unit),
        currency=currency_from_unit(str(unit)),
        period_start=start,
        period_end=end,
        period_type=period_type,
        period_class=period_class,
        fiscal_year=fy,
        fiscal_period=fp,
        form_type=form,
        filed_date=filed,
        accession_number=accession,
        source_tag=tag,
        source_taxonomy=taxonomy,
        source_url=_filing_url(cik, accession, www_base),
        mapping_version=MAPPING_VERSION,
        quality_status=quality,
        notes=notes,
    )


def _filing_key(nf: NormalizedFact) -> str:
    return nf.accession_number or f"filed:{nf.filed_date}"


def _apply_precedence(
    candidates: list[tuple[int, NormalizedFact]],
    primary_count: int | None = None,
    components: dict | None = None,
    shown: dict | None = None,
    company_tag: str | None = None,
) -> None:
    """Mark non-preferred and conflicting candidate tags as ambiguous_mapping (in place).

    Tags with precedence >= primary_count are fallbacks: used only for a period no primary tag
    covers, and never compared with the primary tags for conflicts."""
    by_period: dict[tuple, list[tuple[int, NormalizedFact]]] = {}
    for prec, nf in candidates:
        key = (nf.unit, nf.period_start, nf.period_end)
        by_period.setdefault(key, []).append((prec, nf))
    for group in by_period.values():
        if components is not None:
            # a zero beside a nonzero candidate in the same filing is not that filing's total
            # (Flowserve tags Revenues 0 beside its contract revenue); a filing whose only
            # figure is 0 (a company before revenue) keeps it as reported
            nonzero = {_filing_key(nf) for _, nf in group if nf.value}
            kept = []
            for prec, nf in group:
                if nf.value == 0 and _filing_key(nf) in nonzero:
                    if nf.quality_status != "invalid_source_value":
                        nf.quality_status = "ambiguous_mapping"
                        nf.notes.append("zero beside a nonzero candidate tag in the same filing")
                else:
                    kept.append((prec, nf))
            group = kept
        if primary_count is not None and any(prec < primary_count for prec, _ in group):
            for prec, nf in group:
                if prec >= primary_count and nf.quality_status != "invalid_source_value":
                    nf.quality_status = "ambiguous_mapping"
                    nf.notes.append("industry fallback tag; a primary tag covers this period")
            group = [(prec, nf) for prec, nf in group if prec < primary_count]
        tags_present = {nf.source_tag for _, nf in group}
        if len(tags_present) <= 1:
            continue
        # Precedence is judged within one filing too (1.3.0): a company that moved from one tag
        # to another keeps each filing's figure, rather than an older filing's tag winning.
        best_in_filing: dict[str, int] = {}
        for prec, nf in group:
            k = _filing_key(nf)
            best_in_filing[k] = min(prec, best_in_filing.get(k, prec))
        # Conflicts are judged within one filing: the tags one filing reports for the period.
        values_by_filing: dict[str, set] = {}
        for _, nf in group:
            if nf.value is not None:
                values_by_filing.setdefault(_filing_key(nf), set()).add(nf.value)
        if components is None:
            conflicting = {k for k, values in values_by_filing.items() if len(values) > 1}
        else:
            # total first: only an alternate larger than the preferred total disagrees with it
            may_exceed = set(components.get("may_exceed", []))
            conflicting = set()
            by_filing: dict[str, list[tuple[int, NormalizedFact]]] = {}
            for prec, nf in group:
                if nf.value is not None:
                    by_filing.setdefault(_filing_key(nf), []).append((prec, nf))
            for k, items in by_filing.items():
                top = min(prec for prec, _ in items)
                total = next(nf.value for prec, nf in items if prec == top)
                if any(nf.value > total for prec, nf in items
                       if prec != top and nf.source_tag not in may_exceed):  # fmt: skip
                    conflicting.add(k)
        if shown:
            # 1.5.0: the line the filing shows on its income statement settles its tags, when it
            # is the only revenue candidate there (under any label) and reads as a total
            from app.services.statement_tags import is_total

            by_tag: dict[str, dict[str, int]] = {}
            for prec, nf in group:
                by_tag.setdefault(_filing_key(nf), {})[nf.source_tag] = prec
            for k, tags in by_tag.items():
                on = [t for t in tags if t in (shown.get(k) or {})]
                if len(tags) > 1 and len(on) == 1 and is_total(shown[k][on[0]]):
                    best_in_filing[k] = tags[on[0]]
                    conflicting.discard(k)
                    for _p, nf in group:
                        if _filing_key(nf) == k and nf.source_tag == on[0]:
                            nf.notes.append("the line the filing shows on its income statement")
        if company_tag:
            # R-01, per filing: the income-statement total line the filing itself shows, when it
            # shows exactly one; a filing with no statement data (many 10-Qs) takes the company's
            # tag only where it is not smaller than another revenue tag of the same filing and
            # period: a total is never below its parts (IREN's AI cloud revenue, Alico's ASC 606
            # revenue are parts). One tag per company keeps quarters, years and the Q4 derived
            # from them on one line (JPMorgan's TTM).
            from app.services.statement_tags import is_total

            by_filing: dict[str, dict[str, tuple]] = {}
            for prec, nf in group:
                by_filing.setdefault(_filing_key(nf), {})[nf.source_tag] = (prec, nf.value)
            for k, tags in by_filing.items():
                own = shown.get(k) if shown else None
                pick = None
                if own:
                    on = [t for t in tags if t in own and is_total(own[t])]
                    pick = on[0] if len(on) == 1 else None
                elif company_tag in tags:
                    mine = tags[company_tag][1]
                    # rounding: NextEra's notes give "approximately $8.1 billion" beside its
                    # $8,090 million operating revenues; parts are well below (IREN's 12%)
                    # (a bank's total net revenue is below its gross revenues by design)
                    if mine is not None and (company_tag == "RevenuesNetOfInterestExpense" or all(
                            not_above(mine, v) for t, (_, v) in tags.items()
                            if t != company_tag)):  # fmt: skip
                        pick = company_tag
                    else:  # not the total here: the next tag by precedence, judged without it
                        rest = {t: pv for t, pv in tags.items() if t != company_tag}
                        top = min(rest, key=lambda t: rest[t][0])
                        best_in_filing[k] = rest[top][0]
                        total = rest[top][1]
                        may = set((components or {}).get("may_exceed", []))
                        if total is not None and any(
                            v is not None and v > total and t not in may
                            for t, (_, v) in rest.items()
                            if t != top
                        ):
                            conflicting.add(k)
                        else:
                            conflicting.discard(k)
                if pick:
                    best_in_filing[k] = tags[pick][0]
                    conflicting.discard(k)
        for prec, nf in group:
            if nf.quality_status == "invalid_source_value":
                continue
            if prec != best_in_filing[_filing_key(nf)]:
                nf.quality_status = "ambiguous_mapping"
                nf.notes.append(
                    "alternate candidate tag; a higher-precedence tag in the same filing covers "
                    "this period"
                )
            elif _filing_key(nf) in conflicting:
                nf.quality_status = "ambiguous_mapping"
                nf.notes.append("candidate tags disagree on value for this period")


def derive_quarters(facts: list[NormalizedFact]) -> list[NormalizedFact]:
    """Derive standalone quarter facts by subtraction: (YTD/FY to e2) - (YTD to e1).

    Only within the same metric, tag, unit and period_start, only when both inputs are
    reported (not derived), `ok`, and the difference spans 80-100 days. The result is
    marked derived=true, quality_status=derived, and carries both source observations.

    Only additive flows are derived: a plain currency unit ("USD"). Weighted average shares,
    per-share values (EPS) and ratios do not add up over quarters (FY weighted shares minus
    nine months' gave Monster Beverage -974.8M for Q4 2025), so their quarters are only ever
    as reported.
    """
    derived: list[NormalizedFact] = []
    groups: dict[tuple, list[NormalizedFact]] = {}
    for f in facts:
        if (
            f.period_type != "duration"
            or f.derived
            or f.period_start is None
            or f.quality_status != "ok"
            or f.value is None
            or not (additive_unit(f.unit) or f.metric in ADDITIVE_PER_SHARE)
        ):
            continue
        groups.setdefault((f.metric, f.source_tag, f.unit, f.period_start), []).append(f)

    for (metric, tag, unit, _start), items in groups.items():
        # latest filed observation per period_end
        latest: dict[date, NormalizedFact] = {}
        for f in items:
            cur = latest.get(f.period_end)
            if cur is None or (f.filed_date or date.min) > (cur.filed_date or date.min):
                latest[f.period_end] = f
        ends = sorted(latest)
        for i in range(1, len(ends)):
            longer = latest[ends[i]]
            shorter = latest[ends[i - 1]]
            q_start = shorter.period_end + timedelta(days=1)
            q_days = (longer.period_end - q_start).days + 1
            if not (QUARTER_DAYS[0] <= q_days <= QUARTER_DAYS[1]):
                continue
            if longer.period_class not in ("annual", "ytd") or shorter.period_class not in (
                "quarterly",
                "ytd",
            ):
                continue
            value = longer.value - shorter.value  # type: ignore[operator]
            derived.append(
                NormalizedFact(
                    metric=metric,
                    value=value,
                    unit=unit,
                    currency=longer.currency,
                    period_start=q_start,
                    period_end=longer.period_end,
                    period_type="duration",
                    period_class="quarterly",
                    fiscal_year=longer.fiscal_year,
                    fiscal_period=longer.fiscal_period,
                    form_type=longer.form_type,
                    filed_date=longer.filed_date,
                    accession_number=longer.accession_number,
                    source_tag=tag,
                    source_taxonomy=longer.source_taxonomy,
                    source_url=longer.source_url,
                    mapping_version=MAPPING_VERSION,
                    quality_status="derived",
                    derived=True,
                    derivation={
                        "method": "subtraction",
                        "formula": "value(longer_period) - value(shorter_period)",
                        "minuend": _obs_ref(longer),
                        "subtrahend": _obs_ref(shorter),
                    },
                    notes=["derived by subtraction of two reported year-to-date observations"],
                )
            )
    return derived


def _obs_ref(f: NormalizedFact) -> dict:
    return {
        "source_tag": f.source_tag,
        "unit": f.unit,
        "period_start": f.period_start.isoformat() if f.period_start else None,
        "period_end": f.period_end.isoformat(),
        "value": str(f.value) if f.value is not None else None,
        "accession_number": f.accession_number,
        "filed_date": f.filed_date.isoformat() if f.filed_date else None,
        "form_type": f.form_type,
    }
