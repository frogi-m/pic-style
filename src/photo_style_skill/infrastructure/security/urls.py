from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import httpx

from photo_style_skill.config import Settings
from photo_style_skill.domain.enums import ErrorCode
from photo_style_skill.domain.errors import SkillError


def validate_remote_url(url: str, settings: Settings) -> None:
    if not settings.allow_remote_urls:
        raise SkillError(ErrorCode.ASSET_FETCH_DENIED, "Remote image URLs are disabled.")
    parts = urlsplit(url)
    if parts.scheme.lower() != "https" or not parts.hostname or parts.username or parts.password:
        raise SkillError(ErrorCode.ASSET_FETCH_DENIED, "The remote image URL is not allowed.")
    hostname = parts.hostname.rstrip(".").lower()
    if hostname not in settings.allowed_url_host_set:
        raise SkillError(ErrorCode.ASSET_FETCH_DENIED, "The remote image hostname is not allowed.")
    try:
        addresses = {
            str(entry[4][0]) for entry in socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
        }
    except socket.gaierror as exc:
        raise SkillError(
            ErrorCode.ASSET_FETCH_DENIED, "The remote image hostname cannot be resolved."
        ) from exc
    if not addresses or any(not _is_public_address(address) for address in addresses):
        raise SkillError(ErrorCode.ASSET_FETCH_DENIED, "The remote image address is not public.")


def download_remote_image(url: str, settings: Settings) -> tuple[bytes, str | None]:
    current = url
    with httpx.Client(timeout=settings.url_timeout_seconds, follow_redirects=False) as client:
        for redirect_count in range(settings.max_url_redirects + 1):
            validate_remote_url(current, settings)
            try:
                with client.stream(
                    "GET", current, headers={"Accept": "image/jpeg,image/png,image/webp"}
                ) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        if redirect_count >= settings.max_url_redirects:
                            raise SkillError(
                                ErrorCode.ASSET_FETCH_DENIED, "Too many image URL redirects."
                            )
                        location = response.headers.get("location")
                        if not location:
                            raise SkillError(
                                ErrorCode.ASSET_FETCH_DENIED, "The image redirect is invalid."
                            )
                        current = urljoin(current, location)
                        continue
                    response.raise_for_status()
                    content_length = response.headers.get("content-length")
                    if content_length and int(content_length) > settings.max_download_bytes:
                        raise SkillError(
                            ErrorCode.IMAGE_TOO_LARGE, "The remote image is larger than allowed."
                        )
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > settings.max_download_bytes:
                            raise SkillError(
                                ErrorCode.IMAGE_TOO_LARGE,
                                "The remote image is larger than allowed.",
                            )
                    return bytes(body), response.headers.get("content-type")
            except SkillError:
                raise
            except (httpx.HTTPError, ValueError) as exc:
                raise SkillError(
                    ErrorCode.ASSET_FETCH_DENIED,
                    "The remote image could not be fetched safely.",
                    retryable=isinstance(exc, httpx.TimeoutException),
                ) from exc
    raise SkillError(ErrorCode.ASSET_FETCH_DENIED, "The remote image could not be fetched safely.")


def _is_public_address(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value.split("%")[0])
    except ValueError:
        return False
    return bool(address.is_global)
