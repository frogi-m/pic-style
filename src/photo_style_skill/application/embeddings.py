from __future__ import annotations

import hashlib


def embedding_cache_key(
    *,
    tenant_id: str,
    image_sha256: str,
    preprocessing_version: str,
    encoder_version: str,
    adapter_revision: str,
) -> str:
    components = "\x1f".join(
        (tenant_id, image_sha256, preprocessing_version, encoder_version, adapter_revision)
    )
    return "style-embedding-v1:" + hashlib.sha256(components.encode()).hexdigest()
