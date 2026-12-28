"""Restrict user-entered TLS source paths to certificate directories."""
import re
from pathlib import PurePosixPath

def validate_path(value,kind):
    if not isinstance(value,str) or not re.fullmatch(r'/[A-Za-z0-9._/-]{1,249}',value) or '..' in value.split('/') or '//' in value:
        raise ValueError('Enter an absolute certificate file path without traversal.')
    p=PurePosixPath(value)
    default='/etc/anivpn/panel.crt' if kind=='cert' else '/etc/anivpn/panel.key'
    if value==default: return value
    if str(p).startswith('/etc/anivpn/certs/') and p.suffix.lower() in (('.crt','.pem','.cer') if kind=='cert' else ('.key','.pem')):
        return value
    if re.fullmatch(r'/etc/letsencrypt/live/[A-Za-z0-9._-]+/'+('fullchain.pem' if kind=='cert' else 'privkey.pem'),value):
        return value
    raise ValueError('Use /etc/anivpn/certs/ or a Let’s Encrypt live certificate path.')
