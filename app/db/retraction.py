"""D-08: soft-retracted facts are hidden from every read.

A fact credited to the wrong registrant (a parent's figure stored under its subsidiary from a
combined filing) is never deleted: its quality_status becomes "misattributed" and the reason is
kept in the review record. Every ORM select of financial_facts or dividend_facts leaves those
rows out, wherever the query is written (statements, /facts, TTM, valuation inputs, screen,
exports, marts, chat), so no reader can fall back to one. The loader opts out
(`execution_options(include_misattributed=True)`): it must see them to keep their status and
not insert their key again.
"""

from __future__ import annotations

from sqlalchemy import event
from sqlalchemy.orm import Session, with_loader_criteria

MISATTRIBUTED = "misattributed"


def _install() -> None:
    from app.db.models import DividendFact, FinancialFact

    @event.listens_for(Session, "do_orm_execute")
    def _hide_misattributed(state) -> None:
        if not state.is_select or state.execution_options.get("include_misattributed"):
            return
        for model in (FinancialFact, DividendFact):
            state.statement = state.statement.options(
                with_loader_criteria(
                    model,
                    lambda cls: cls.quality_status.is_distinct_from(MISATTRIBUTED),
                    include_aliases=True,
                )
            )
