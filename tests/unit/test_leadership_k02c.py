"""K-02c step 1 (PM, 17 Dec): a CEO, CFO or chair title qualified by a business unit or another
entity ("CEO CIB", "CFO, Consumer Banking", "Chairman of Fund") does not name the company's holder
of that role. The titles are as filed on Forms 3/4/5 (insider_filings, scanned 18 Dec without the
census-B companies), truncated where the form truncates them."""

from __future__ import annotations

import pytest

from app.services.leadership import names_role

JPM = {"jpmorgan", "chase", "co", "jpm"}


@pytest.mark.parametrize("role,title,own", [
    ("ceo", "Chairman & CEO", JPM),
    ("ceo", "President and CEO", set()),
    ("ceo", "Co-CEO", set()),
    ("ceo", "Co-Chief Executive Officer", set()),
    ("ceo", "CEO and Director", set()),
    ("ceo", "Chief Executive Office", set()),  # truncated by the form
    ("ceo", "President, Chief Executive Off", set()),
    ("ceo", "Chief Executive Officer (CEO)", set()),
    ("ceo", "Interim Chief Executive Off.", set()),
    ("ceo", "President, CEO, CFO Secretary", set()),
    ("ceo", "President VP CEO COO", set()),
    ("ceo", "Interim Co-CEO, CEO Intel Prod", set()),  # one unqualified mention is enough
    ("ceo", "President & CEO NBT Bancorp", {"nbt", "bancorp", "inc", "nbtb"}),  # the issuer itself
    ("ceo", "Pres. & CEO of NCLH", {"norwegian", "cruise", "line", "holdings", "ltd", "nclh"}),
    ("cfo", "EVP CFO Treasurer & Secretary", set()),
    ("cfo", "VP, CFO Treasurer", set()),
    ("cfo", "Chief Financial Officer (CFO)", set()),
    ("cfo", "Interim CFO*", set()),
    ("cfo", "EVP CHIEF FINANCIAL OFF", set()),
    ("chair", "Chairman of the BOD", set()),
    ("chair", "Executive Chairman Board", set()),
    ("chair", "Non-Exec Chairman of the Boar", set()),
    ("chair", "Chairman President & CEO", set()),
    ("chair", "Chairman of Bd of Dir", set()),
    ("chair", "Exec. Chair. Company & Bank", set()),
])  # fmt: skip
def test_a_company_level_title_names_the_role(role, title, own):
    assert names_role(role, title, own)


@pytest.mark.parametrize("role,title,own", [
    ("ceo", "Co-President; CEO CIB", JPM),  # JPMorgan: Petno, a segment CEO
    ("ceo", "Co-CEO CCB", JPM),
    ("ceo", "Co-CEO Comm. & Invest. Bank", JPM),
    ("ceo", "President & COO, CEO CIB", JPM),
    ("ceo", "CEO, Consumer & Community Banking", JPM),
    ("ceo", "President & CEO of the Adviser", set()),
    ("ceo", "CEO of Subsidiary", set()),
    ("ceo", "President/CEO FedEx Express", {"fedex", "corp", "fdx"}),  # a subsidiary named after it
    ("ceo", "Pres. & CEO of NCL", {"norwegian", "cruise", "line", "holdings", "ltd", "nclh"}),
    ("ceo", "Global CEO Work Dynamics", set()),
    ("ceo", "President & CEO Elect", set()),  # not the holder yet
    ("cfo", "EVP, CFO Aflac Japan", {"aflac", "inc", "afl"}),
    ("cfo", "CFO of the Adviser", set()),
    ("cfo", "SVP, CFO L&R and CAO", set()),
    ("cfo", "SVP, CAO & CFO US", set()),
    ("cfo", "CFO Designate", set()),
    ("chair", "Chairman Emeritus", set()),
    ("chair", "Executive Chair RJBank", {"raymond", "james", "financial", "inc", "rjf"}),
    ("chair", "EVP & Chair Beer", set()),
    ("chair", "Chairman of Fund", set()),
    ("chair", "Exec Chair Coors Spirits Co", {"molson", "coors", "beverage", "co", "tap"}),
    ("chair", "Chairman of Invest Committee", set()),
])  # fmt: skip
def test_a_unit_qualified_title_does_not_name_the_role(role, title, own):
    assert not names_role(role, title, own)
