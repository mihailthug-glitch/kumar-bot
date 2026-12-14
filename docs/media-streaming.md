# Streaming video and automatic thumbnails

- Feed video objects may include `thumbnail_id`, referencing a separately uploaded JPEG owned by the same account.
- The authenticated media download route permits access to a thumbnail only when a live feed post references it.
- Downloads use aiohttp `FileResponse`, which supports HTTP byte ranges. Media3 can request only the needed ranges for startup and seeking instead of downloading the entire video before playback.
- The Android client generates a 640 px wide JPEG frame locally with `MediaMetadataRetriever`, uploads it beside the video, and displays it while the player buffers.
- Older media records without thumbnails continue to render; legacy video still uses the local-cache fallback.

The API still enforces the 30 MiB per-file and 500 MiB per-account limits. Range streaming reduces transfer time and client storage pressure, but the original video remains stored on the server.
