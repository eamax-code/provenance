"""AV-17: dividend declarations read from an announcement's text by fixed rules
(docs/contracts/dividend-events.md). Sentences are from real 8-K exhibits."""

from __future__ import annotations

from datetime import date

import pytest

from app.services import dividend_events as D

FILED = date(2026, 11, 4)


def one(text, filed=FILED):
    events, _ = D.parse(text, filed)
    assert len(events) == 1, events
    return events[0]


def test_a_declaration_with_its_dates_in_the_next_sentence():
    e = one("Dividend EA has declared a quarterly cash dividend of $0.19 per share of the "
            "Company's common stock. The dividend is payable on December 23, 2025 to "
            "stockholders of record as of the close of business on December 3, 2025.",
            date(2025, 10, 28))  # fmt: skip
    assert (e["amount"], e["record_date"], e["payable_date"]) == (0.19, "2025-12-03", "2025-12-23")
    assert e["declared_date"] is None  # never the filing date
    assert e["ex_date"] == {"date": "2025-12-03", "derived": True,
                            "basis": "the record date (T+1 settlement, record dates from "
                                     "2024-05-29)"}  # fmt: skip
    assert (e["security_class"], e["kind"], e["frequency"]) == ("common", "regular", "quarterly")


def test_a_stated_declaration_date_after_a_heading_and_an_abbreviation():
    e = one("Capital On October 12, 2026, the Board of Directors of The Goldman Sachs Group, Inc. "
            "declared a dividend of $ 5.00 per common share to be paid on December 30, 2026 to "
            "common shareholders of record on December 2, 2026.")  # fmt: skip
    assert (e["declared_date"], e["amount"]) == ("2026-10-12", 5.0)
    assert (e["payable_date"], e["record_date"]) == ("2026-12-30", "2026-12-02")


def test_will_pay_and_points_inside_the_gap():
    e = one("NVIDIA will pay its next quarterly cash dividend of $0.25 per share on December 23, "
            "2026, to all shareholders of record on December 2, 2026.")  # fmt: skip
    assert (e["amount"], e["payable_date"]) == (0.25, "2026-12-23")
    assert e["record_date"] == "2026-12-02"
    e = one("The Board of Directors of Broadcom has approved a quarterly cash dividend of $0.65 "
            "per share. The dividend is payable on September 30, 2026 to stockholders of record "
            "at the close of business (5:00 p.m. Eastern Time) on September 21, 2026.")  # fmt: skip
    assert (e["payable_date"], e["record_date"]) == ("2026-09-30", "2026-09-21")


def test_cents_increases_and_years_left_out():
    e = one("The company also declared a fourth-quarter regular dividend of 15 cents per share, "
            "payable on Dec. 1 to shareholders of record at the close of business on Nov. 7.",
            date(2025, 10, 23))  # fmt: skip
    assert (e["amount"], e["payable_date"], e["record_date"]) == (0.15, "2025-12-01", "2025-11-07")
    assert e["year_inferred"] is True
    e = one("Board of Directors declared an increase in the quarterly cash dividend from $0.08 per "
            "share to $0.0875 per share. This dividend is payable on June 12, 2026, to "
            "shareholders of record as of June 1, 2026.")  # fmt: skip
    assert e["amount"] == 0.0875
    e = one("The Company's board of directors has declared a cash dividend of $0.076 per share, "
            "representing a 2.7% increase from the prior quarterly dividend of $0.074 per share. "
            "The dividend is payable on June 3, 2025, to stockholders of record as of May 20, "
            "2025.", date(2025, 5, 8))  # fmt: skip
    assert e["amount"] == 0.076


def test_preferred_series_and_special():
    e = one("The Microchip Board also declared a quarterly cash dividend on its 7.50% Series A "
            "Mandatory Convertible Preferred Stock of $16.875 per share (which represents $0.8438 "
            "per depositary share) which is payable on June 15, 2025 to stockholders of record on "
            "June 1, 2025.", date(2025, 5, 8))  # fmt: skip
    assert (e["security_class"], e["series"]) == ("preferred", "Series A")
    assert e["amount"] == 16.875
    e = one("The Board declared a special cash dividend of $1.00 per share, payable on "
            "December 15, 2026 to shareholders of record on December 1, 2026.")  # fmt: skip
    assert e["kind"] == "special"


def test_a_highlight_and_its_paragraph_are_one_event():
    events, _ = D.parse(
        "Board of Directors declared third quarter dividend of $0.11 per share. The Amrize Board "
        "of Directors declared a dividend of $0.11 per share for the third quarter to be paid on "
        "November 18, 2026.", FILED)  # fmt: skip
    assert [(e["amount"], e["payable_date"]) for e in events] == [(0.11, "2026-11-18")]


@pytest.mark.parametrize(
    "text",
    [  # real earnings-release sentences that mention a dividend without declaring one
        "Dividends During the third quarter of fiscal 2025, the Company paid cash dividends of "
        "$122.4 million, for a total of $376.4 million of dividends paid during the nine months "
        "ended June 30, 2025.",
        "Amrize has paid $364 million of dividends year to date, including the special one time "
        "dividend for 2025 and quarterly dividends for the first and second quarters of 2026.",
        "Book value per share grew 6.8%, before $223.8 million of capital returned to "
        "shareholders through special and ordinary dividends.",
        "This raises the annualized rate by $0.16 per share to $3.30 per share.",
        "Dividend • Dividends declared during 2025 totaled $3.620 per share, an increase of 3.7% "
        "compared to total dividends declared during 2024 of $3.490 per share.",
        "The Board of Directors has indicated its intention to increase the annual dividend by "
        "$0.30 per share to $3.30 in 2025, though all future dividends must be declared by the "
        "Board.",
        "Utility Dividend Update The Hawaiian Electric Board of Directors declared a $10 million "
        "cash dividend payable to HEI for the first quarter of 2025.",
        "Common Stock Dividend During the fourth quarter of 2024, the Company declared and paid a "
        "common stock cash dividend of $0.330 per share, for a total of $122.8 million.",
        "VF's ability to pay and declare dividends or repurchase its stock in the future;",
    ],
)  # fmt: skip
def test_mentions_that_are_not_declarations(text):
    assert D.parse(text, FILED)[0] == []


def test_the_ex_date_at_the_t1_switch():
    # the exchanges and DTCC: a 2024-05-28 record date was ex on 2024-05-24 (27 May was Memorial
    # Day), a 2024-05-29 record date ex on 2024-05-29; nothing went ex on 2024-05-28
    assert D.ex_date(None, date(2024, 5, 28))["date"] == "2024-05-24"
    assert D.ex_date(None, date(2024, 5, 29))["date"] == "2024-05-29"
    assert D.ex_date(None, date(2024, 4, 1))["date"] == "2024-03-28"  # Good Friday closed
    assert D.ex_date(date(2024, 5, 23), date(2024, 5, 28)) == {
        "date": "2024-05-23", "derived": False, "basis": "stated"}  # fmt: skip
    assert D.ex_date(None, None) is None


def test_the_nyse_calendar():
    assert date(2024, 3, 29) in D.nyse_holidays(2024)  # Good Friday
    assert date(2024, 10, 14) not in D.nyse_holidays(2024)  # Columbus Day: open
    assert date(2025, 1, 9) in D.nyse_holidays(2025)  # national day of mourning
    assert date(2021, 12, 31) not in D.nyse_holidays(2021)  # a Saturday New Year is not observed
    assert date(2027, 12, 24) in D.nyse_holidays(2027)  # Christmas on a Saturday: Friday closed


# Every error the tuning rounds found (provenance-review/2026-12-08/av17_stored_gate*.txt), fixed
# so a later rule cannot bring one back: (text, filed, the fields expected, or None for no event)
REGRESSIONS = [
    # round 1: a date before "approved"; "(preferred)" earlier on a run-on line; "Payment will be
    # made on"; a board that "increased its quarterly cash dividend to"
    ("On April 30, 2026, Atkore's Board of Directors approved a quarterly dividend payment of "
     "$0.33 per share of common stock payable on May 29, 2026 to stockholders of record on May "
     "19, 2026",
     date(2026, 5, 5),
     {"declared_date": "2026-04-30", "amount": 0.33, "record_date": "2026-05-19"}),
    ("Dividends paid: $92.8 million (common); $59.2 million (preferred) Common dividends declared: "
     "The company is announcing a fourth quarter cash dividend of $0.205 per share to holders of "
     "common shares. The dividend is payable on March 4, 2025, to common shareholders of record at "
     "the close of business on February 14, 2025, with an ex-dividend date of February 14, 2025.",
     date(2025, 1, 28),
     {"security_class": "common", "amount": 0.205, "payable_date": "2025-03-04"}),
    ("The Company also announced that its Board of Directors declared a quarterly dividend of "
     "$0.20 per share of the Company's common stock. Payment will be made on March 6, 2026, to "
     "shareholders of record on February 17, 2026.",
     date(2026, 2, 4), {"payable_date": "2026-03-06", "record_date": "2026-02-17"}),
    ("On September 18, 2025, the Company reported that its Board of Directors increased its "
     "quarterly cash dividend to $0.910 per share, equivalent to an annualized dividend rate of "
     "$3.64 per share. The dividend was paid on October 15, 2025 to shareholders of record as of "
     "September 30, 2025.",
     date(2025, 10, 30), {"amount": 0.91, "declared_date": "2025-09-18",
                          "record_date": "2025-09-30"}),
    # round 2: the amount of the declaring clause, not an earlier one; a capital-return total
    ("Increased annual base dividend by 5% to $4.20 per share; declared Q4 2025 base cash dividend "
     "of $1.05 per share payable on March 12, 2026; implies a 2.4% annualized yield",
     date(2026, 2, 23), {"amount": 1.05, "payable_date": "2026-03-12"}),
    ("Street returned a total of $631 million of capital to common shareholders, including $400 "
     "million of share repurchases and $231 million (or $0.84 per share) of declared dividends",
     date(2026, 7, 16), None),
    # round 3: a rate, not a dividend; a running total; "an increase" later in the sentence is not
    # the declaring verb
    ("Paid dividend of $1.80 per share, and increased the 2026 dividend to $1.90 per share, the "
     "25th consecutive annual increase", date(2026, 2, 18), None),
    ("Since initiating our dividend program in January 2023, Immersion has paid or declared "
     "approximately $1.01 per share in dividends to shareholders.", date(2026, 7, 27), None),
    ("The Company declared a second quarter 2025 dividend on March 4, 2025 of $2.38 per share that "
     "was paid on June 6, 2025 to all stockholders of record as of May 16, 2025, representing a 6% "
     "increase from the same period in 2024.",
     date(2025, 8, 5), {"declared_date": "2025-03-04", "year_inferred": False,
                        "payable_date": "2025-06-06"}),
    # round 4: "declared and set aside for payment on" is the payment date
    ("A dividend of $0.78125 per share of Series D Mandatory Convertible Preferred Stock has been "
     "declared and set aside for payment on September 1, 2026 to holders of record of Series D "
     "Mandatory Convertible Preferred Stock as of the close of business on August 15, 2026.",
     date(2026, 7, 30), {"declared_date": None, "payable_date": "2026-09-01",
                         "security_class": "preferred", "series": "Series D"}),
    # round 5: a summary of dividends declared; declarations with no record or payment date
    ("Dividends declared were $0.44 per common share in the current quarter and $1.76 per common "
     "share over the past twelve months.", date(2025, 4, 30), None),
    ("The company declared a $0.075 per share dividend on common stock on July 31, 2025.",
     date(2025, 7, 31), None),
    ("Subsequent to year end, declared a quarterly common stock dividend of $0.435 per share, an "
     "increase of 1.2%.", date(2026, 2, 4), None),
]  # fmt: skip


@pytest.mark.parametrize(("text", "filed", "expected"), REGRESSIONS)
def test_errors_found_in_the_tuning_rounds_stay_fixed(text, filed, expected):
    events, _ = D.parse(text, filed)
    if expected is None:
        assert events == []
    else:
        assert len(events) == 1, events
        assert {k: events[0][k] for k in expected} == expected
