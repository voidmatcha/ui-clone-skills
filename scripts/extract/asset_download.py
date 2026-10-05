#!/usr/bin/env python3
# mypy: ignore-errors
# ruff: noqa: E402, F401, F541, I001, UP038
"""Download captured and runtime-required media into an implementation tree."""

import json
import hashlib
import os
import sys
import tempfile
import shutil
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse, unquote, urljoin

from _resource_mirror import SsrfBlocked, download_url_to_path, validate_resource_url

ref_dir = Path(sys.argv[1])
impl_public = Path(sys.argv[2])
log_path = Path(sys.argv[3])
vis_img_path = ref_dir / "visible-images.json"
required_media_path = ref_dir / "required-media.json"

data = []
if vis_img_path.exists():
    try:
        data = json.loads(vis_img_path.read_text())
    except (OSError, json.JSONDecodeError) as e:
        print(f"ERROR: cannot read {vis_img_path}: {e}", file=sys.stderr)
        sys.exit(2)

# visible-images.json can be either a list of {src} dicts or a wrapped object
if isinstance(data, dict):
    items = data.get("images", []) or data.get("items", []) or []
elif isinstance(data, list):
    items = data
else:
    items = []


def _add_required_media_items() -> None:
    """Promote required runtime media (Lottie/video/SVG) into the download set.

    required-media.json is produced from bundle/runtime analysis, so those files
    may never appear as visible DOM images. If we only mirror visible images, a
    clone can build while its animation/runtime proof fails because the JSON or
    video assets were never transferred to public/.
    """
    if not required_media_path.exists():
        return
    try:
        payload = json.loads(required_media_path.read_text())
    except (OSError, json.JSONDecodeError) as e:
        print(f"ERROR: cannot read {required_media_path}: {e}", file=sys.stderr)
        sys.exit(2)
    if not isinstance(payload, dict):
        return

    def add(bucket: str, keys: tuple[str, ...], media_kind: str) -> None:
        entries = payload.get(bucket) or []
        if not isinstance(entries, list):
            return
        for entry in entries:
            if isinstance(entry, str):
                src = entry
            elif isinstance(entry, dict):
                src = ""
                for key in keys:
                    value = entry.get(key)
                    if isinstance(value, str) and value:
                        src = value
                        break
            else:
                src = ""
            if src:
                item = {"src": src, "mediaKind": media_kind, "requiredMedia": True}
                if media_kind == "video":
                    video_name = Path(unquote(urlparse(src).path)).name
                    if video_name:
                        item["destPath"] = f"videos/{video_name}"
                items.append(item)

    add("videos", ("src", "url", "path", "poster"), "video")
    add("lottie", ("path", "src", "url"), "lottie")
    add("svgs", ("src", "url", "path"), "svg")


_add_required_media_items()


def _safe_dest_path(value: object) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        return None
    dest_path = Path(value.strip())
    if dest_path.is_absolute() or any(part in ("", ".", "..") for part in dest_path.parts):
        return None
    return dest_path


def _dest_under_public(raw_path: str) -> Path | None:
    rel_path = Path(raw_path)
    if rel_path.is_absolute() or any(part in ("", ".", "..") for part in rel_path.parts):
        return None
    dest = impl_public / rel_path
    public_root = impl_public.resolve(strict=False)
    try:
        dest.resolve(strict=False).relative_to(public_root)
    except ValueError:
        return None
    return dest


def _display_dest(dest: Path) -> str:
    try:
        return str(dest.relative_to(impl_public.parent))
    except ValueError:
        return str(dest)


def _add_vimeo_oembed_thumbnails() -> None:
    """Mirror Vimeo oEmbed thumbnails for localized <video poster=...> output."""
    for path in sorted((ref_dir / "resources" / "vimeo.com" / "api").glob("oembed-*.json")):
        try:
            payload = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        thumbnail_url = payload.get("thumbnail_url")
        video_id = payload.get("video_id")
        video_id_text = str(video_id) if isinstance(video_id, (int, str)) else ""
        if (
            isinstance(thumbnail_url, str)
            and thumbnail_url.startswith(("http://", "https://", "//"))
            and video_id_text.isdigit()
        ):
            items.append({
                "src": thumbnail_url,
                "mediaKind": "video-poster",
                "requiredMedia": True,
                "source": "vimeo-oembed",
                "destPath": f"videos/vimeo-{video_id_text}.jpg",
            })


_add_vimeo_oembed_thumbnails()

# Harvest image URLs from the captured DOM (structure.json / dom-scaffold.json).
# visible-images.json only records images that were in-viewport at capture time;
# lazy-loaded / off-screen images (e.g. one observed site's intro/ section) appear in the
# DOM but not there, so without this they never download and 404 in the clone.
import re as _re
# Match absolute (https://…) and root-relative (/cdn-cgi/…, /images/…) image
# URLs. The observed site stores DOM srcs as root-relative cdn-cgi paths; those are
# resolved against the site origin in the download loop below.
_ASSET_URL_RE = _re.compile(
    r"(?:https?://[^\"'\s)]+|/[^\"'\s)]+)\.(?:webp|png|jpe?g|avif|gif|svg|mp4|webm|mov|m4v|json|lottie)\b",
    _re.IGNORECASE,
)
_VIMEO_PROGRESSIVE_RE = _re.compile(
    r"https?://player\.vimeo\.com/progressive_redirect/playback/(?P<video_id>\d+)/[^\"'\s)]+\.mp4(?:\?[^\"'\s)]*)?",
    _re.IGNORECASE,
)


def _decode_captured_url(value: str) -> str:
    decoded = value.replace("\\/", "/")
    decoded = _re.sub(r"\\+u0026", "&", decoded)
    return decoded.rstrip("\\")


def _is_vimeo_progressive_url(value: str) -> bool:
    return "player.vimeo.com/progressive_redirect/playback/" in _decode_captured_url(value)


def _add_vimeo_progressive_videos(text: str) -> None:
    for match in _VIMEO_PROGRESSIVE_RE.finditer(_decode_captured_url(text)):
        video_id = match.group("video_id")
        items.append({
            "src": match.group(0).rstrip("\\"),
            "mediaKind": "video",
            "requiredMedia": True,
            "source": "vimeo-progressive",
            "destPath": f"videos/vimeo-{video_id}.mp4",
        })


for _src_name in ("structure.json", "dom-scaffold.json"):
    _p = ref_dir / _src_name
    if not _p.exists():
        continue
    try:
        _text = _p.read_text()
    except OSError:
        continue
    _add_vimeo_progressive_videos(_text)
    for _u in _ASSET_URL_RE.findall(_text):
        if _is_vimeo_progressive_url(_u):
            continue
        items.append({"src": _u})

attempts = []
succeeded = 0
failed = 0
observed_image_failed = False
skipped = 0
unique_urls = set()

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
DEFAULT_ACCEPT = (
    "image/avif,image/webp,image/apng,image/svg+xml,image/*,application/json,video/*,*/*;q=0.8"
)
JPEG_ACCEPT = "image/jpeg,image/*;q=0.9,*/*;q=0.8"
MAX_VIDEO_BYTES = 250 * 1024 * 1024
MAX_IMAGE_BYTES = 25 * 1024 * 1024
RASTER_TYPES = {
    "image/avif",
    "image/webp",
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/bmp",
    "image/tiff",
    "image/x-icon",
    "image/vnd.microsoft.icon",
}
NON_RASTER_SUFFIXES = {
    ".svg",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".eot",
    ".css",
    ".js",
    ".mjs",
    ".json",
    ".lottie",
    ".mp4",
    ".webm",
    ".mov",
    ".m4v",
}
evidence_path = ref_dir / "image-response-evidence.json"
image_evidence = []
image_evidence_error = ""
if evidence_path.exists():
    try:
        evidence_payload = json.loads(evidence_path.read_text())
        if not isinstance(evidence_payload, dict) or not isinstance(
            evidence_payload.get("images"), list
        ):
            raise ValueError("expected images list")
        image_evidence = evidence_payload["images"]
        if any(
            not isinstance(row, dict) or not isinstance(row.get("url"), str)
            for row in image_evidence
        ):
            raise ValueError("invalid image evidence entry")
    except (OSError, ValueError) as error:
        image_evidence_error = str(error)


def observed_image(url: str, item: object, dest: Path) -> dict | None:
    """Use exact-URL raster evidence only, without forwarding private headers."""
    if (
        dest.suffix.lower() in NON_RASTER_SUFFIXES
        or Path(urlparse(url).path).suffix.lower() in NON_RASTER_SUFFIXES
    ):
        return None
    if isinstance(item, dict) and item.get("mediaKind") in {"video", "lottie", "svg"}:
        return None
    if image_evidence_error:
        raise ValueError(f"invalid-image-evidence: {image_evidence_error}")
    rows = [row for row in image_evidence if row["url"] == url]
    if not rows:
        return None
    if len(rows) != 1:
        raise ValueError("duplicate-image-evidence")
    row = rows[0]
    if row.get("resourceType") != "image":
        if row.get("resourceType") in {"script", "stylesheet", "font", "media", "fetch", "xhr"}:
            return None
        raise ValueError("invalid-image-resource-type")
    response = row.get("response")
    if not isinstance(response, dict) or not isinstance(response.get("contentType"), str):
        raise ValueError("missing-image-response-type")
    content_type = response["contentType"].split(";", 1)[0].strip().lower()
    if content_type not in RASTER_TYPES:
        if (
            content_type == "image/svg+xml"
            or content_type.startswith(("font/", "video/"))
            or content_type
            in {"text/css", "application/javascript", "text/javascript", "application/json"}
        ):
            return None
        raise ValueError("invalid-raster-response-type")
    request = row.get("request")
    if not isinstance(request, dict):
        raise ValueError("missing-image-request")
    headers = {}
    for field, header in (("accept", "Accept"), ("userAgent", "User-Agent")):
        value = request.get(field)
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > 8192
            or any(ord(char) < 32 or ord(char) == 127 for char in value)
        ):
            raise ValueError(f"invalid-image-{field}")
        headers[header] = value
    vary = response.get("vary", "")
    if not isinstance(vary, str):
        raise ValueError("invalid-image-vary")
    expected_hash = row.get("sha256")
    if expected_hash is not None and (
        not isinstance(expected_hash, str) or not _re.fullmatch(r"[0-9a-fA-F]{64}", expected_hash)
    ):
        raise ValueError("invalid-image-sha256")
    result = {
        "headers": headers,
        "contentType": content_type,
        "vary": vary,
        "sha256": expected_hash.lower() if expected_hash else None,
    }
    validate_resource_url(url)
    if "bodyFile" in row:
        path = _safe_dest_path(row["bodyFile"])
        if path is None or not expected_hash:
            raise ValueError("invalid-image-body-reference")
        body_path = ref_dir / path
        try:
            body_path.resolve(strict=True).relative_to(ref_dir.resolve(strict=True))
        except (OSError, ValueError) as error:
            raise ValueError("unsafe-image-body-path") from error
        if not body_path.is_file() or not 0 < body_path.stat().st_size <= MAX_IMAGE_BYTES:
            raise ValueError("invalid-image-body-size")
        with body_path.open("rb") as handle:
            body = handle.read(MAX_IMAGE_BYTES + 1)
        if not 0 < len(body) <= MAX_IMAGE_BYTES:
            raise ValueError("invalid-image-body-size")
        if hashlib.sha256(body).hexdigest() != result["sha256"]:
            raise ValueError("image-body-hash-mismatch")
        result["body"] = body
    return result


def read_referrer_url() -> str:
    """Best-effort source page URL used for hotlink-protected image hosts."""
    for filename in ("head.json", "extracted.json", "canvas-webgl-detection.json"):
        path = ref_dir / filename
        if not path.exists():
            continue
        try:
            payload = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        candidates = [
            payload.get("url"),
            payload.get("sourceUrl"),
            payload.get("targetUrl"),
        ]
        metadata = payload.get("metadata")
        if isinstance(metadata, dict):
            candidates.extend([
                metadata.get("url"),
                metadata.get("sourceUrl"),
                metadata.get("targetUrl"),
            ])
        for value in candidates:
            if isinstance(value, str) and value.startswith(("http://", "https://")):
                return value
    return ""


referrer_url = read_referrer_url()


def _candidate(item: object) -> tuple[str, Path | None] | None:
    if isinstance(item, dict):
        url = item.get("src") or item.get("url") or ""
        custom_dest = _safe_dest_path(item.get("destPath"))
    elif isinstance(item, str):
        url = item
        custom_dest = None
    else:
        return None
    if not isinstance(url, str):
        return None
    # Resolve root-relative DOM srcs (/cdn-cgi/…, /images/…) against the origin.
    if url.startswith("/") and not url.startswith("//") and referrer_url:
        url = urljoin(referrer_url, url)
    if not url or not url.startswith(("http://", "https://", "//")):
        return None
    if url.startswith("//"):
        url = "https:" + url
    return url, custom_dest


def _default_path(url: str) -> str:
    parsed = urlparse(url)
    raw_path = unquote(parsed.path)
    if "/cdn-cgi/image/" in raw_path:
        idx = raw_path.index("/cdn-cgi/image/") + len("/cdn-cgi/image/")
        slash = raw_path.find("/", idx)
        raw_path = raw_path[slash:] if slash >= 0 else raw_path
    return raw_path.lstrip("/") or parsed.netloc.replace(":", "_") + "/root"


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _mapping_receipt(row: dict, *, verify: bool) -> dict | None:
    url, local_path = row.get("url"), row.get("localPath")
    if not isinstance(url, str) or not isinstance(local_path, str) or not local_path.startswith("/"):
        return None
    dest = _dest_under_public(local_path[1:])
    if dest is None:
        return None
    try:
        size = dest.stat().st_size
        if not dest.is_file() or not 0 < size <= MAX_VIDEO_BYTES:
            return None
        digest = _file_hash(dest)
    except OSError:
        return None
    if verify and (row.get("bytes") != size or row.get("sha256") != digest):
        return None
    return {"url": url, "localPath": local_path, "bytes": size, "sha256": digest}


def _variant_path(url: str, raw_path: str) -> str:
    path = Path(raw_path)
    digest = hashlib.sha256(url.encode()).hexdigest()[:16]
    return str(path.with_name(f"{path.stem}-{digest}{path.suffix}"))


candidates = [candidate for item in items if (candidate := _candidate(item)) is not None]
# Include the last run so incremental captures cannot reuse a different query
# response already downloaded to the legacy query-stripped destination.
previous_urls = []
previous_log = {}
try:
    previous_log = json.loads(log_path.read_text())
    if isinstance(previous_log, dict):
        saved_urls = previous_log.get("defaultAssetUrls", [])
        previous_urls = [url for url in saved_urls if isinstance(url, str)] if isinstance(saved_urls, list) else []
        previous_urls.extend([
            row["url"] for row in previous_log.get("attempts", [])
            if isinstance(row, dict) and isinstance(row.get("url"), str)
            and row.get("status") in {"ok", "skipped-exists"}
            and row.get("dest") == _display_dest(impl_public / _default_path(row["url"]))
        ])
except (OSError, ValueError, TypeError):
    pass
query_variants: dict[str, set[str]] = {}
for url, custom_dest in [*candidates, *((url, None) for url in previous_urls)]:
    if custom_dest is None:
        parsed = urlparse(url)
        # Path-only CDN resize variants retain their historical layout. Query
        # endpoint variants need separate files because their bodies can differ.
        key = _default_path(url)
        query_variants.setdefault(key, set()).add(url if parsed.query else "")

prior_receipts = previous_log.get("assetMappingReceipts", []) if isinstance(previous_log, dict) else []
if isinstance(previous_log, dict) and "assetMappingReceipts" not in previous_log:
    prior_receipts = []
    legacy_attempts = previous_log.get("attempts", [])
    for row in legacy_attempts if isinstance(legacy_attempts, list) else []:
        if not isinstance(row, dict) or row.get("status") not in {"ok", "skipped-exists"}:
            continue
        try:
            local_path = "/" + Path(row["dest"]).relative_to(impl_public.name).as_posix()
        except (KeyError, TypeError, ValueError):
            continue
        prior_receipts.append({**row, "localPath": local_path})
if not isinstance(prior_receipts, list):
    prior_receipts = []
replace_query_paths = {
    _default_path(url) for url in previous_urls if urlparse(url).query
    and "" in query_variants.get(_default_path(url), set())
}
replace_query_paths.difference_update(
    _default_path(row["url"]) for row in prior_receipts
    if isinstance(row, dict) and isinstance(row.get("url"), str)
    and not urlparse(row["url"]).query
    and row.get("localPath") == "/" + _default_path(row["url"])
    and _mapping_receipt(row, verify=True)
)
# A legacy single-query response occupies the plain path. Preserve its bytes
# under its new variant name before fetching the newly observed plain URL.
for row in prior_receipts:
    if not isinstance(row, dict) or not isinstance(row.get("url"), str):
        continue
    url = row["url"]
    raw_path = _default_path(url)
    if urlparse(url).query and raw_path in replace_query_paths and row.get("localPath") == "/" + raw_path:
        verified = _mapping_receipt(row, verify=True)
        variant = _dest_under_public(_variant_path(url, raw_path))
        original = _dest_under_public(raw_path)
        if verified and variant is not None and original is not None:
            try:
                variant.parent.mkdir(parents=True, exist_ok=True)
                if not variant.exists():
                    with original.open("rb") as source, variant.open("xb") as target:
                        shutil.copyfileobj(source, target)
                migrated = {**row, "localPath": "/" + _variant_path(url, raw_path)}
                if _mapping_receipt(migrated, verify=True):
                    row.update(migrated)
            except OSError:
                pass

for item in items:
    candidate = _candidate(item)
    if candidate is None:
        continue
    url, custom_dest = candidate
    unique_key = f"{url}\n{custom_dest.as_posix() if custom_dest else ''}"
    if unique_key in unique_urls:
        continue
    unique_urls.add(unique_key)

    parsed = urlparse(url)
    # Path component → local file under impl/public/, stripped of /cdn-cgi/image/ prefix
    if custom_dest:
        raw_path = custom_dest.as_posix()
    else:
        raw_path = _default_path(url)
        key = raw_path
        if parsed.query and len(query_variants[key]) > 1:
            raw_path = _variant_path(url, raw_path)
    dest = _dest_under_public(raw_path)
    if dest is None:
        try:
            observed_image_failed |= observed_image(url, item, Path(raw_path)) is not None
        except (OSError, URLError, ValueError):
            observed_image_failed = True
        attempts.append({"url": url, "status": "blocked", "reason": "unsafe-destination"})
        failed += 1
        continue
    dest.parent.mkdir(parents=True, exist_ok=True)

    try:
        observed = observed_image(url, item, dest)
    except (OSError, URLError, ValueError) as error:
        observed_image_failed = True
        attempts.append({"url": url, "dest": _display_dest(dest), "status": "blocked",
                         "reason": "ssrf-blocked" if isinstance(error, SsrfBlocked) else "invalid-image-evidence",
                         "error": error.reason if isinstance(error, SsrfBlocked) else str(error)[:200]})
        failed += 1
        continue

    replace_query = custom_dest is None and not parsed.query and raw_path in replace_query_paths
    if dest.exists() and dest.stat().st_size > 0 and not replace_query:
        if observed:
            digest = hashlib.sha256(dest.read_bytes()).hexdigest() if dest.stat().st_size <= MAX_IMAGE_BYTES else ""
            if not observed["sha256"] or digest != observed["sha256"]:
                observed_image_failed = True
                attempts.append({"url": url, "dest": _display_dest(dest), "status": "blocked",
                                 "reason": "stale-image-destination", "sha256": digest})
                failed += 1
                continue
            attempts.append({"url": url, "dest": _display_dest(dest), "status": "skipped-exists",
                             "bytes": dest.stat().st_size, "sha256": digest,
                             "contentType": observed["contentType"], "vary": observed["vary"],
                             "provenance": "observed-image-existing-verified"})
            skipped += 1
            continue
        attempts.append({"url": url, "dest": _display_dest(dest),
                         "status": "skipped-exists", "bytes": dest.stat().st_size})
        skipped += 1
        continue

    try:
        receipt = {}
        if observed and "body" in observed:
            # No redirect is followed on this path. Validate the source URL above,
            # and preserve the same body-size limit before copying verified bytes.
            temp_name = None
            try:
                with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as handle:
                    temp_name = Path(handle.name)
                    handle.write(observed["body"])
                temp_name.replace(dest)
            finally:
                if temp_name is not None:
                    temp_name.unlink(missing_ok=True)
            attempts.append({"url": url, "dest": _display_dest(dest), "status": "ok",
                             "via": "verified-captured-body", "bytes": len(observed["body"]),
                             "contentType": observed["contentType"], "vary": observed["vary"],
                             "sha256": observed["sha256"], "provenance": "observed-image-body"})
            succeeded += 1
            continue
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": JPEG_ACCEPT if dest.suffix.lower() in (".jpg", ".jpeg") else DEFAULT_ACCEPT,
        }
        if observed:
            headers.update(observed["headers"])
        if referrer_url:
            headers.update({
                "Referer": referrer_url,
                "Sec-Fetch-Dest": "image",
                "Sec-Fetch-Mode": "no-cors",
                "Sec-Fetch-Site": "cross-site",
            })
        http_status, bytes_written = download_url_to_path(
            url,
            dest,
            headers=headers,
            receipt=receipt,
            timeout=30.0,
            max_bytes=(
                MAX_VIDEO_BYTES
                if dest.suffix.lower() in {".mp4", ".webm", ".mov", ".m4v"}
                else 25 * 1024 * 1024
            ),
        )
        if observed:
            if receipt["contentType"].split(";", 1)[0].strip().lower() != observed["contentType"]:
                raise ValueError("image-response-type-mismatch")
            if observed["sha256"] and receipt["sha256"] != observed["sha256"]:
                raise ValueError("image-response-hash-mismatch")
        receipt["provenance"] = "observed-image-header-replay" if observed else "legacy-http-download"
        attempts.append({"url": url, "dest": _display_dest(dest),
                         "status": "ok", "httpCode": str(http_status),
                         "via": "guarded-urlopen", "bytes": bytes_written, **receipt})
        succeeded += 1
    except SsrfBlocked as e:
        observed_image_failed |= observed is not None
        attempts.append({"url": url, "dest": _display_dest(dest),
                         "status": "blocked", "reason": "ssrf-blocked", "error": e.reason})
        failed += 1
        if dest.exists():
            dest.unlink()
    except HTTPError as e:
        observed_image_failed |= observed is not None
        attempts.append({"url": url, "dest": _display_dest(dest),
                         "status": "failed", "httpCode": str(e.code), "error": str(e)[:200]})
        failed += 1
        if dest.exists():
            dest.unlink()
    except (OSError, URLError, TimeoutError, ValueError) as e:
        observed_image_failed |= observed is not None
        attempts.append({"url": url, "dest": _display_dest(dest),
                         "status": "failed", "error": str(e)[:200]})
        failed += 1
        if dest.exists():
            dest.unlink()

total = len(attempts)
# Existing files count as success after query variants have distinct destinations.
success_rate = ((succeeded + skipped) / total * 100) if total else 0.0


def _raster_suffix(path: Path) -> str:
    """Identify extensionless optimizer images so static servers send image MIME."""
    try:
        with path.open("rb") as handle:
            header = handle.read(16)
    except OSError:
        return ""
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if header.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return ".webp"
    if header[4:12] in (b"ftypavif", b"ftypavis"):
        return ".avif"
    return ""


mapping_receipts = []
for row in attempts:
    if row["status"] in {"ok", "skipped-exists"}:
        source_path = impl_public.parent / row["dest"]
        if source_path.suffix == "" and source_path.is_file():
            suffix = _raster_suffix(source_path)
            if suffix:
                alias = source_path.with_name(source_path.name + suffix)
                if not alias.exists() or _file_hash(alias) != _file_hash(source_path):
                    shutil.copyfile(source_path, alias)
                row["servedDest"] = _display_dest(alias)
                served_path = alias
            else:
                served_path = source_path
        else:
            served_path = source_path
        receipt = _mapping_receipt({
            "url": row["url"],
            "localPath": "/" + served_path.relative_to(impl_public).as_posix(),
        }, verify=False)
        if receipt:
            mapping_receipts.append(receipt)
current_urls = {row["url"] for row in attempts}
if isinstance(prior_receipts, list):
    for row in prior_receipts:
        if isinstance(row, dict) and row.get("url") not in current_urls:
            receipt = _mapping_receipt(row, verify=True)
            if receipt:
                mapping_receipts.append(receipt)

log = {
    "schemaVersion": 1,
    "totalAttempted": total,
    "succeeded": succeeded,
    "failed": failed,
    "skippedExisting": skipped,
    "successRate": round(success_rate, 1),
    "attempts": attempts,
    "assetMappings": [
        {"url": row["url"], "localPath": row["localPath"]} for row in mapping_receipts
    ],
    "assetMappingReceipts": mapping_receipts,
    "defaultAssetUrls": sorted({*previous_urls, *(url for url, dest in candidates if dest is None)}),
}
log_path.write_text(json.dumps(log, indent=2) + "\n")
print(f"✓ asset-download: {succeeded} ok / {failed} failed / {skipped} skipped (existing) — {success_rate:.0f}% success rate")
print(f"  log → {log_path}")
print(f"  files → {impl_public}")
if failed and not succeeded:
    print(f"  ⚠ all attempts failed — check network, paid-CDN, or 4xx/5xx in download-log.json")
elif success_rate < 80 and total >= 5:
    print(f"  ⚠ low success rate ({success_rate:.0f}%) — substitution may be justified for failed entries")
if observed_image_failed:
    sys.exit(2)
