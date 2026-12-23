"""AV-14: an announcement's title is the exhibit's own one-line heading, in precision mode, and
its excerpt starts at the release's dateline (docs/contracts/announcements.md). Every case below
is from a real exhibit that a tuning round got wrong (provenance-review/2026-12-08/av14_*.txt).
In precision mode (PM, 8 Dec) a headline wrapped over lines, or any doubt, gives None: the
announcement then takes its 8-K item's label, never a wrong or half title."""

from __future__ import annotations

import pytest

from app.services import announcements as A

HEADINGS = [
    # a headline wrapped over several all-capitals lines, with the company's name above its verb
    ("Exhibit 99.1\nFOR IMMEDIATE RELEASE | Contact: Etienne Marcus\n(818) 871-3000\n"
     "investorrelations@thecheesecakefactory.com\nTHE CHEESECAKE\n"
     "FACTORY REPORTS RESULTS FOR\n"
     "FOURTH QUARTER\nOF FISCAL 2024\nCALABASAS HILLS, Calif. – February 19, 2025 –",
     None),
    ("Exhibit 99.1\nMATADOR RESOURCES COMPANY\nREPORTS FIRST QUARTER 2025 RESULTS AND\n"
     "ANNOUNCES $400 MILLION SHARE REPURCHASE PROGRAM\nAND ADJUSTMENT IN DRILLING ACTIVITY\n"
     "DALLAS, Texas, April 23, 2025 -- Matador",
     None),
    # an all-capitals subhead with its own verb is not part of the headline
    ("Exhibit 99.1\nCHIPOTLE ANNOUNCES FOURTH QUARTER\nAND FULL YEAR 2025 RESULTS\n"
     "LAUNCHES “RECIPE FOR GROWTH” STRATEGY TO GROW TRANSACTIONS\nFULL YEAR TOTAL REVENUE",
     None),
    ("Exhibit 99.1\nFOR IMMEDIATE RELEASE\n"
     "CBIZ REPORTS THIRD QUARTER AND NINE MONTH 2025 RESULTS\n"
     "THIRD QUARTER HIGHLIGHTS:\n• TOTAL REVENUE OF $693.8M",
     "CBIZ REPORTS THIRD QUARTER AND NINE MONTH 2025 RESULTS"),
    # EDGAR's own description is not the release's heading
    ("Exhibit 99.1 PRESS RELEASE, DATED AUGUST 6, 2025, OF ENERSYS REGARDING FINANCIAL\n"
     "RESULTS FOR THE FIRST QUARTER FISCAL 2026\n"
     "EnerSys Reports First Quarter Fiscal 2026 Results\n"
     "Delivers Net Sales of $893M", None),  # the next line is short: it could be a wrap
    ("EX-99.1\nsgireports1q2026results.htm\nSGI REPORTS FIRST QUARTER 2026 RESULTS\nDocument\n"
     "SOMNIGROUP INTERNATIONAL INC. REPORTS FIRST QUARTER 2026 RESULTS\n- First Quarter",
     "SOMNIGROUP INTERNATIONAL INC. REPORTS FIRST QUARTER 2026 RESULTS"),
    # boilerplate with a colon; a contact block; ".com" in a headline is not a contact
    ("Exhibit 99.1\nFOR IMMEDIATE RELEASE:\nDATE: August 5, 2026\nInvestor Relations | Media "
     "Relations\nCONTACT: Michael Pici | CONTACT: Lori Lecker\nKennametal Reports Fiscal 2026 and "
     "Fourth Quarter Results\n• Q4 sales of $737 million",
     "Kennametal Reports Fiscal 2026 and Fourth Quarter Results"),
    ("EX-99.1\nDocument\nNeighborhood Intelligence Reports Core E-Commerce Growth of 9%, Led by "
     "75% "
     "Growth at Overstock.com\nGross Margin Performance Positioned for Improvement\n"
     "NASHVILLE, Tennessee - November 5, 2026 - Neighborhood Intelligence",
     "Neighborhood Intelligence Reports Core E-Commerce Growth of 9%, Led by 75% Growth at "
     "Overstock.com"),
    # wraps: "AND ...", a year, a lower-case line, a cut ending, a semicolon
    ("Exhibit 99.1\nUPS RELEASES 4Q 2025 EARNINGS\nAND PROVIDES 2026 GUIDANCE\n• Consolidated",
     None),
    ("EXHIBIT 99.1\nAstrana Health, Inc. Reports Second Quarter\n2025 Results\nCompany to Host "
     "Conference Call on Thursday,", None),
    ("Exhibit 99.1\nMedtronic reports strong third quarter\nfiscal 2026 results with highest "
     "enterprise revenue growth\nGALWAY, Ireland – February 17, 2026 –",
     None),
    ("Exhibit 99.1\nE V E R C O R E\nEVERCORE REPORTS SECOND QUARTER 2026 RESULTS;\nQUARTERLY "
     "DIVIDEND OF $0.89 PER SHARE\nSecond Quarter Results | Year to Date Results",
     None),
    ("Exhibit 99.1\nNEWS RELEASE\nOncor Communications: 877.426.1616\nONCOR\nREPORTS THIRD QUARTER "
     "2025 RESULTS\nDALLAS (November 5, 2025) — Oncor", None),
    # a date in the headline that is not a dateline; a dateline on the headline's line
    ("EX-99.1\nDocument\nWARNER MUSIC GROUP CORP. REPORTS RESULTS FOR FISCAL FOURTH QUARTER AND "
     "FULL YEAR ENDED SEPTEMBER 30, 2025\nFinancial Highlights",
     "WARNER MUSIC GROUP CORP. REPORTS RESULTS FOR FISCAL FOURTH QUARTER AND FULL YEAR ENDED "
     "SEPTEMBER 30, 2025"),
    ("EX-99.1\na3q25fgearningsrelease_f\nF&G Annuities & Life Reports Third Quarter 2025 Results "
     "Des Moines, Iowa – (November 6, 2025) – F&G Annuities",
     None),
    ("EX-99.1\nearningsrelease3q26unh\n1 UnitedHealth Group Reports Third Quarter 2026 Results • "
     "Third Quarter 2026 Revenues of $112.7 Billion\n2 Continuing",
     None),
    # a letter to shareholders has no headline: the item label is used instead
    ("Exhibit 99.1\nApril 17, 2025\nFellow shareholders,\n• We are off\nOur summary results, and "
     "forecast for Q2, are below.", None),
    ("EX-99.1\nMarch 18, 2024\nDear Shareholders\nThis is my first note\nIn layman’s terms, the "
     "process is that the committee reports.", None),
]  # fmt: skip


@pytest.mark.parametrize(("text", "title"), HEADINGS)
def test_headings_found_wrong_in_the_tuning_rounds_stay_fixed(text, title):
    assert A.heading(text) == title


EXCERPTS = [
    # the dateline with ")" or ":" after its date; a page header and a call notice are not one
    ("Exhibit 99.1\nAtmos Energy Corporation Reports Earnings for Fiscal 2026 Third Quarter;\n"
     "Reaffirms Fiscal 2026 Guidance\nDALLAS (August 5, 2026) - Atmos Energy Corporation "
     "(NYSE: ATO) "
     "today reported consolidated results", "DALLAS (August 5, 2026) - Atmos Energy"),
    ("Exhibit 99.1\nROLLINS, INC. REPORTS SECOND QUARTER 2026 FINANCIAL RESULTS\n"
     "99th Consecutive "
     "Quarter of Revenue Growth\nATLANTA, GEORGIA, July 22, 2026: Rollins, Inc. (NYSE:ROL) "
     "reported",
     "ATLANTA, GEORGIA, July 22, 2026: Rollins"),
    ("Exhibit 99.1\nSIX FLAGS ENTERTAINMENT CORPORATION REPORTS 2024 FOURTH QUARTER RESULTS\n"
     "Feb. 27, 2025 Page 2\nCHARLOTTE, N.C. (Feb. 27, 2025 ) -- Six Flags Entertainment "
     "Corporation "
     "today reported", "CHARLOTTE, N.C. (Feb. 27, 2025 ) -- Six Flags"),
    # a date line above the headline is not where the excerpt starts
    ("Exhibit 99.1\nFOR IMMEDIATE RELEASE\nThursday, July 31, 2025\nTitan International, Inc. "
     "Reports Second Quarter Financial Results\nWEST CHICAGO, ILLINOIS, July 31, 2025 - Titan "
     "International, Inc. today reported", "WEST CHICAGO, ILLINOIS, July 31, 2025 - Titan"),
]  # fmt: skip


@pytest.mark.parametrize(("text", "start"), EXCERPTS)
def test_excerpts_found_wrong_in_the_tuning_rounds_stay_fixed(text, start):
    excerpt = A.excerpt(text, A.heading(text))
    assert excerpt.startswith(start), excerpt
    assert len(excerpt) <= A.MAX_EXCERPT


def test_a_long_excerpt_is_cut_at_a_word_and_marked():
    text = "Exhibit 99.1\nAcme Reports Results\nTOWN, Ohio, May 1, 2026 – " + "word " * 100
    excerpt = A.excerpt(text, A.heading(text))
    assert len(excerpt) <= 300 and excerpt.endswith("word…")


# AV-14 post-write gate, seed 20261208 (provenance-review/2026-12-08/av14/post_gate_20261208.txt)
@pytest.mark.parametrize("candidate", [
    "N ews Release",  # H20: a letter-spaced masthead
    "​ PRESS RELEASE ​",  # H29: a masthead in zero-width spaces
    "8K Press release Q3 2026 1",  # H17: the document's own title line
    "EX 99.1 Press Release Q3",
    "GAAP FINANCIAL RESULTS",  # a section header, not the release's headline
    "W&T Offshore Announces Third Quarter 2026 Results and",  # cut at a wrap
])  # fmt: skip
def test_mastheads_doc_titles_sections_and_cut_lines_are_never_titles(candidate):
    assert A.clean_title(candidate) is None


@pytest.mark.parametrize("candidate", [
    "UPS RELEASES 3Q 2026 EARNINGS",
    "Sirius XM Holdings Reports Third Quarter 2026 Results and Raises Full-Year Financial Guidance",
    "STANDEX ANNOUNCES APPOINTMENT OF BRENNA PREISSER TO BOARD OF DIRECTORS",
])  # fmt: skip
def test_real_headlines_pass_the_cleaner_unchanged(candidate):
    assert A.clean_title(candidate) == candidate
    assert A.clean_title("​" + candidate + "\xa0") == candidate


def test_a_heading_whose_next_line_may_finish_it_is_not_read():
    text = ("EX-99.1\nx.htm\nEX-99.1\nDocument\nExhibit 99.1\n"
            "First Financial Bancorp Announces Record Third Quarter\n"
            "Financial Results and Quarterly Dividend\n"
            "• Earnings per diluted share of $0.77\n")  # fmt: skip
    assert A.heading(text) is None


def test_masthead_and_doc_title_lines_are_skipped_before_the_headline():
    text = (
        "EX-99.1\nx.htm\nEX-99.1\nEX 99.1 8K Press release Q3 2026 1\nExhibit 99.1\n"
        "N ews Release\n"
        "Example Corp. Reports Third Quarter 2026 Results\n"
        "• Revenue of $10 million, up 5% year over year, the fastest pace in six quarters\n"
    )
    assert A.heading(text) == "Example Corp. Reports Third Quarter 2026 Results"


L502 = "Departure or Appointment of Directors or Certain Officers; Compensatory Arrangements"
L101 = "Entry into a Material Definitive Agreement"
CAP502 = (
    "Departure of Directors or Certain Officers; Election of Directors; Appointment of "
    "Certain Officers; Compensatory Arrangements of Certain Officers."
)


@pytest.mark.parametrize("body,label,want", [
    ("The disclosure in", L502, None),  # B2: a cut cross-reference
    ("of this Current Report on Form 8-K (this “Report”) regarding the resignation of Kirsten "
     "Bartok Touw from the board is incorporated by reference into this", L502, None),  # B7
    ("– " + CAP502 + " On July 15, 2026, the Board of Directors of NIKE, Inc. adopted an "
     "amendment.", L502, "On July 15, 2026, the Board of Directors of NIKE, Inc. adopted an "
     "amendment."),  # B3: a caption after a dash
    ("| Entry into a Material Definitive Agreement . Pursuant to the previously announced "
     "offering of notes, the Corporation entered into an Indenture.", L101,
     "Pursuant to the previously announced offering of notes, the Corporation entered into an "
     "Indenture."),  # B10: a caption after a bar, with " ."
    (CAP502 + " 2026 Omnibus Incentive Plan The annual meeting of the stockholders was held.",
     L502, "2026 Omnibus Incentive Plan The annual meeting of the stockholders was held."),  # B12
    ("The information set forth in Item 1.01 above is incorporated herein by reference.", L101,
     None),
    ("On October 5, 2026, Jill A. Crager notified the Company of her intent to retire.", L502,
     "On October 5, 2026, Jill A. Crager notified the Company of her intent to retire."),
])  # fmt: skip
def test_body_excerpts_found_wrong_in_the_post_write_gate(body, label, want):
    assert A.body_excerpt(body, label) == want


def test_item_text_skips_mentions_of_an_item():
    body = ("Item 3.01 Notice of Delisting. The Company received a notice; the resignation in "
            "Item 5.02 of this Current Report is incorporated here. Item 5.02 Departure of "
            "Directors or Certain Officers. On May 1, 2026, Jane Example resigned. The disclosure "
            "in Item 3.01 above is incorporated here. Item 9.01 Exhibits.")  # fmt: skip
    got = A.item_text(body, "5.02")
    assert got.startswith(" Departure of Directors") and "Jane Example resigned" in got
    assert got.rstrip().endswith("incorporated here.")


@pytest.mark.parametrize("candidate", [
    "• All six Cohort 1 (low dose BB-301) patients have completed the follow-up period",  # G15
    "Reports 3 rd Quarter 2026 Results and Declares $0.25 Per Share Quarterly Cash Dividend",  # G21
])  # fmt: skip
def test_html_gate_bullets_and_subjectless_lines_are_not_titles(candidate):
    assert A.clean_title(candidate) is None


# AV-14 post-write gate, seed 20261210 (provenance-review/2026-12-08/av14/post_gate_20261210.txt)
@pytest.mark.parametrize("candidate", [
    "GEV Press Release 3Q'26",  # H24: the document's title, not its headline
    "Koss Corporation Re port s First Quarter Results",  # H3: words broken by the markup
    "GE Vernova reports strong third quarter 2026 financial performance, an d increases buybacks",
])  # fmt: skip
def test_document_titles_and_broken_words_are_not_titles(candidate):
    assert A.clean_title(candidate) is None


def test_a_split_ordinal_is_joined_and_e_words_stay():
    assert A.clean_title("WesBanco, Inc. to Host Earnings Call on Thursday, October 22 nd") == (
        "WesBanco, Inc. to Host Earnings Call on Thursday, October 22nd"
    )
    assert A.clean_title("Example Corp. Reports Record e-Commerce Sales") == (
        "Example Corp. Reports Record e-Commerce Sales"
    )


# AV-14 heading gate, seed 20261211 (provenance-review/2026-12-08/av14/post_gate_20261211.txt)
@pytest.mark.parametrize("candidate", [
    "T alos Energy Announces Third Quarter 2026 Operational and Financial Results",  # H30
    "THIRD QUARTER 2026 FINANCIAL RESULTS*",  # H13: the company's name is the line above
    "Third Quarter 2026 Results and Business Update",
])  # fmt: skip
def test_heading_gate_20261211_cases_are_not_titles(candidate):
    assert A.clean_title(candidate) is None


@pytest.mark.parametrize("candidate", [
    "3rd Quarter Net Income Increases 39.5% Versus Year Ago Quarter",
    "Series A Financing Closes as Example Corp. Announces Expansion",
    "S&P Global Reports Third Quarter 2026 Results",
])  # fmt: skip
def test_period_led_and_lettered_headlines_that_say_something_stay(candidate):
    assert A.clean_title(candidate) == candidate


@pytest.mark.parametrize("candidate", [
    "Columbus McKinnon Announces Repricing of $1,453 million Term Loan B and $500 million Loan",
    "Q2 Holdings Appoints Jonathan Price as Co-Chief Executive Officer",
    "HASI Announces Third Quarter 2026 Results with EPS Growth of 15% Y/Y and ROE of 15.6%",
    "Zymeworks Enters into a License Agreement with Roche for ZW209, a Trispecific T cell Engager",
])  # fmt: skip
def test_real_letters_and_companies_named_for_quarters_stay(candidate):
    assert A.clean_title(candidate) == candidate


@pytest.mark.parametrize("candidate", [
    "CACI Reports R esults for Its Fiscal 2027 First Quarter",
    "R oyalty Pharma reports third quarter 2026 results",
    "Q3'26 Earnings Commentary",
])  # fmt: skip
def test_more_broken_words_and_period_lines_are_not_titles(candidate):
    assert A.clean_title(candidate) is None


def test_item_text_takes_the_heading_not_a_mention_of_form_8k():
    # F-077 (QA, 23 Dec): Apple Hospitality's 8-K stored only " of Form 8-K. " (a mention in the
    # cover's checkbox text); its real item 5.02 names a new principal accounting officer
    from app.services.announcements import item_text

    body = ("Check the appropriate box below if the Form 8-K filing is intended to satisfy the "
            "filing obligation under Item 5.02 of Form 8-K. Item 5.02 Departure of Directors or "
            "Certain Officers; Election of Directors; Appointment of Certain Officers. On December "
            "1, 2026, the Board appointed Jane Roe as principal accounting officer. Item 9.01 "
            "Financial Statements and Exhibits.")  # fmt: skip
    got = item_text(body, "5.02")
    assert got.startswith(" Departure of Directors") and "Jane Roe" in got
    assert "Item 9.01" not in got


def test_item_text_skips_a_cross_reference_that_would_start_mid_sentence():
    # the first "Item 5.02" is inside a sentence ("pursuant to Item 5.02 the Company ..."); the
    # stored text then began mid-sentence ("the Company entered into ...")
    from app.services.announcements import item_text

    body = ("Item 1.01 Entry into a Material Definitive Agreement. As reported pursuant to "
            "Item 5.02 the Company entered into a separation agreement. Item 5.02 Departure of "
            "Directors or Certain Officers. John Doe resigned as Chief Financial Officer effective "
            "at once. SIGNATURES")  # fmt: skip
    got = item_text(body, "5.02")
    assert got.startswith(" Departure of Directors") and "John Doe resigned" in got
