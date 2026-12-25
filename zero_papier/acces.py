"""Le mot de passe de la page web et les sessions."""
import hashlib
import hmac
import secrets
import threading
import time

from . import chemins

DUREE_S = 90 * 24 * 3600
LONGUEUR_MIN = 10
ECHECS_MAX, PAUSE_S = 5, 60
_echecs: list[float] = []
_garde = threading.Lock()


def _hacher(mot: str, sel: bytes) -> str:
    return hashlib.scrypt(mot.encode(), salt=sel, n=2**15, r=8, p=1, maxmem=2**26).hex()


def definir(mot: str) -> None:
    if len(mot) < LONGUEUR_MIN:
        raise ValueError(f"Au moins {LONGUEUR_MIN} caractères.")
    sel = secrets.token_bytes(16)
    # Un nouveau secret déconnecte tous les appareils.
    chemins.ecrire_config({**chemins.config(), "acces": {
        "sel": sel.hex(), "empreinte": _hacher(mot, sel), "secret": secrets.token_hex(32)}})


def defini() -> bool:
    return "acces" in chemins.config()


def verifier(mot: str) -> bool:
    """Un essai à la fois, et une pause après trop d'échecs."""
    with _garde:
        _echecs[:] = [t for t in _echecs if time.monotonic() - t < PAUSE_S]
        if len(_echecs) >= ECHECS_MAX:
            raise ValueError("Trop d'essais. Attends une minute.")
        a = chemins.config()["acces"]
        if hmac.compare_digest(_hacher(mot, bytes.fromhex(a["sel"])), a["empreinte"]):
            return True
        _echecs.append(time.monotonic())
        return False


def _signer(fin: str) -> str:
    return hmac.new(bytes.fromhex(chemins.config()["acces"]["secret"]), fin.encode(), "sha256").hexdigest()


def ouvrir_session() -> str:
    fin = str(int(time.time()) + DUREE_S)
    return f"{fin}.{_signer(fin)}"


def session_valide(jeton: str) -> bool:
    fin, _, signature = jeton.partition(".")
    return defini() and fin.isdigit() and hmac.compare_digest(signature.encode(), _signer(fin).encode()) and int(fin) > time.time()
