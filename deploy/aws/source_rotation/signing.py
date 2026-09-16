"""Short-lived AWS SigV4 envelopes. General AWS credentials never leave the controller."""
import base64
from datetime import datetime, timezone
import hashlib
import hmac
import json

from .contract import require


def sign(credentials, region, action, body, *, now=None):
    require(action in {"GetInstancePortStates", "PutInstancePublicPorts"}, "Operation is not supported")
    now = now or datetime.now(timezone.utc)
    timestamp = now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    day = timestamp[:8]
    host = f"lightsail.{region}.amazonaws.com"
    payload = json.dumps(body, separators=(",", ":"), sort_keys=True).encode()
    headers = {
        "content-type": "application/x-amz-json-1.1", "host": host,
        "x-amz-date": timestamp, "x-amz-target": "Lightsail_20161128." + action,
    }
    if credentials.get("SessionToken"):
        headers["x-amz-security-token"] = credentials["SessionToken"]
    names = ";".join(sorted(headers))
    canonical_headers = "".join(key + ":" + headers[key] + "\n" for key in sorted(headers))
    canonical_request = "\n".join([
        "POST", "/", "", canonical_headers, names, hashlib.sha256(payload).hexdigest(),
    ])
    scope = f"{day}/{region}/lightsail/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", timestamp, scope,
                         hashlib.sha256(canonical_request.encode()).hexdigest()])
    key = ("AWS4" + credentials["SecretAccessKey"]).encode()
    for value in (day, region, "lightsail", "aws4_request"):
        key = hmac.new(key, value.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    headers["authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={credentials['AccessKeyId']}/{scope}, "
        f"SignedHeaders={names}, Signature={signature}"
    )
    return {"url": "https://" + host + "/", "headers": headers,
            "body": base64.b64encode(payload).decode()}


def bundle(credentials, target, final, *, opening=None, conservative=None, now=None):
    now = now or datetime.now(timezone.utc)
    body = {"instanceName": target["instance"]}
    result = {
        "issued_at": now.timestamp(),
        "read": sign(credentials, target["region"], "GetInstancePortStates", body, now=now),
        "restore": sign(credentials, target["region"], "PutInstancePublicPorts",
                        {**body, "portInfos": final}, now=now),
        "retain": sign(credentials, target["region"], "PutInstancePublicPorts",
                       {**body, "portInfos": conservative if conservative is not None else final}, now=now),
    }
    if opening is not None:
        result["open"] = sign(credentials, target["region"], "PutInstancePublicPorts",
                             {**body, "portInfos": opening}, now=now)
    return result
