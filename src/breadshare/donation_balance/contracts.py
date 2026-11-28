from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Readout:
    donation_round_selected: int
    exposed: int
    missed: int
    held_exposure: int
    value: float
    per_group: dict

    def json(self):
        return {'selected': self.donation_round_selected, 'exposed': self.exposed, 'missed': self.missed,
                'held_exposure': self.held_exposure, 'value': self.value, 'cohorts': self.per_group}


@dataclass(frozen=True, slots=True)
class Comparison:
    surplus_estimate_model: Readout
    surplus_estimate_baseline: Readout
    lost: tuple[str, ...]
    gained: tuple[str, ...]

    def json(self):
        return {'model': self.surplus_estimate_model.json(), 'baseline': self.surplus_estimate_baseline.json(), 'lost': self.lost,
                'gained': self.gained, 'delta': round(self.surplus_estimate_model.value - self.surplus_estimate_baseline.value, 4)}


@dataclass(frozen=True, slots=True)
class SettlementLine:
    """One replay box, decided as offset, booked, or pending review."""

    key: str
    area: str
    cohort: str
    side: str
    verdict: str
    receipt_state: str
    pieces: float | None
    observed_pieces: float | None
    demand: int
    forecast: float
    baseline: float

    @property
    def direction(self):
        return 'cancelled' if self.side == 'both' else ('gain' if self.side == 'model' else 'shortfall')

    def json(self):
        return {'key': self.key, 'area': self.area, 'cohort': self.cohort, 'side': self.side,
                'direction': self.direction, 'verdict': self.verdict, 'receipt_state': self.receipt_state,
                'pieces': None if self.pieces is None else round(self.pieces, 4),
                'observed_pieces': None if self.observed_pieces is None else round(self.observed_pieces, 4),
                'demand': self.demand, 'forecast': round(self.forecast, 4), 'baseline': round(self.baseline, 4)}


@dataclass(frozen=True, slots=True)
class SettlementStatement:
    """Transfer increment for one replay budget at one receipt cutoff."""

    budget: int
    cutoff: str
    holdout_start: str
    holdout_end: str
    training_size: int
    holdout_size: int
    retained_units: int
    lines: tuple[SettlementLine, ...]
    counts: dict
    booked_gain_pieces: float
    booked_shortfall_pieces: float
    pending_gain_pieces: float
    pending_shortfall_pieces: float
    certified: bool

    @property
    def booked_pieces(self):
        return round(self.booked_gain_pieces - self.booked_shortfall_pieces, 4)

    @property
    def pending_difference(self):
        return round(self.pending_gain_pieces - self.pending_shortfall_pieces, 4)

    def json(self):
        return {'budget': self.budget, 'cutoff': self.cutoff,
                'window': {'start': self.holdout_start, 'end': self.holdout_end},
                'training_size': self.training_size, 'holdout_size': self.holdout_size,
                'retained_units': self.retained_units, 'counts': dict(sorted(self.counts.items())),
                'booked': {'gain_pieces': self.booked_gain_pieces, 'shortfall_pieces': self.booked_shortfall_pieces,
                           'net_pieces': self.booked_pieces},
                'pending': {'expected_gain_pieces': self.pending_gain_pieces,
                            'expected_shortfall_pieces': self.pending_shortfall_pieces,
                            'net_expected_pieces': self.pending_difference},
                'certified': self.certified,
                'lines': [line.json() for line in self.lines]}
