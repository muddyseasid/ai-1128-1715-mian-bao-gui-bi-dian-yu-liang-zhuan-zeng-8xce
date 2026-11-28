from dataclasses import dataclass


class PublishError(ValueError):
    pass


class StalePlan(PublishError):
    pass


@dataclass(frozen=True, slots=True)
class DonationRegisterEntry:
    version: int
    document: str
    issued_at: str
    operator: str
    budget: int
    item_count: int
    replay: bool = False

    def present(self):
        return {
            'version': self.version, 'document': self.document, 'issued_at': self.issued_at,
            'operator': self.operator, 'budget': self.budget, 'item_count': self.item_count,
            'replay': self.replay,
        }


@dataclass(frozen=True, slots=True)
class SettlementRegisterEntry:
    version: int
    document: str
    issued_at: str
    operator: str
    budget: int
    cutoff: str
    booked_pieces: float
    pending_difference: float
    replay: bool = False

    def present(self):
        return {
            'version': self.version, 'document': self.document, 'issued_at': self.issued_at,
            'operator': self.operator, 'budget': self.budget, 'cutoff': self.cutoff,
            'booked_pieces': self.booked_pieces, 'pending_difference': self.pending_difference,
            'replay': self.replay,
        }
