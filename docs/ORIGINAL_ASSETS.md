# PR-20.4 — Authorized original files

Opt-in extension of the existing Capture and Reference Kit, not a second crawler. The old asset inventory and social-icon policy are unchanged. Use only reference pages and resources you are permitted to reproduce.

## Configuration

Create a new project with reviewed grants from a trusted rights-holder/source package. Determine the exact MIME and SHA-256 locally (macOS: shasum -a 256 /path/to/file). Review bytes and rights before granting; do not obtain files by bypassing access controls. This stage intentionally does not discover hashes of unapproved resources or grant rights automatically.

Example fragment (placeholder URL and digest; replace with actual reviewed values):

~~~json
{
  "assets": {
    "enabled": true,
    "original_files": {
      "enabled": true,
      "approvals": [
        {
          "source": "https://example.com/static/site.css",
          "sha256": "0000000000000000000000000000000000000000000000000000000000000000",
          "mime": "text/css",
          "license": "user-authorized",
          "attribution": "Reviewed by rights holder",
          "reviewed_public_bytes": true,
          "routes": ["/"],
          "dependencies": ["https://example.com/static/logo.png"]
        }
      ]
    }
  }
}
~~~

Each dependency needs its own grant to be included. Allowed licenses: CC0-1.0, CC-BY-4.0, user-authorized. Grants are user declarations, not independent legal verification. Only explicit seed routes within the capture limit; source URLs must be exact, query/fragment-free public HTTP(S) resource URLs on default ports. No credential URLs. Other source sites/CDNs are allowed only when individually reviewed and already loaded under the existing public network guard. Do not put secrets or personal information in paths, grants or attribution.

## Capture and file policy

Observe existing requestfinished events in baseline, device, interaction, timeline and consent lifecycle pages. Require approved main-frame GET request and exact route, nonredirected HTTP 200, matching MIME, positive bounded Content-Length and identity encoding. Deny cookie/authorization/range-bearing requests and private/no-store/Set-Cookie responses. No new network calls, query URL resolution, authenticated fetches, direct file downloads, source archives or storage state. This conservative policy may omit common public files served after cookies or with gzip/brotli/chunked or range transport. No fallback fetch.

Supported MIME families: PNG/JPEG/WebP/GIF/AVIF, restricted geometric SVG, WOFF/WOFF2/TTF/OTF, CSS, JavaScript, MP4/WebM, MP3/Ogg and PDF. All require exact reviewed digest and conservative format screening. Complex/active SVG, raster metadata and some suspicious text/document signatures are rejected, not sanitized into a substitute. Fonts/media/PDF signature checks and text heuristics are not a full security scanner; inspect approved bytes outside the Studio and never automatically execute or render untrusted originals. No inline SVG/data/blob extraction here; legacy social extraction remains separate.

Budgets: 256 approved sources/files, 16 MiB per response, 128 MiB unique bytes per run, 512 reads and 256 MiB cumulative declared read bytes, 16 distinct observations per source. Browser response.body() is non-streaming; declared length is checked before read and actual size afterward, not a hard transport memory fence. Exact URL responses can differ across contexts; verified_on records successful byte checks separately from observed_on. Dedupe by digest inside general original store, not legacy social assets. Additional observation issues make the capture partial. Existing selected Kit aggregate 2 GiB cap is unchanged.

## Manifest and dependencies

design/reference/original-assets.json: registry-hashed report containing approved source URL, expected and captured SHA-256, MIME, byte count, local path, license/attribution, allowed routes, observed/verified route and viewport/capture scope, status and issue codes. Omitted approved resources have no file reference. Unapproved requests are counted by resource type without their raw URL; existing asset-manifest.json remains a bounded separate inventory of known source references (not a complete omission catalog). Declared dependency links plus literal CSS url()/@import hints resolve only to approved sources. Unsupported/unapproved literal references counted, not persisted. Dynamic imports, JS/runtime edges, exact UI-step usage, complete transitive graph and inline dependencies remain unverified.

Original bytes in design/reference/assets/original/<sha256>.<ext> are unchanged. ZIP export checks registry report hash, exact safe path, size, digest, format, current source grants and total bytes; reads bytes again at packaging. Cached pipeline ZIP downloads check current grants and the existing archive checksum. Revocation does not remove copies already downloaded. Missing/changed grant blocks export, not silent substitution. A new configuration/capture is needed to collect previously omitted files; general approval-edit GUI is not implemented at this stage.

## Verification

Run python -m pytest tests/test_original_assets.py -v and full regression. New tests cover schema scope, missing grants, credentials/range/private responses, type and digest mismatch, dedupe, verified scopes, dependencies, ZIP tamper and current grant check. Real browser and cached API route regression and authorized live acceptance remain pending; no results claimed. Check downloaded ZIP entry sizes/SHA-256 against reference-kit.json, compare original byte hashes with the reviewed source files, confirm older Kit export, record missing dependencies and review rights before passing to Codex.
