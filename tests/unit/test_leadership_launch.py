"""Leadership launch fix (owner and PM, 22 Dec): the classes of census C0 (k02c/launch/c0_result).

T: a title naming the role for someone else ("Exec. Advisor to CEO", "Office of the CEO", "Chief
of Staff to the Chairman & CEO") does not name the holder of that role (RGA: Simon Wainwright shown
as CEO). The titles are as filed on Forms 3/4/5."""

from __future__ import annotations

import pytest

from app.services.leadership import names_role


@pytest.mark.parametrize("role,title", [
    ("ceo", "Exec. Advisor to CEO"),  # RGA, Wainwright (census C0)
    ("ceo", "SVP, Senior Advisor to the CEO"),
    ("ceo", "Office of the CEO"),
    ("ceo", "EVP, Office of the CEO"),
    ("ceo", "SEVP, GC & Chf of Staff to CEO"),
    ("ceo", "SVP, COS to the Chairman & CEO"),
    ("chair", "SVP, COS to the Chairman & CEO"),
    ("ceo", "Sr. Advisor to the CEO and CFO"),
    ("cfo", "Sr. Advisor to the CEO and CFO"),
    ("cfo", "SVP & Advisor to the CFO"),
    ("chair", "Sr Advisor, Office of Chairman"),
    ("chair", "Sr Advisor, Off of Chairman"),
    ("chair", "Sr Advisor, Ofc of Chairman"),
    ("chair", "Special Advisor to Chairman"),
])  # fmt: skip
def test_a_title_serving_the_role_holder_does_not_name_the_role(role, title):
    assert not names_role(role, title, set())


@pytest.mark.parametrize("role,title", [
    ("ceo", "Chairman of the Board & CEO"),
    ("ceo", "Chairman of the Board and Chief Executive Officer"),
    ("chair", "Chairman of the Board & CEO"),
    ("ceo", "President & CEO"),
    ("cfo", "EVP, Chief Financial Officer"),
    ("chair", "Executive Chairman"),
    ("ceo", "Director, Chairman, President and CEO"),
])  # fmt: skip
def test_the_holders_own_titles_still_name_the_role(role, title):
    assert names_role(role, title, set())
