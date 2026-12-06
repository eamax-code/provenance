"""S-05: fiscal-year names follow the company's own 10-K wording, never its DEI tag alone."""

from collections import Counter
from datetime import date

from app.services import fiscal_convention as fc
from app.services import periods


def _offset(text: str, fye: str | None) -> int | None:
    return fc.wording_offset(fc.wording(f"<html><body><p>{text}</p></body></html>", fye))


def test_wording_states_the_start_year_name():
    # Gap / Home Depot: a year ending in January named by the year it starts in
    assert _offset("Fiscal 2025 ended on January 31, 2026 and consisted of 52 weeks.", "0201") == -1
    assert (
        _offset("fiscal 2025 Fiscal year ended February 1, 2026 (includes 52 weeks)", "0131") == -1
    )
    assert _offset("the year ended January 27, 2017 (&ldquo;fiscal 2016&rdquo;).", "0131") == -1


def test_wording_states_the_end_year_name():
    # 99 Cents Only: its DEI tags 2016, its 10-K names the year ended January 2017 fiscal 2017
    text = ("Our fiscal year 2017 (&ldquo;fiscal 2017&rdquo;) began on January 30, 2016 and "
            "ended January 27, 2017 and consisted of 52 weeks.")  # fmt: skip
    assert _offset(text, "0127") == 0


def test_no_dated_wording_means_no_offset():
    # Mentor Graphics: "During the fiscal year ended January 31, 2017" names no fiscal year
    assert (
        _offset("During the fiscal year ended January 31, 2017, we continued ...", "0131") is None
    )
    assert _offset("Fiscal 2012 consisted of 53 weeks.", "0202") is None


def test_quarters_and_comparisons_are_not_mappings():
    # a quarter's end, or a second period between the two, would give a wrong mapping
    assert _offset("the second quarter of fiscal 2025 ended August 2, 2025", "0131") is None
    assert _offset("fiscal 2025 ended August 2, 2025", "0131") is None  # not the year-end month
    assert (
        _offset("Sales in fiscal 2025 compared to the year ended February 1, 2025", "0131") is None
    )
    assert _offset("fiscal 2024 and the fiscal year ended February 1, 2026", "0131") is None
    # within a month of the year end, so only the part-of-year words exclude it
    assert _offset("fiscal 2025 transition period ended December 31, 2025", "0131") is None


def test_disagreeing_wording_is_no_offset():
    assert fc.wording_offset(Counter({-1: 2, 0: 2})) is None
    assert fc.wording_offset(Counter({-1: 3, 0: 1})) == -1
    assert fc.wording_offset(Counter({-3: 5})) is None  # not a convention


def test_the_offset_names_every_year_and_dei_disagreements_are_only_listed():
    # Lands' End: one DEI year tagged otherwise; splitting the history there would name two
    # years FY2022, so the offset applies throughout and the stray year is only listed
    rows = [(date(y, 1, 31), 0 if y == 2022 else -1, f"a{y}") for y in range(2016, 2027)]
    assert fc.dei_disagrees(rows, -1, "0131") == [2022]
    conv = ("0131", -1)
    labels = [periods.label(e, "annual", conv) for e, _, _ in rows]
    assert len(set(labels)) == len(labels) and labels[-1] == "FY2025" and labels[6] == "FY2021"
    assert periods.label(date(2025, 4, 30), "quarterly", conv) == "Q1 FY2025"
    assert periods.label_basis(conv) == "company's 10-K wording"
    assert periods.label_basis(("0131", None)) == "end-year rule"
    assert periods.label(date(2026, 1, 31), "annual", ("0131", None)) == "FY2026"


def test_only_statements_about_the_reported_year_count():
    # Xura's 10-K for December 2015 names a future January year after its change of year end
    xura = "the year ending January 31, 2017 (or fiscal 2016), we cannot assure you"
    assert fc.wording(xura, "1231", date(2015, 12, 31)) == Counter()
    assert fc.wording(xura, "1231") == Counter({-1: 1})


def test_figures_headers_and_sentences_between_are_not_mappings():
    dycom = "fiscal 2024: Fiscal Year Ended January 31, 2026 January 25, 2025 January 27, 2024"
    assert _offset(dycom, "0130") is None
    mexco = ("Fiscal 2025 We had net income of $1,305,722 for the year ended March 31, 2026, "
             "compared to")  # fmt: skip
    assert _offset(mexco, "0331") is None
    tata = "Fiscal 2022, the breakdown of which is as follows: Year ended March 31, 2023 2022"
    assert _offset(tata, "0331") is None
    assert fc.wording_offset(Counter({-2: 5, -1: 3, 0: 1})) is None  # mostly nonsense
    # a sentence, even without figures, is not a definition
    sentence = (
        "Fiscal 2025 we kept up a good pace in our home market for the year ended March 31, 2026"
    )
    assert _offset(sentence, "0331") is None


def test_candidates_are_proposed_by_the_dei_only():
    rows = {"a": [(date(2025, 1, 31), -1, "x"), (date(2026, 1, 31), -1, "y")],
            "b": [(date(2025, 12, 31), 0, "z")]}  # fmt: skip
    assert fc.candidates(rows) == ["a"]


def test_the_common_ways_filings_word_it():
    # each phrasing as a real 10-K has it (Claire's, Dell, Kyocera, Michaels, VF, Abercrombie)
    claires = ('Our fiscal year ended February 3, 2018 ("Fiscal 2017") consisted of 53 weeks, '
               'while both of our fiscal years ended January 28, 2017 ("Fiscal 2016") and '
               'January 30, 2016 ("Fiscal 2015") consisted of 52 weeks.')  # fmt: skip
    assert set(fc.wording(claires, "0203")) == {-1}  # no 0 from the next clause's date
    assert _offset('The fiscal years ended February 1, 2013 ("Fiscal 2013")', "0129") == 0
    kyocera = '"fiscal 2018" refers to Kyocera\'s fiscal year ended March 31, 2018'
    assert _offset(kyocera, "0331") == 0
    michaels = 'References to "fiscal 2020" relate to the 52 weeks ended January 30, 2021'
    assert _offset(michaels, "0130") == -1
    vf = ('All references to "Fiscal 2026" relate to VF\'s current fiscal year which ran from '
          "March 30, 2025 through March 28, 2026.")  # fmt: skip
    assert _offset(vf, "0328") == 0
    assert _offset('the years ended March 2026 ("Fiscal 2026")', "0328") == 0
    table = "Fiscal year Year ended / ending Number of weeks Fiscal 2025 January 31, 2026 52"
    assert _offset(table, "0130") == -1
    # a 13-week period is a quarter, even near the year end
    assert _offset("fiscal 2025 relates to the 13 weeks ended January 31, 2026", "0131") is None


def test_a_glossary_or_list_never_pairs_a_date_with_the_next_name():
    # Constellation's glossary and Hawkins' list: each date belongs to the name before it
    glossary = ("Fiscal 2025 the Company's fiscal year ended February 28, 2025 Fiscal 2026 the "
                "Company's fiscal year ended February 28, 2026 Fiscal 2027")  # fmt: skip
    assert set(fc.wording(glossary, "0228")) == {0}
    hawkins = ('"fiscal 2026" means our fiscal year ended March 29, 2026, "fiscal 2025" means '
               "our fiscal year ended March 30, 2025")  # fmt: skip
    assert set(fc.wording(hawkins, "0328")) == {0}


def test_offsets_are_measured_against_the_end_year_rule():
    # Soho House: a year ending in the first days of January is already the year before
    assert _offset('the year ended on January 1, 2023 ("Fiscal 2022")', "0102") == 0


def test_a_rejected_match_does_not_hide_the_valid_one_inside_it():
    five_below = ('References to "fiscal year 2026" or "fiscal 2026" refer to the period from '
                  "February 1, 2026 to January 30, 2027.")  # fmt: skip
    assert _offset(five_below, "0130") == -1


def test_a_list_of_dates_is_not_a_mapping():
    # Dollar Tree: which name goes with which date is not said
    dollar_tree = "fiscal 2025 and fiscal 2024, which ended January 31, 2026 and February 1, 2025"
    assert fc.wording(dollar_tree, "0130", date(2026, 1, 31)) == Counter()


def test_naming_the_reported_year_needs_no_stored_year_end():
    # 99 Cents Only moved its year end from March to January; the stored "0330" is stale
    text = ('Our fiscal year 2017 ("fiscal 2017") began on January 30, 2016 and ended January '
            "27, 2017")  # fmt: skip
    assert set(fc.wording(text, "0330", date(2017, 1, 27))) == {0}
    # "refer to ... as" names the year too (dELiA*s)
    delias = 'We refer to the 52-week fiscal year ended February 1, 2014 as "fiscal 2013,"'
    assert fc.wording(delias, "1231", date(2014, 2, 1)) == Counter({-1: 1})


def test_a_list_paired_by_respectively_names_each_year():
    """S-05b: the years and the dates listed in one sentence, paired in order; only the year the
    filing reports counts. Names first (Dollar General, Kroger, quoted: Dollar Tree, Academy),
    or dates first (Ross, DXL), or quoted names with no "fiscal" (Victoria's Secret)."""
    own = date(2026, 1, 31)
    dg = ("references to years 2026, 2025, 2024 and 2023, which represent fiscal years ending or "
          "ended January 29, 2027, January 30, 2026, January 31, 2025 and February 2, 2024, "
          "respectively.")  # fmt: skip
    assert fc.wording(dg, "0129", date(2026, 1, 30)) == Counter({-1: 1})
    kroger = ("All references to 2025, 2024 and 2023 are to the fiscal years ended January 31, "
              "2026, February 1, 2025 and February 3, 2024, respectively, unless")  # fmt: skip
    assert fc.wording(kroger, "0130", own) == Counter({-1: 1})
    dltr = ('any references to "fiscal 2026," "fiscal 2025," "fiscal 2024," and "fiscal 2023," '
            "relate to as of or for the years ended January 30, 2027, January 31, 2026, February"
            " 1, 2025 and February 3, 2024, respectively.")  # fmt: skip
    assert fc.wording(dltr, "0130", own) == Counter({-1: 1})
    academy = ('References to "2022" "2023," "2024," and "2025" relate to our fiscal years ended '
               "January 28, 2023, February 3, 2024, February 1, 2025, and January 31, 2026, "
               "respectively, unless")  # fmt: skip
    assert fc.wording(academy, "0131", own) == Counter({-1: 1})
    ross = ("Our fiscal years ended January 31, 2026, February 1, 2025, and February 3, 2024 are "
            "referred to as fiscal 2025, fiscal 2024, and fiscal 2023, respectively.")  # fmt: skip
    assert fc.wording(ross, "0201", own) == Counter({-1: 1})
    dxl = ("We refer to our fiscal years ended January 31, 2026, February 1, 2025 and February 3, "
           '2024 as "fiscal 2025," "fiscal 2024" and "fiscal 2023," respectively.')  # fmt: skip
    assert fc.wording(dxl, "0131", own) == Counter({-1: 1})
    vs = ('As used herein, "2025" and "2024" refer to the fifty-two-week periods ended January 31,'
          " 2026 and February 1, 2025, respectively, and")  # fmt: skip
    assert fc.wording(vs, "0130", own) == Counter({-1: 1})
    # bare years sharing the date's month and day (Comverse; UTi names its years by their end)
    comverse = ("fiscal 2011 and fiscal 2010 mean the fiscal years ended January 31, 2012 and "
                "2011, respectively")  # fmt: skip
    assert fc.wording(comverse, "0131", date(2012, 1, 31)) == Counter({-1: 1})
    uti = ("our fiscal years ended January 31, 2015, 2014, and 2013 (which we refer to as fiscal "
           "2015, 2014, and 2013, respectively)")  # fmt: skip
    assert fc.wording(uti, "0131", date(2015, 1, 31)) == Counter({0: 1})
    # and the first name is never paired with the first date alone (DIH: both are named by their
    # end, "fiscal 2024" is not the year ended March 31, 2025)
    dih = ('"Fiscal 2025" and "fiscal 2024" refer to the year ended March 31, 2025 and 2024, '
           "respectively.")  # fmt: skip
    assert fc.wording(dih, "0331", date(2025, 3, 31)) == Counter({0: 1})
    # not a naming: plain figures paired by "respectively", or counts that differ
    sales = ("Net sales for 2025 and 2024 were $10 and $9 for the years ended January 31, 2026 "
             "and February 1, 2025, respectively.")  # fmt: skip
    assert fc.wording(sales, "0131", own) == Counter()
    # years listed, but neither "fiscal" nor quoted names: no naming is said
    plain = ("Store counts in years 2025 and 2024 are as of the periods ended January 31, 2026 "
             "and February 1, 2025, respectively.")  # fmt: skip
    assert fc.wording(plain, "0131", own) == Counter()
    uneven =("references to 2025 and 2024 are to the fiscal years ended January 31, 2026, "
              "February 1, 2025 and February 3, 2024, respectively.")  # fmt: skip
    assert fc.wording(uneven, "0131", own) == Counter()
    quarters = ("references to 2025 and 2024 are to the fiscal quarters ended January 31, 2026 "
                "and February 1, 2025, respectively.")  # fmt: skip
    assert fc.wording(quarters, "0131", own) == Counter()


def test_more_ways_filings_word_it():
    """S-05b phrasings, each as the 10-K has it."""
    own = date(2026, 1, 31)
    pvh = "Our 2025 year commenced on February 3, 2025 and ended on February 1, 2026."
    assert fc.wording(pvh, "0131", date(2026, 2, 1)) == Counter({-1: 1})
    lulu = 'We refer to the fiscal year ended February 1, 2026 as "2025," the fiscal year ended'
    assert fc.wording(lulu, "0131", date(2026, 2, 1)) == Counter({-1: 1})
    chewy = 'Our 2025 fiscal year ended February 1, 2026 and included 52 weeks ("Fiscal Year 2025")'
    assert fc.wording(chewy, "0201", date(2026, 2, 1)) == Counter({-1: 1})
    petsmart = "The 2013 fiscal year ended on February 2, 2014 , and was a 52-week year."
    assert fc.wording(petsmart, "0202", date(2014, 2, 2)) == Counter({-1: 1})
    kohls = ("The following fiscal periods are presented in this report: Fiscal Year Ended Number "
             "of Weeks 2025 January 31, 2026 52 2024 February 1, 2025 52")  # fmt: skip
    assert fc.wording(kohls, "0129", own) == Counter({-1: 1})
    torrid = ('For example, references to "fiscal year 2025" or similar references refer to the '
              "fiscal year ended January 31, 2026.")  # fmt: skip
    assert fc.wording(torrid, "0131", own) == Counter({-1: 1})
    # a bare year in a table without the header is a figure, not a name
    assert fc.wording("Total 2025 January 31, 2026 52", "0131", own) == Counter()
    rex = '"fiscal year 2025" means the period February 1, 2025 to January 31, 2026.'
    assert fc.wording(rex, "0131", own) == Counter({-1: 1})
    staples = ('Fiscal year 2016 (" 2016 ") consisted of the 52 weeks ended January 28, 2017 , '
               "fiscal year 2015")  # fmt: skip
    assert fc.wording(staples, "0129", date(2017, 1, 28)) == Counter({-1: 1})
    # but not a part of the year: "consisted of the 13 weeks ended"
    assert fc.wording(staples.replace("52", "13"), "0129", date(2017, 1, 28)) == Counter()
    saks = 'Fiscal year 2012 contained 53 weeks and ended on February 2, 2013 ("2012").'
    assert fc.wording(saks, "0129", date(2013, 2, 2)) == Counter({-1: 1})
    # "and" with anything else between is still a second period
    also = "Fiscal year 2012 contained a charge and ended on February 2, 2013."
    assert fc.wording(also, "0129", date(2013, 2, 2)) == Counter()
    pep_boys = ("Fiscal 2014 and Fiscal 2013, which ended January 31, 2015 and February 2, 2014, "
                "respectively, were comprised of 52 weeks.")  # fmt: skip
    assert fc.wording(pep_boys, "0202", date(2015, 1, 31)) == Counter({-1: 1})
    jos_a_bank = ("will be referred to herein by their fiscal year designations: Fiscal year 2012 "
                  "February 2, 2013 Fiscal year 2013 February 1, 2014 Fiscal year 2014 January 31,"
                  " 2015 Each fiscal year")  # fmt: skip
    assert fc.wording(jos_a_bank, "0130", date(2014, 2, 1)) == Counter({-1: 1})
    # a header row: the date after the second name is not that name's (no name follows it)
    header = "Fiscal 2025 Fiscal 2024 January 31, 2026 February 1, 2025 Net sales"
    assert fc.wording(header, "0131", own) == Counter()


def test_the_calendar_year_rule_names_the_reported_year():
    """S-05b: "the calendar year in which the fiscal year begins" (Designer Brands, Torrid,
    Victoria's Secret, Coldwater Creek) names a year ended January 31, 2026 "2025"; "... in
    which it ends" names it 2026. Only with the year the filing reports."""
    begins = (
        "References to a fiscal year refer to the calendar year in which the fiscal year begins."
    )
    assert fc.wording(begins, "0130", date(2026, 1, 31)) == Counter({-1: 1})
    assert fc.wording(begins, "0130") == Counter()
    torrid = "Fiscal years are identified according to the calendar year in which they begin."
    assert fc.wording(torrid, "0131", date(2026, 1, 31)) == Counter({-1: 1})
    ends = "Fiscal years are named for the calendar year in which the fiscal year ends."
    assert fc.wording(ends, "0130", date(2026, 1, 31)) == Counter({0: 1})
    # a December year begins and ends in the same calendar year
    assert fc.wording(begins, "1231", date(2025, 12, 31)) == Counter({0: 1})
