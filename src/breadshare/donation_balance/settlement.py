"""Transfer-increment settlement over the time-isolated backcheck population.

The model plan and the historical-median plan each run one schedule under the
same quota and the same self-pickup holdback.  Boxes picked by both sides
offset.  A box picked by only one side is a difference, and it is booked only
when the closeout receipt is mature at the settlement cutoff.  Everything else
is deferred as a pending difference, so waiting for every receipt is not
required, and a deferred shortfall is never silently turned into an increment.

The settlement population is the backcheck-window population.  Its control
rows are exactly the rows excluded from training, so no holdout label leaks
into the fit.
"""

from collections import Counter

from ..charity_replay.service import review_surplus_estimate
from ..closeout_clock.vintages import match_closeout_tally
from ..pickup_rounds.domain import self_pickup_units
from ..pickup_rounds.service import prepare_donation_round, propose_donation_round_line
from ..surplus_kernel.service import estimate_shelf_tag_batch
from .accounting import surplus_estimate_observed_risk
from .contracts import SettlementLine, SettlementStatement


def retained_units(shelf_tag):
    """Self-pickup units kept back before a box is offered for transfer."""
    return self_pickup_units(shelf_tag)


def settlement_cutoff(population, cutoff=None):
    if cutoff is None:
        cutoff = population.settlement_cutoff or population.pickup_amendment_window.pickup_amendment_frozen_at
    if cutoff.utcoffset() is None:
        raise ValueError('settlement_cutoff_timezone_required')
    return cutoff


def judge_receipt(population, candidate, cutoff):
    """Receipt state at the cutoff; a late receipt never rewrites earlier judgements."""
    receipt, problem = match_closeout_tally(candidate.shelf_tag, population.receipt_index, cutoff)
    if problem:
        return problem, None
    return 'matured', receipt


def settle_transfer_increment(population, surplus_estimate_fit, handoff_check_report, capacity, cutoff=None):
    """Adjudicate one replay budget's transfer increments at a receipt cutoff."""
    cutoff = settlement_cutoff(population, cutoff)
    pool = population.settlement_pool
    if not pool:
        raise ValueError('empty_settlement_pool')
    candidates = [candidate.shelf_tag for candidate in pool]
    estimates = estimate_shelf_tag_batch(surplus_estimate_fit, candidates)
    decisions = {candidate.shelf_tag.key: review_surplus_estimate(candidate.shelf_tag, estimate, handoff_check_report)
                 for candidate, estimate in zip(pool, estimates, strict=True)}
    judged = {candidate.shelf_tag.key: judge_receipt(population, candidate, cutoff) for candidate in pool}
    model_choices, baseline_choices = [], []
    for candidate, estimate in zip(pool, estimates, strict=True):
        decision = decisions[candidate.shelf_tag.key]
        clock = candidate.decision_at or candidate.shelf_tag.bakery_received
        model_choices.append(propose_donation_round_line(candidate.shelf_tag, decision, clock))
        baseline_choices.append(propose_donation_round_line(
            candidate.shelf_tag, decision, clock, surplus_estimate_observed_risk(estimate.surplus_estimate_baseline)))
    model_picks = {row.propose_donation_round_line.key
                   for row in prepare_donation_round(model_choices, capacity).donation_round_selected()}
    baseline_picks = {row.propose_donation_round_line.key
                      for row in prepare_donation_round(baseline_choices, capacity).donation_round_selected()}
    lines, counts = [], Counter()
    booked_gain = booked_shortfall = pending_gain = pending_shortfall = 0.0
    for candidate, estimate in zip(pool, estimates, strict=True):
        key = candidate.shelf_tag.key
        in_model, in_baseline = key in model_picks, key in baseline_picks
        decision = decisions[key]
        if in_model and in_baseline:
            lines.append(_line(candidate, estimate, decision, 'both', 'offset', judged[key][0], 0.0))
            counts['offset'] += 1
            continue
        if not in_model and not in_baseline:
            counts['neither'] += 1
            continue
        side = 'model' if in_model else 'baseline'
        receipt_state, receipt = judged[key]
        if receipt is None:
            expected = decision.chosen if in_model else estimate.surplus_estimate_baseline
            lines.append(_line(candidate, estimate, decision, side, 'pending', receipt_state, None))
            counts[f'pending_{"gain" if in_model else "shortfall"}'] += 1
            if in_model:
                pending_gain += expected
            else:
                pending_shortfall += expected
            continue
        observed = receipt.value
        lines.append(_line(candidate, estimate, decision, side, 'booked', receipt_state, observed))
        counts[f'booked_{"gain" if in_model else "shortfall"}'] += 1
        if in_model:
            booked_gain += observed
        else:
            booked_shortfall += observed
    lines.sort(key=lambda line: (line.verdict == 'offset', line.key))
    window = population.pickup_amendment_window
    return SettlementStatement(
        budget=capacity.total, cutoff=cutoff.isoformat(),
        holdout_start=window.handoff_check_holdout_start.isoformat(),
        holdout_end=window.handoff_check_holdout_end.isoformat(),
        training_size=len(population.surplus_estimate_training), holdout_size=len(population.handoff_check_holdout),
        retained_units=sum(retained_units(candidate.shelf_tag) for candidate in pool),
        lines=tuple(lines), counts=dict(counts),
        booked_gain_pieces=round(booked_gain, 4), booked_shortfall_pieces=round(booked_shortfall, 4),
        pending_gain_pieces=round(pending_gain, 4), pending_shortfall_pieces=round(pending_shortfall, 4),
        certified=not (counts['pending_gain'] or counts['pending_shortfall']))


def _line(candidate, estimate, decision, side, verdict, receipt_state, pieces):
    return SettlementLine(
        key=candidate.shelf_tag.key, area=candidate.shelf_tag.store_zone, cohort=candidate.shelf_tag.storefront_class,
        side=side, verdict=verdict, receipt_state=receipt_state, pieces=pieces,
        observed_pieces=pieces if receipt_state == 'matured' else None, demand=candidate.shelf_tag.basket_units,
        forecast=decision.chosen, baseline=estimate.surplus_estimate_baseline)
