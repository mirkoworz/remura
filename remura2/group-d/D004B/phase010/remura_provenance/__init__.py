"""REMURA: provenienza, unita', qualita' e ammissibilita' di volume, delta, CVD e footprint.

Offline, solo libreria standard. Legge envelope RC3.5 tramite il validatore di remura_core e produce schede
derivate: non modifica il messaggio, non lo ritrasmette, non ricostruisce valori mancanti.
"""
from .features import FEATURES, assess_bar, unit_of
from .ledger import Card, Ledger, incompatibilities
from .model import REASONS, ClaimError, Feature

__version__ = "0.2.0"
__all__ = ["Ledger", "Card", "Feature", "FEATURES", "REASONS", "ClaimError", "assess_bar", "incompatibilities", "unit_of"]
