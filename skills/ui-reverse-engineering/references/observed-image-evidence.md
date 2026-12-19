# Observed image response evidence

Use only when preserving browser-negotiated raster images with the asset
downloader. Put `image-response-evidence.json` in the reference directory:

```json
{
  "images": [
    {
      "url": "https://cdn.example.org/image.webp?auto=format",
      "resourceType": "image",
      "request": {
        "accept": "image/avif,image/webp,image/*,*/*;q=0.8",
        "userAgent": "<observed browser user agent>"
      },
      "response": {
        "contentType": "image/avif",
        "vary": "Accept, User-Agent"
      },
      "bodyFile": "image-bodies/verified.avif",
      "sha256": "<64 hexadecimal characters>"
    }
  ]
}
```

Require the exact URL including queries and the observed request/response
fields. `vary` is optional. `bodyFile` must stay inside the reference directory
and requires a matching checksum. Omit `bodyFile` for guarded HTTP replay of
only `Accept` and `User-Agent`; the response type and any supplied checksum must
match. Do not include cookies or authorization.

The artifact modifies only existing discovered raster-image candidates; it
does not discover additional assets or change script/font/SVG requests.
Invalid evidence or an existing destination with unverified bytes returns
exit 2 after writing the complete download log. Preserve and resolve the
evidence instead of treating it as a successful legacy download. Captured
bodies remain subject to source-URL safety, path containment and size limits.
