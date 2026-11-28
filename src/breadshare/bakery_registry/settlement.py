import json
from datetime import datetime, timezone

from .contracts import PublishError, SettlementRegisterEntry, StalePlan
from .export import canonical, digest
from .storage import DonationRegister, settlement_version

HEAD = 'version, document, issued_at, operator, budget, cutoff, booked_pieces, pending_difference'


def active_settlements(donation_register: DonationRegister):
    with donation_register.connection() as database:
        return settlement_version(database)


def settlement_history(donation_register: DonationRegister, limit=30, before=None):
    if not 1 <= limit <= 100 or (before is not None and before < 1):
        raise PublishError('invalid_history_window')
    with donation_register.connection() as database:
        if before is None:
            rows = database.execute(f'SELECT {HEAD} FROM settlements ORDER BY version DESC LIMIT ?', (limit,)).fetchall()
        else:
            rows = database.execute(f'SELECT {HEAD} FROM settlements WHERE version < ? ORDER BY version DESC LIMIT ?',
                                    (before, limit)).fetchall()
    return [SettlementRegisterEntry(**dict(record)).present() for record in rows]


def read_settlement(donation_register: DonationRegister, requested):
    with donation_register.connection() as database:
        row = database.execute(f'SELECT {HEAD}, body FROM settlements WHERE version = ?', (requested,)).fetchone()
    if row is None:
        return None
    metadata = dict(row)
    document = json.loads(metadata.pop('body'))
    return {'settlement': SettlementRegisterEntry(**metadata).present(), 'statement': document}


def sign_settlement(donation_register: DonationRegister, statement_document, claimed_digest, expected_version, operator):
    """Sign a frozen statement.  Later receipts never rewrite a signed settlement."""
    operator = operator.strip()
    if not operator or len(operator) > 40 or not operator.isprintable():
        raise PublishError('invalid_operator')
    fingerprint = digest(statement_document)
    if claimed_digest != fingerprint:
        raise StalePlan('settlement_changed')
    body = canonical(statement_document)
    with donation_register.transaction() as database:
        existing = database.execute(f'SELECT {HEAD} FROM settlements WHERE document = ?', (fingerprint,)).fetchone()
        if existing:
            return SettlementRegisterEntry(**dict(existing), replay=True).present()
        latest = settlement_version(database)
        if latest != expected_version:
            raise StalePlan('settlement_register_changed')
        entry = SettlementRegisterEntry(latest + 1, fingerprint, datetime.now(timezone.utc).isoformat(), operator,
                                        statement_document['budget'], statement_document['cutoff'],
                                        statement_document['booked']['net_pieces'],
                                        statement_document['pending']['net_expected_pieces'])
        database.execute(f'INSERT INTO settlements ({HEAD}, body) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                         (entry.version, entry.document, entry.issued_at, entry.operator, entry.budget, entry.cutoff,
                          entry.booked_pieces, entry.pending_difference, body))
    return entry.present()


def summarize_settlement(statement_document):
    """Counts are read back from the frozen statement, never from live receipts."""
    lines = statement_document['lines']
    booked = [line for line in lines if line['verdict'] == 'booked']
    pending = [line for line in lines if line['verdict'] == 'pending']
    return {
        'budget': statement_document['budget'], 'cutoff': statement_document['cutoff'],
        'counts': {'booked_lines': len(booked), 'pending_lines': len(pending),
                   'offset_lines': sum(line['verdict'] == 'offset' for line in lines)},
        'booked': dict(statement_document['booked']),
        'pending': {'net_expected_pieces': statement_document['pending']['net_expected_pieces'],
                    'lines': len(pending)},
        'certified': statement_document['certified'],
    }
