import hashlib, hmac, secrets, json, time, re
from base64 import urlsafe_b64encode, urlsafe_b64decode

def password_hash(password: str) -> str:
    if len(password)<12 or len(password)>256:
        raise ValueError("Use a password of 12–256 characters.")
    salt=secrets.token_bytes(16)
    digest=hashlib.scrypt(password.encode(),salt=salt,n=2**14,r=8,p=1,dklen=32)
    return "scrypt$"+salt.hex()+"$"+digest.hex()

def verify_password(password, encoded):
    try:
        scheme,salt,digest=encoded.split("$")
        if scheme!="scrypt" or len(password)>256 or len(salt)!=32 or len(digest)!=64:
            return False
        actual=hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=2**14,r=8,p=1,dklen=32)
        return hmac.compare_digest(actual,bytes.fromhex(digest))
    except (ValueError,TypeError):
        return False

def digest_token(value):
    return hashlib.sha256(value.encode()).hexdigest()

def canonical(data):
    return json.dumps(data,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()

def sign_certificate(data,key_id,keys):
    message=b"hexhive-certificate-v1\0"+key_id.encode()+b"\0"+canonical(data)
    return urlsafe_b64encode(hmac.new(keys[key_id],message,hashlib.sha256).digest()).decode().rstrip("=")

def verify_certificate(data,key_id,signature,keys):
    if key_id not in keys or not re.fullmatch(r"[A-Za-z0-9_-]{43}",signature):
        return False
    return hmac.compare_digest(sign_certificate(data,key_id,keys),signature)

def parse_keys(value):
    keys={}
    for token in value.split(","):
        if not token: continue
        name,sep,key=token.partition(":")
        if not sep or not re.fullmatch(r"[A-Za-z0-9_-]{1,20}",name) or name in keys:
            raise ValueError("Invalid certificate key ID")
        raw=bytes.fromhex(key)
        if len(raw)<32: raise ValueError("Certificate keys must be at least 32 bytes")
        keys[name]=raw
    return keys

class Auth:
    def __init__(self, db, username, encoded_password):
        if not username or not encoded_password or not re.fullmatch(r"scrypt\$[a-f0-9]{32}\$[a-f0-9]{64}",encoded_password):
            raise ValueError("Configure ADMIN_USERNAME and ADMIN_PASSWORD_HASH (generate with CLI)")
        self.db,self.username,self.encoded=db,username,encoded_password

    def login(self,username,password):
        now=int(time.time())
        with self.db.transaction(write=True) as c:
            self.db.execute(c,"UPDATE hh_py_login_guard SET attempts=CASE WHEN window_start<? THEN 0 ELSE attempts END,window_start=CASE WHEN window_start<? THEN ? ELSE window_start END WHERE id=1",(now-300,now-300,now))
            guard=self.db.one(c,"SELECT attempts FROM hh_py_login_guard WHERE id=1")
            if guard["attempts"]>=12: return None
            self.db.execute(c,"UPDATE hh_py_login_guard SET attempts=attempts+1 WHERE id=1")
        correct=verify_password(password,self.encoded)
        if not correct or not hmac.compare_digest(username.encode(), self.username.encode()): return None
        token,csrf=secrets.token_urlsafe(32),secrets.token_urlsafe(32)
        with self.db.transaction(write=True) as c:
            self.db.execute(c,"DELETE FROM hh_py_sessions WHERE expires<=?",(now,))
            self.db.execute(c,"INSERT INTO hh_py_sessions VALUES (?,?,?)",(digest_token(token),csrf,now+8*3600))
            self.db.execute(c,"UPDATE hh_py_login_guard SET attempts=0 WHERE id=1")
        return token

    def session(self, token):
        if not token or len(token)>100: return None
        with self.db.transaction() as c:
            return self.db.one(c,"SELECT csrf,expires FROM hh_py_sessions WHERE token_hash=? AND expires>?",(digest_token(token),int(time.time())))

    def logout(self,token):
        with self.db.transaction(write=True) as c:
            self.db.execute(c,"DELETE FROM hh_py_sessions WHERE token_hash=?",(digest_token(token),))
