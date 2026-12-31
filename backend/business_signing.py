"""Server-only versioned HMAC; no signing key reaches the browser."""
import hashlib
import hmac
import json
import re
from base64 import urlsafe_b64encode

def canonical(data):
    return json.dumps(data,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()

def parse_keys(value):
    keys={}
    for token in value.split(","):
        if not token:
            continue
        name,sep,key=token.partition(":")
        if not sep or not re.fullmatch(r"[A-Za-z0-9_-]{1,20}",name) or name in keys:
            raise ValueError("Invalid certificate key ID")
        raw=bytes.fromhex(key)
        if len(raw)!=32:
            raise ValueError("Certificate signing keys must be 32 bytes")
        keys[name]=raw
    return keys

def sign_certificate(data,key_id,keys):
    message=b"hexhive-certificate-v1\0"+key_id.encode()+b"\0"+canonical(data)
    return urlsafe_b64encode(hmac.new(keys[key_id],message,hashlib.sha256).digest()).decode().rstrip("=")

def verify_certificate(data,key_id,signature,keys):
    return key_id in keys and bool(re.fullmatch(r"[A-Za-z0-9_-]{43}",signature)) and hmac.compare_digest(sign_certificate(data,key_id,keys),signature)
