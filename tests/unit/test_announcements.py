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


def test_f091_a_repeat_of_the_same_item_never_ends_it():
    # Londax (0001683168-26-005972, QA 23 Dec): "incorporated by reference into this Item 5.02(a)."
    # ended the item, and the appointment that follows was lost
    from app.services.announcements import item_text

    body = ("Item 5.01 Changes in Control of Registrant. Jane Roe acquired control. Item 5.02 "
            "Departure of Directors or Principal Officers. The disclosures set forth in Item 5.01 "
            "above are incorporated by reference into this Item 5.02(a). The business background "
            "of the newly appointed officer: John Doe was appointed Chief Executive Officer. "
            "Item 8.01 Other Events. The address changed. SIGNATURES")  # fmt: skip
    got = item_text(body, "5.02")
    assert "John Doe was appointed Chief Executive Officer." in got
    assert "Other Events" not in got and "address changed" not in got


def test_f091_an_index_line_is_not_the_heading():
    # Scripps (0000832428-26-000045): an index page lists "5.02 Departure of ... Officers 3"; the
    # parser took it as the heading and stored the title alone, over a good 1,675-character text
    from app.services.announcements import item_text, title_only

    body = ("INDEX TO CURRENT REPORT ON FORM 8-K Item No. Page 5.02 Departure of Directors or "
            "Certain Officers; Election of Directors; Appointment of Certain Officers; "
            "Compensatory Arrangements of Certain Officers 3 2 Item 5.02 Departure of Directors or "
            "Certain Officers; Election of Directors; Appointment of Certain Officers; "
            "Compensatory Arrangements of Certain Officers. On May 1, 2026 Jane Roe resigned as "
            "Chief Financial Officer. 3 SIGNATURES Pursuant to the requirements")  # fmt: skip
    got = item_text(body, "5.02")
    assert "Jane Roe resigned as Chief Financial Officer." in got and not title_only(got)
    assert "Page" not in got


def test_f091_a_mid_sentence_mention_of_another_item_does_not_end_it():
    # PM 23 Dec: the end is another item's heading, not any mention of one
    from app.services.announcements import item_text

    body = ("Item 5.02 Departure of Directors or Certain Officers. John Doe resigned as Chief "
            "Financial Officer, as reported under Item 8.01 on May 2 and described in the press "
            "release filed as Item 7.01 material, and Jane Roe was appointed in his place. Item "
            "9.01 Financial Statements and Exhibits. (d) "
            "Exhibits. SIGNATURES")  # fmt: skip
    got = item_text(body, "5.02")
    assert "Jane Roe was appointed in his place." in got
    assert "Financial Statements and Exhibits" not in got


def test_f091_the_title_alone_is_not_held_text():
    from app.services.announcements import title_only
    from app.services.leadership_withheld import usable

    heading = (" Departure of Directors or Certain Officers; Election of Directors; "
               "Appointment of Certain Officers; Compensatory Arrangements of Certain "
               "Officers 3 2")  # fmt: skip
    assert title_only(heading) and not usable(heading)
    real = heading + ". On May 1, 2026 Jane Roe resigned as Chief Financial Officer."
    assert not title_only(real) and usable(real)


# F-091 round 2 (QA 23 Dec, 96 wrong of 1,183): each cause, from QA's rows
_T = ("Item 5.02 Departure of Directors or Certain Officers. On May 1, 2026, Jane Roe resigned "
      "as Chief Financial Officer.")  # fmt: skip


@pytest.mark.parametrize("nxt", [
    "ITEM 7.01 REGULATION FD DISCLOSURE. The Company issued a press release.",  # 62 rows: capitals
    "Item 8.01. Other Events. The address changed.",  # no full stop before it (21 rows) ...
    "8.01: Other Events. The address changed.",  # ... a bare number (0001437749-26-006231)
    "It em 9.01. Financial Statements and Exhibits. (d) Exhibits.",  # a split letter (Jabil)
])  # fmt: skip
def test_f091r2_the_next_items_heading_ends_the_item_in_any_form(nxt):
    from app.services.announcements import item_text

    for glue in (" ", " incorporated herein by reference "):
        got = item_text(_T + glue + nxt + " SIGNATURES", "5.02")
        assert got.rstrip().endswith(("Officer.", "by reference")), got
        assert "press release" not in got and "address" not in got and "Exhibits" not in got


def test_f091r2_herein_is_not_in():
    # Kaltura (0001432133-25-000072): "incorporated by reference herein Item 9.01. Financial
    # Statements" was read as a mention ("in Item 9.01") and the exhibit list ran on
    from app.services.announcements import item_text

    body = (_T + " Filed as Exhibit 10.1 and incorporated by reference herein Item 9.01. "
            "Financial Statements and Exhibits. (d) Exhibits 10.1 Severance Plan")  # fmt: skip
    got = item_text(body, "5.02")
    assert "Severance Plan" not in got and got.endswith("herein ")


@pytest.mark.parametrize("tail", [
    "Signatures Pursuant to the requirements of the Securities Exchange Act of 1934, the "
    "registrant has duly caused this report to be signed. Wingstop Inc. By: /s/ J. Doe",
    "Pursuant to the requirements of the Securities Exchange Act of 1934, the registrant has duly "
    "caused this report to be signed. TRAVERE THERAPEUTICS, INC. By: /s/ E. Reed",  # no heading
    "S IGNATURE Pursuant to the requirements of the Securities and Exchange Act of 1934, the "
    "registrant has duly caused this report to be signed.",  # split letter
])  # fmt: skip
def test_f091r2_the_signatures_end_the_item_in_any_case(tail):
    from app.services.announcements import item_text

    got = item_text(_T + " " + tail, "5.02")
    assert "/s/" not in got and "duly caused" not in got and got.rstrip().endswith("Officer.")


def test_f091r2_a_name_or_a_mid_sentence_signature_does_not_end_it():
    from app.services.announcements import item_text

    body = (_T + " He was Chief Executive Officer-elect for Vistana Signature Experiences, Inc., "
            "and a party to the agreement listed on the signature page thereto. He has no family "
            "relationships. SIGNATURES Pursuant to the requirements")  # fmt: skip
    got = item_text(body, "5.02")
    assert "He has no family relationships." in got and "Pursuant" not in got


def test_f091r2_a_quoted_cross_reference_with_its_title_does_not_end_it():
    # PM: a cross-reference may quote the title; the mention words and quotes come first
    from app.services.announcements import item_text

    body = (_T + " The terms are as described under Item 1.01, Entry into a Material Definitive "
            "Agreement, above, and in “Item 2.03 Creation of a Direct Financial Obligation”, and "
            "described in Item 2.01 Completion of Acquisition or Disposition of Assets. She will "
            "remain an adviser. Item 9.01 Financial Statements and Exhibits.")  # fmt: skip
    got = item_text(body, "5.02")
    assert "She will remain an adviser." in got and "Exhibits" not in got


@pytest.mark.parametrize("body,want", [
    # an index line followed by "Signatures" and page numbers (0001654954-26-006769)
    ("Table of Contents Item 5.02 - Departure of Directors or Certain Officers; Election of "
     "Directors; Appointment of Certain Officers; Compensatory Arrangements of Certain Officers 3 "
     "Signatures 4 2 Table of Contents " + _T + " SIGNATURES", _T[10:40]),
    # a cover page's "8-K - ITEM 5.02" before the sub-item heading (0000833640-25-000041)
    ("POWI - 2025 -8-K - ITEM 5.02 0000833640 false 2025-02-03 UNITED STATES SECURITIES AND "
     "EXCHANGE COMMISSION FORM 8-K ☐ Item 5.02(b). On February 3, 2025, John Doe notified the "
     "Company that he intends to retire. SIGNATURES", "(b). On February 3, 2025, John Doe"),
    # a quoted mention with the title (0001104659-25-045127)
    ("Item 2.01 Completion of Acquisition. The information set forth under “Item 5.02 Departure "
     "of Directors or Certain Officers” of this Report is incorporated into this Item 2.01. "
     "Legal Proceedings None. " + _T + " SIGNATURES", _T[10:40]),
    # a mention with a sub-item (0001104659-26-041569)
    ("This Amendment corrects Item 1.01. Item 5.02(e) and Item 7.01 in the Original Form 8-K are "
     "unchanged. Item 1.01. Entry into a Material Definitive Agreement. The merger. Item "
     "5.02(e). Compensatory Arrangements of Certain Officers. John Doe gets a bonus. SIGNATURES",
     "(e). Compensatory Arrangements of Certain Officers. John Doe gets a bonus."),
    # "in this Item 5.02 by reference" is a mention (0001104659-25-049281: title-only stays)
    ("Item 5.02 Departure of Directors or Certain Officers. Item 8.01 Other Events. Jane Roe "
     "will be named chief operating officer, which is incorporated in this Item 5.02 by "
     "reference. More text. SIGNATURES", "Departure of Directors or Certain Officers."),
    # a list of sub-items is a heading (0000717538-25-000010 came out empty)
    ("Item 5.02(b) and (e). Departure of Directors or Certain Officers. Jane Roe resigned. "
     "SIGNATURES", "(b) and (e). Departure of Directors or Certain Officers. Jane Roe resigned."),
])  # fmt: skip
def test_f091r2_the_item_starts_at_its_heading(body, want):
    from app.services.announcements import item_text

    got = " ".join((item_text(body, "5.02") or "").split())
    assert got.startswith(want), got
    assert "UNITED STATES" not in got and "Original Form" not in got and "More text" not in got


# F-091 round 3 (QA 23 Dec, 33 wrong of 1,818 and 18 stored run-ons): each cause, from QA's rows
@pytest.mark.parametrize("nxt", [
    "Item 9.01, “Financial Statements and Exhibits” (d) Exhibits 99.1",  # Moody's
    "Item 7.01Regulation FD Disclosure. The press release.",  # glued (0001104659-26-100607)
    "Item 9.01Financial Statements and Exhibits. (d) Exhibits",  # glued (0001402829-25-000044)
    "Item 7.01 and 9.01 Regulation FD Disclosure. The press release.",  # two numbers (026405)
    "ITEM 9. 01 Financial Statements and Exhibits. (d) Exhibits",  # 0001558370-25-009748
    "Section 9 - Financial Statements and Exhibits Item 9.01. (d) Exhibits",  # a section heading
    "Section 7 – Regulation FD Item 7.01 The press release.",
])  # fmt: skip
def test_f091r3_more_forms_of_the_next_heading_end_the_item(nxt):
    from app.services.announcements import item_text

    got = item_text(_T + " " + nxt + " SIGNATURES", "5.02")
    assert got.rstrip().endswith("Officer."), got
    assert "Exhibits" not in got and "press release" not in got and "Section" not in got


def test_f091r3_a_closing_quote_before_the_heading_is_not_an_opening_one():
    # 0000899715-24-000130: '... "Compensation of Directors." Item 7.01 Regulation FD Disclosure'
    from app.services.announcements import item_text

    body = (_T + ' Her pay is described under the caption "Compensation of Directors." Item '
            "7.01 Regulation FD Disclosure On September 23, 2024, the Company issued a press "
            "release.")  # fmt: skip
    got = item_text(body, "5.02")
    assert got.rstrip().endswith('Directors."') and "press release" not in got, got


@pytest.mark.parametrize("tail", [
    "Pursuant to the requirements of the Securities Exchange Act of 1934, Marchex has duly caused "
    "this Current Report to be signed. MARCHEX, INC. By: /s/ F. Feeney",  # 0000950170-24-141612
    "Pursuant to the requirements of the Securities Exchange Act of 1934, the Company has duly "
    "caused this report to be signed. ProPhase Labs, Inc. By: /s/ T. Karkus",  # ProPhase
    "SIGNA TURE Pursuant to the requirements",  # 0001193125-26-330564
    ". . S I G N A T U R E S",  # 0000320121-26-000027
    "Table of Contents SIGNA TURES Pursuant to the requirements",  # 0001193125-26-059494
])  # fmt: skip
def test_f091r3_every_form_of_the_signatures_ends_it_and_leaves_no_word(tail):
    from app.services.announcements import item_text

    got = item_text(_T + " " + tail, "5.02").rstrip(" .")
    assert got.endswith("Chief Financial Officer"), got


@pytest.mark.parametrize("stray", ["Item.", "Item:", "Items", "Table of Contents"])
def test_f091r3_a_stray_heading_word_at_the_end_goes(stray):
    # "Item. 9.01" (0001079973-25-000341), "Items 7.01 and 9.01" (0001628280-26-077820)
    from app.services.announcements import item_text

    got = item_text(_T + f" {stray} SIGNATURES", "5.02")
    assert got.rstrip().endswith("Officer."), got


@pytest.mark.parametrize("body,want", [
    # an introduction's list of items with quoted titles, the real heading far below (reverse
    # mergers 0001213900-25-086894, -26-062961)
    ("Item 5.01 Changes in Control of Registrant. Item 5.02 Departure of Directors or Principal "
     "Officers. Item 5.06 Change in Shell Company Status. The board is presented below under Item "
     "5.02, “Departure of Directors or Principal Officers; Election of Directors”. Their terms "
     "and committees follow there. Item 2.01 Completion of Acquisition or Disposition of Assets. "
     "The merger closed. " + _T + " SIGNATURES", _T[10:40]),
    # the same list without a mention word before it
    ("This report covers the following: Item 5.02, “Departure of Directors or Principal "
     "Officers”, with the new officers' terms, and the merger. Item 2.01 Completion of "
     "Acquisition or Disposition of Assets. The merger closed. " + _T + " SIGNATURES", _T[10:40]),
    # an index whose entry is followed by its page numbers and the next entry (Scripps,
    # 0000832428-26-000045)
    ("INDEX TO CURRENT REPORT ON FORM 8-K Item No. Page 5.02 Departure of Directors or Certain "
     "Officers; Election of Directors; Appointment of Certain Officers; Compensatory Arrangements "
     "of Certain Officers 3 2 " + _T + " SIGNATURES", _T[10:40]),
    # "Item 5.02e" (0001553350-25-000224)
    ("Item 5.02 Departure of Directors or Certain Officers: Election of Directors. Item 5.02e "
     "Compensatory Arrangements of Certain Officers The employment agreements are effective on "
     "January 1, 2026. SIGNATURES", "Compensatory Arrangements of Certain Officers The employment"),
])  # fmt: skip
def test_f091r3_the_item_starts_at_its_real_heading(body, want):
    from app.services.announcements import item_text

    got = " ".join((item_text(body, "5.02") or "").split())
    assert got.startswith(want), got


# F-091 round 4 (QA 23 Dec, 2 wrong of 2,021)
def test_f091r4_repeated_sub_headings_continue_the_item():
    # Encision (0001079973-25-001851): the text started at "(c) Appointment of ..." and lost (a)
    # and (b), Trudel's resignation as CEO among them
    from app.services.announcements import item_text

    body = ("Item 5.02 Departure of Directors or Certain Officers. Item 5.02 (a) Resignation of "
            "Existing Director. Jane Roe resigned over a disagreement. Item 5.02 (b) Resignation "
            "of CEO. John Doe resigned as CEO. Item 5.02 (c) Appointment of Interim CEO. Ann Poe "
            "was appointed Interim CEO. SIGNATURES")  # fmt: skip
    got = " ".join(item_text(body, "5.02").split())
    assert got.startswith("(a) Resignation of Existing Director. Jane Roe"), got
    assert "John Doe resigned as CEO." in got and got.endswith("Interim CEO.")


def test_f091r4_a_mention_in_an_amendments_note_does_not_start_the_run():
    # 0001104659-26-081590: "the Original 8-K including Item 5.02(d) disclosure regarding ..."
    from app.services.announcements import item_text

    body = ("On May 12, 2026, the Company filed a Current Report on Form 8-K including Item "
            "5.02(d) disclosure regarding the appointment of Jane Roe. Item 5.02 Departure of "
            "Directors or Certain Officers. As of July 1, Ms. Roe chairs the audit committee. "
            "SIGNATURES")  # fmt: skip
    got = " ".join(item_text(body, "5.02").split())
    assert got.startswith("Departure of Directors or Certain Officers. As of July 1"), got


def test_f091r4_a_section_word_before_a_bare_number_goes_but_not_a_sentences_own():
    # 0001041061-25-000041: "... attached as exhibit 99.1 Section 9.01 Financial Statements"
    from app.services.announcements import item_text

    got = item_text(_T + " The release is attached as exhibit 99.1 Section 9.01 Financial "
                    "Statements and Exhibits (d) 99.1", "5.02")  # fmt: skip
    assert got.rstrip().endswith("exhibit 99.1"), got
    own = item_text(_T + " It is not subject to the liabilities of that Section 9.01 Financial "
                    "Statements and Exhibits", "5.02")  # fmt: skip
    assert own.rstrip().endswith("of that Section"), own  # (citigroup 0001104659-25-114632)
