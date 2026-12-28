"""Portal passwords use scrypt. NT hash is solely for MS-CHAPv2 compatibility."""
import base64, hashlib, hmac, secrets, struct, time, re, unicodedata
def valid_admin_password(password):
    """Admin passwords may be any nonempty length; control characters are not accepted."""
    return isinstance(password,str) and bool(password) and not any(unicodedata.category(c)=="Cc" for c in password)
def password_hash(password):
    salt=secrets.token_bytes(16)
    digest=hashlib.scrypt(password.encode(),salt=salt,n=2**14,r=8,p=1,dklen=32)
    return salt.hex()+':'+digest.hex()
def verify_password(password, stored):
    try:
        salt,digest=stored.split(':')
        actual=hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=2**14,r=8,p=1,dklen=32)
        return hmac.compare_digest(actual,bytes.fromhex(digest))
    except (ValueError,TypeError): return False
def nt_hash(password):
    # RFC 1320 MD4, required by RFC 2759; not used for portal authentication.
    msg=bytearray(password.encode('utf-16le')); length=len(msg)*8
    msg.append(128)
    while len(msg)%64!=56: msg.append(0)
    msg.extend(struct.pack('<Q',length))
    state=[0x67452301,0xefcdab89,0x98badcfe,0x10325476]
    mask=0xffffffff
    def rol(x,n): x &= mask; return ((x<<n)|(x>>(32-n)))&mask
    for offset in range(0,len(msg),64):
        x=struct.unpack('<16I',msg[offset:offset+64]); a,b,c,d=state
        for order,rot,constant,fn in [
          (range(16),(3,7,11,19),0,lambda b,c,d:(b&c)|(~b&d)),
          ((0,4,8,12,1,5,9,13,2,6,10,14,3,7,11,15),(3,5,9,13),0x5a827999,lambda b,c,d:(b&c)|(b&d)|(c&d)),
          ((0,8,4,12,2,10,6,14,1,9,5,13,3,11,7,15),(3,9,11,15),0x6ed9eba1,lambda b,c,d:b^c^d)]:
            for i,k in enumerate(order):
                a,b,c,d=d,rol(a+fn(b,c,d)+x[k]+constant,rot[i%4]),b,c
        state=[(v+w)&mask for v,w in zip(state,(a,b,c,d))]
    return struct.pack('<4I',*state).hex()
def make_password(): return secrets.token_urlsafe(15)
def token_hash(token): return hashlib.sha256(token.encode()).hexdigest()
def totp_secret(): return base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=')
def verify_totp(secret,code,now=None):
    if not secret or not re.fullmatch(r'\d{6}',code or ''): return False
    key=base64.b32decode(secret+'='*((-len(secret))%8))
    count=int(time.time() if now is None else now)//30
    for n in range(count-1,count+2):
        digest=hmac.new(key,struct.pack('>Q',n),hashlib.sha1).digest()
        pos=digest[-1]&15
        value=(int.from_bytes(digest[pos:pos+4],'big')&0x7fffffff)%1000000
        if hmac.compare_digest(f'{value:06d}',code): return True
    return False
