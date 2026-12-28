"""Private per-user customer links; token and VPN password are sealed at rest."""
import os, secrets, re
from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken
from .security import token_hash

def cipher():
    return Fernet(Path(os.environ.get('PORTAL_KEY_FILE','/etc/anivpn/portal.key')).read_bytes().strip())

def seal(value):
    return cipher().encrypt(value.encode()).decode()

def unseal(value):
    if not value:
        return None
    try:
        return cipher().decrypt(value.encode()).decode()
    except (InvalidToken, ValueError):
        return None

def new_link():
    token=secrets.token_urlsafe(32)
    return token,token_hash(token),seal(token)

def valid_token(token):
    return bool(re.fullmatch(r'[A-Za-z0-9_-]{43}',token or ''))
