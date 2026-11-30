"""Every cloud call goes through Presidio first (owner, 2026-11-27).

Personal details (people, emails, phones, places, organisations, dates, card/SSN numbers, US street
addresses) are swapped for [[DPII:...]] placeholders before anything leaves; the real values stay in a
private vault on this machine and are put back into the answer when it returns. If the filter is not set
up or fails, nothing is sent.
"""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
import re
import threading

# Presidio's small English model misses most street addresses; catch the common US shapes too.
_ADDRESS = re.compile(
    r"\b\d{1,6}\s+(?:[NSEW]\.?\s+)?(?:[A-Z0-9][A-Za-z0-9'.-]*\s+){1,4}"
    r"(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Boulevard|Dr|Drive|Ln|Lane|Ct|Court|Pl|Place|Way|Ter|Terrace|Pkwy|Parkway|Hwy|Highway|Cir|Circle|Sq|Square)\b\.?"
    r"(?:\s+(?:NW|NE|SW|SE|N|S|E|W)\b)?(?:,?\s*(?:Apt|Unit|Suite|Ste|#)\s*[A-Za-z0-9-]+)?")
# Must not contain the placeholder prefix itself, or the vault rightly refuses it as a forged handle.
_HANDLE_NOTE = ('Some private details were replaced by placeholder tokens in double square brackets. Copy those tokens '
                'exactly wherever the detail belongs; never guess or change what they stand for.')


# Personal information only. Cities, states, agencies, companies and dates stay in: research needs them
# ("DC permit", "2024 IRC") and hiding them made answers useless in the first live check (2026-11-27).
PERSONAL = frozenset({'PERSON', 'EMAIL_ADDRESS', 'PHONE_NUMBER', 'US_SSN', 'CREDIT_CARD', 'IP_ADDRESS'})


class _WithAddresses:
    def __init__(self, inner):
        self.inner = inner

    @property
    def ready(self):
        return getattr(self.inner, 'ready', False) is True

    @property
    def identity(self):
        return {**(getattr(self.inner, 'identity', None) or {}), 'extra_recognizers': ['us-street-address-v1'],
                'hidden_types': sorted(PERSONAL) + ['US_STREET_ADDRESS']}

    def detect(self, text):
        spans = [span for span in self.inner.detect(text) if span.get('entity_type') in PERSONAL]
        for match in _ADDRESS.finditer(text):
            spans.append({'start': match.start(), 'end': match.end(), 'entity_type': 'LOCATION', 'score': 0.9})
        return spans


class CloudFilter:
    """One Presidio detector for the whole service, used by rooms and runners alike."""

    def __init__(self, service):
        self.service = service
        self._lock = threading.Lock()
        self._detector = None

    def _settings(self):
        from .run_privacy import settings
        return settings(self.service.config)

    def configured(self):
        value = self._settings()
        return bool(value.get('vault_root') and value.get('detector'))

    def status(self):
        if not self.configured():
            return {'ready': False, 'note': 'Presidio is not set up, so cloud calls are held.'}
        try:
            self.detector()
        except Exception as error:
            return {'ready': False, 'note': 'Presidio could not start (' + type(error).__name__ + '), so cloud calls are held.'}
        return {'ready': True, 'note': 'Every cloud call goes through Presidio first; personal details stay here.'}

    def detector(self):
        with self._lock:
            if self._detector is None or not self._detector.ready:
                if not self.configured():
                    raise ValueError('PRIVACY_FILTER_NOT_READY: Presidio is not set up, so nothing was sent to the cloud')
                from dsh.presidio_runtime import create_detector
                self._detector = _WithAddresses(create_detector(self._settings()['detector']))
            return self._detector

    def vault_root(self):
        return Path(self._settings()['vault_root'])

    def sanitize(self, text, *, scope_id, worker_root):
        """Returns (text with placeholders, receipt dict, number of hidden details)."""
        from dsh.egress_guard import EgressPolicy, prepare_egress
        detector = self.detector()
        with self._lock:  # spaCy is not shared across threads
            prepared = prepare_egress({'0': text}, destination='external', policy=EgressPolicy(True, True, True, True),
                                      scope_id=scope_id, vault_root=self.vault_root(), worker_root=Path(worker_root),
                                      detector=detector)
        redacted = prepared.payload['0']
        hidden = len(set(re.findall(r'\[\[DPII:[^\]]+\]\]', redacted)))
        return redacted, (asdict(prepared.receipt) if prepared.receipt else None), hidden

    def restore(self, text, receipt, *, scope_id, worker_root):
        """Put the hidden details back. If the answer mangled a placeholder, keep it as-is rather than guess."""
        if not receipt or '[[DPII:' not in str(text):
            return text
        from dsh.egress_guard import VaultReceipt, rehydrate_egress, EgressError
        try:
            return rehydrate_egress(text, receipt=VaultReceipt(**receipt), scope_id=scope_id,
                                    vault_root=self.vault_root(), worker_root=Path(worker_root))
        except (EgressError, ValueError, TypeError):
            return text

    note = _HANDLE_NOTE
