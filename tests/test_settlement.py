from dataclasses import replace
from datetime import datetime, timezone

import pytest

from breadshare.bakery_registry.contracts import StalePlan
from breadshare.bakery_registry.export import digest
from breadshare.bakery_registry.service import sign_donation_round
from breadshare.bakery_registry.settlement import (
    active_settlements, read_settlement, settlement_history, sign_settlement, summarize_settlement,
)
from breadshare.bakery_registry.storage import DonationRegister
from breadshare.donation_balance.settlement import retained_units, settle_transfer_increment
from breadshare.settings import COHORTS, DEFAULT_BUDGET


@pytest.fixture
def archive(tmp_path):
    return DonationRegister(tmp_path / 'work' / 'register.sqlite3')


def statement(donation_round_desk, budget=DEFAULT_BUDGET, cutoff=None):
    return settle_transfer_increment(donation_round_desk.shelf_tag_population, donation_round_desk.surplus_estimate_model,
                                     donation_round_desk.handoff_check_report, donation_round_desk.donation_round_capacity(budget), cutoff)


def test_settlement_pool_is_the_backcheck_window_not_the_training_window(donation_round_desk):
    population = donation_round_desk.shelf_tag_population
    training = {pair.shelf_tag.key for pair in population.surplus_estimate_training}
    control = {candidate.shelf_tag.key for candidate in population.settlement_pool}
    assert control and not control & training
    window = population.pickup_amendment_window
    assert all(window.handoff_check_holdout_start <= candidate.shelf_tag.counted_at < window.handoff_check_holdout_end
               for candidate in population.settlement_pool)


def test_both_sides_offset_and_unilateral_differences_are_booked_or_deferred(donation_round_desk):
    result = statement(donation_round_desk)
    assert result.counts['offset'] > 0
    for line in result.lines:
        if line.side == 'both':
            assert line.verdict == 'offset' and line.pieces == 0
        elif line.verdict == 'booked':
            assert line.receipt_state == 'matured' and line.pieces == line.observed_pieces
        elif line.verdict == 'pending':
            assert line.receipt_state != 'matured' and line.pieces is None and line.observed_pieces is None
        else:
            raise AssertionError(line)
    assert result.counts.get('neither', 0) + len(result.lines) == len(donation_round_desk.shelf_tag_population.settlement_pool)
    booked_gain = sum(line.pieces for line in result.lines if line.verdict == 'booked' and line.side == 'model')
    booked_shortfall = sum(line.pieces for line in result.lines if line.verdict == 'booked' and line.side == 'baseline')
    assert result.booked_gain_pieces == pytest.approx(booked_gain)
    assert result.booked_shortfall_pieces == pytest.approx(booked_shortfall)
    assert result.booked_pieces == pytest.approx(booked_gain - booked_shortfall)


def test_unresolved_difference_is_deferred_instead_of_booked_as_a_gain(donation_round_desk):
    early = datetime(2026, 9, 28, tzinfo=timezone.utc)
    result = statement(donation_round_desk, 8, early)
    pending = [line for line in result.lines if line.verdict == 'pending']
    assert pending and all(line.pieces is None for line in pending)
    assert not result.certified
    assert result.pending_difference == pytest.approx(result.pending_gain_pieces - result.pending_shortfall_pieces)
    assert result.booked_pieces == pytest.approx(
        result.booked_gain_pieces - result.booked_shortfall_pieces)
    assert result.booked_gain_pieces == 0  # the only gain has no receipt yet
    # Same budget at a later cutoff books the receipt that has since arrived.
    later = statement(donation_round_desk, 8, donation_round_desk.pickup_amendment_window.pickup_amendment_frozen_at)
    assert later.booked_gain_pieces > result.booked_gain_pieces
    assert later.certified


def test_a_missing_receipt_does_not_turn_a_shortfall_into_zero(donation_round_desk):
    early = datetime(2026, 9, 25, tzinfo=timezone.utc)
    result = statement(donation_round_desk, 17, early)
    deferred_shortfall = [line for line in result.lines if line.verdict == 'pending' and line.side == 'baseline']
    assert deferred_shortfall
    assert all(line.receipt_state in {'late_receipt', 'no_receipt', 'conflicting_receipts', 'premature_receipt'}
               for line in deferred_shortfall)
    assert result.booked_shortfall_pieces >= 0


def test_self_pickup_retention_is_the_same_on_both_sides(donation_round_desk):
    candidates = list(donation_round_desk.shelf_tag_population.settlement_pool)
    retained = {retained_units(candidate.shelf_tag) for candidate in candidates}
    assert retained == {6, 3}
    for candidate in candidates:
        expected = 6 if candidate.shelf_tag.storefront_class == COHORTS[0] else 3
        assert retained_units(candidate.shelf_tag) == expected
    result = statement(donation_round_desk)
    assert result.retained_units == sum(retained_units(candidate.shelf_tag) for candidate in candidates)


def test_same_quota_means_the_model_and_baseline_run_on_the_same_capacity(donation_round_desk):
    result = statement(donation_round_desk, 12)
    assert result.budget == 12
    # Re-running with the same quota and cutoff is reproducible.
    assert result.json() == statement(donation_round_desk, 12).json()


def test_settlement_document_is_signed_once_and_late_receipts_do_not_rewrite_it(archive, donation_round_desk):
    early_cutoff = datetime(2026, 9, 25, tzinfo=timezone.utc)
    early = statement(donation_round_desk, 17, early_cutoff)
    document = early.json()
    issued = sign_settlement(archive, document, digest(document), 0, '夜班结算员')
    assert issued['version'] == 1 and issued['pending_difference'] > 0
    frozen = read_settlement(archive, 1)
    assert frozen['statement'] == document
    summary = summarize_settlement(frozen['statement'])
    assert summary['counts']['pending_lines'] == early.counts.get('pending_gain', 0) + early.counts.get('pending_shortfall', 0)
    assert not summary['certified']
    # A later statement is a new signed version; version 1 is unchanged.
    later = statement(donation_round_desk, 17, donation_round_desk.pickup_amendment_window.pickup_amendment_frozen_at)
    sign_settlement(archive, later.json(), digest(later.json()), 1, '夜班结算员')
    assert read_settlement(archive, 1)['statement'] == document
    assert settlement_history(archive)[0]['version'] == 2
    assert active_settlements(archive) == 2


def test_settlement_signing_is_idempotent_and_rejects_a_stale_register(archive, donation_round_desk):
    document = statement(donation_round_desk).json()
    first = sign_settlement(archive, document, digest(document), 0, '结算员')
    retry = sign_settlement(archive, document, digest(document), 0, '第二班')
    assert retry == first | {'replay': True}
    assert len(settlement_history(archive)) == 1
    other = statement(donation_round_desk, DEFAULT_BUDGET + 1).json()
    with pytest.raises(StalePlan, match='settlement_register_changed'):
        sign_settlement(archive, other, digest(other), 0, '他人')
    with pytest.raises(StalePlan, match='settlement_changed'):
        sign_settlement(archive, other, '0' * 64, 1, '他人')
    assert active_settlements(archive) == 1


def test_settlement_cutoff_requires_a_timezone(donation_round_desk):
    naive = datetime(2026, 9, 28)
    with pytest.raises(ValueError, match='settlement_cutoff_timezone_required'):
        statement(donation_round_desk, 8, naive)


def test_empty_settlement_pool_is_refused(donation_round_desk):
    population = replace(donation_round_desk.shelf_tag_population, settlement_pool=())
    with pytest.raises(ValueError, match='empty_settlement_pool'):
        settle_transfer_increment(population, donation_round_desk.surplus_estimate_model,
                                  donation_round_desk.handoff_check_report, donation_round_desk.donation_round_capacity(8))


def test_donation_round_signing_is_not_disturbed_by_the_settlement_register(archive, donation_round_desk):
    plan = donation_round_desk.donation_round()
    sign_donation_round(archive, plan, digest(plan), 0, '计划员')
    document = statement(donation_round_desk).json()
    sign_settlement(archive, document, digest(document), 0, '结算员')
    # Separate version spaces: the settlement raises the settlement head, not the plan head.
    assert active_settlements(archive) == 1
    retry = sign_donation_round(archive, plan, digest(plan), 0, '计划员')
    assert retry['version'] == 1 and retry['replay']
