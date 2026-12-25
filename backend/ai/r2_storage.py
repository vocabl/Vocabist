"""Lightweight Cloudflare R2 S3-compatible client (AWS SigV4 over httpx).

Zero new runtime dependencies. Supports existence verification (HEAD),
checksum-tagged uploads (PUT), retries on transient 5xx/network errors,
and orphan cleanup (DELETE).
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Tuple
from urllib.parse import quote, urlparse

import httpx

log = logging.getLogger("vocabist.r2")

_RETRY_STATUSES = {429, 500, 502, 503, 504}


@dataclass(frozen=True)
class R2Config:
    endpoint: str
    bucket: str
    access_key_id: str
    secret_access_key: str
    public_base_url: str = ""
    region: str = "auto"


def load_config() -> Optional[R2Config]:
    endpoint = (os.environ.get("R2_ENDPOINT") or "").strip().rstrip("/")
    bucket = (os.environ.get("R2_BUCKET") or "").strip()
    ak = (os.environ.get("R2_ACCESS_KEY_ID") or "").strip()
    sk = (os.environ.get("R2_SECRET_ACCESS_KEY") or "").strip()
    pub = (os.environ.get("R2_PUBLIC_BASE_URL") or "").strip().rstrip("/")
    if not (endpoint and bucket and ak and sk):
        return None
    return R2Config(
        endpoint=endpoint,
        bucket=bucket,
        access_key_id=ak,
        secret_access_key=sk,
        public_base_url=pub,
    )


def is_configured() -> bool:
    return load_config() is not None


def object_key_for(key: str, fmt: str = "mp3", voice: str = "") -> str:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "_", (voice or "default")).strip("_") or "default"
    return f"tts/{slug}/{key}.{fmt}"


def public_url(object_key: str) -> Optional[str]:
    cfg = load_config()
    if not cfg or not cfg.public_base_url or not object_key:
        return None
    return f"{cfg.public_base_url}/{object_key.lstrip('/')}"


def _sign_headers(
    cfg: R2Config,
    method: str,
    object_key: str,
    payload: bytes = b"",
    extra_headers: Optional[dict] = None,
) -> Tuple[str, dict]:
    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")

    parsed = urlparse(cfg.endpoint)
    host = parsed.netloc
    base_path = parsed.path.rstrip("/")
    canonical_uri = f"{base_path}/{quote(cfg.bucket, safe='')}/{quote(object_key.lstrip('/'), safe='/')}"
    url = f"{parsed.scheme}://{host}{canonical_uri}"

    payload_hash = hashlib.sha256(payload).hexdigest()
    headers = {
        "host": host,
        "x-amz-date": amz_date,
        "x-amz-content-sha256": payload_hash,
    }
    if extra_headers:
        for k, v in extra_headers.items():
            headers[k.lower()] = str(v)

    signed_names = sorted(headers.keys())
    canonical_headers = "".join(f"{k}:{headers[k].strip()}\n" for k in signed_names)
    signed_headers = ";".join(signed_names)

    canonical_request = "\n".join([
        method.upper(),
        canonical_uri,
        "",
        canonical_headers,
        signed_headers,
        payload_hash,
    ])
    scope = f"{date_stamp}/{cfg.region}/s3/aws4_request"
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256",
        amz_date,
        scope,
        hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
    ])

    def _hmac(key: bytes, msg: str) -> bytes:
        return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()

    k_date = _hmac(f"AWS4{cfg.secret_access_key}".encode("utf-8"), date_stamp)
    k_region = _hmac(k_date, cfg.region)
    k_service = _hmac(k_region, "s3")
    k_signing = _hmac(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    headers["authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={cfg.access_key_id}/{scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    out = {k: v for k, v in headers.items() if k != "host"}
    return url, out


async def _request_with_retry(
    method: str,
    object_key: str,
    payload: bytes = b"",
    extra_headers: Optional[dict] = None,
    max_attempts: int = 3,
    timeout_s: float = 15.0,
) -> httpx.Response:
    cfg = load_config()
    if not cfg:
        raise RuntimeError("Cloudflare R2 is not configured")
    last_exc: Optional[Exception] = None
    for attempt in range(1, max_attempts + 1):
        url, hdrs = _sign_headers(cfg, method, object_key, payload, extra_headers)
        try:
            async with httpx.AsyncClient(timeout=timeout_s) as http:
                resp = await http.request(method, url, content=payload if payload else None, headers=hdrs)
            if resp.status_code not in _RETRY_STATUSES or attempt == max_attempts:
                return resp
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt == max_attempts:
                raise
        await asyncio.sleep(0.35 * attempt)
    raise last_exc or RuntimeError("R2 request failed")


async def head_object(object_key: str) -> Optional[dict]:
    resp = await _request_with_retry("HEAD", object_key)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return {
        "content_length": int(resp.headers.get("content-length") or 0),
        "etag": (resp.headers.get("etag") or "").strip('"'),
        "sha256": resp.headers.get("x-amz-meta-sha256"),
    }


async def put_object(
    object_key: str,
    data: bytes,
    content_type: str,
    sha256_hex: Optional[str] = None,
) -> str:
    digest = sha256_hex or hashlib.sha256(data).hexdigest()
    extra = {
        "content-type": content_type,
        "cache-control": "public, max-age=31536000, immutable",
        "x-amz-meta-sha256": digest,
    }
    resp = await _request_with_retry("PUT", object_key, payload=data, extra_headers=extra)
    resp.raise_for_status()
    return digest


async def get_object(object_key: str) -> Optional[bytes]:
    resp = await _request_with_retry("GET", object_key)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.content


async def delete_object(object_key: str) -> bool:
    try:
        resp = await _request_with_retry("DELETE", object_key, max_attempts=2)
        return resp.status_code in (200, 204, 404)
    except Exception as exc:
        log.warning("r2 orphan delete failed for %s: %s", object_key, type(exc).__name__)
        return False
