# Video Track Uploads Research

Research for [issue #32](https://github.com/Seren-Hughes/modmixx-v2/issues/32) ("Research video track uploads"). All prices and limits were checked on official vendor pages on **2026-12-11** unless a different publication date is given. This document is research only; nothing here has been built.

## Executive Summary

**Recommendation: defer video uploads. Do not schedule build work unless video sharing becomes a stated need from users.**

Cost is not the blocker. At portfolio scale (100 to 1,000 short tracks) every credible option costs between $0 and about $30 per month, and Storage on its own is cheap everywhere. The blockers are fit and complexity:

1. **The player is audio-only by design.** The custom player (`static/js/player.js`) is built around Web Audio: a waveform decoded from the audio bytes and a spectrogram fed by an `AnalyserNode`. Hosted video players replace that component entirely, so the site's signature player features would not carry over to video tracks.
2. **There is no task queue.** The site has no Celery, RQ, or Redis (`requirements.txt`, `Procfile` has only `web` and `release`). Encoding is handled asynchronously by hosted providers and MediaConvert, but frame extraction for moderation would need new background processing.
3. **Video moderation is a new problem.** Text and images are moderated with the OpenAI Moderations API (`modmixx/settings.py:359`). That endpoint accepts text and images only; it does not classify audio or video. Audio files are not content-moderated today (format validation only), so video could launch with the same gap, but that is an explicit risk decision, not a default.

If the owner decides to proceed anyway, the cheapest credible path is a hosted provider (Mux or Cloudflare Stream), capped at short clips, with provider thumbnails sampled into the existing OpenAI image moderation. A phased scope and suggested follow-up issues with sizes are in [Recommendation](#recommendation-and-phased-path-if-approved).

### Headline figures (checked 2026-12-11)

| Option | 100 tracks | 1,000 tracks | 10,000 tracks |
| --- | --- | --- | --- |
| S3 only, progressive MP4 | $0.11-$0.43/mo | $12.33-$76.32/mo | $204.30-$844.20/mo |
| S3 + MediaConvert (HLS) | $0.46/mo + one-off encode | $20.87/mo + one-off encode | $289.98/mo + one-off encode |
| Cloudflare Stream | $6.50/mo | $30.00/mo | $300.00/mo |
| Mux (1080p basic) | $0.90/mo | $9.00/mo | $140.00/mo |
| SproutVideo Seed | $15.00/mo | $15.00/mo | $202.50-$2,227.50/mo |

Assumptions for the table: average track length 3 minutes; each track played in full 5 times per month; S3 file sizes between 45 MB (about 2 Mbps) and 180 MB (8 Mbps, the 1080p bitrate [Cloudflare recommends for uploads](https://developers.cloudflare.com/stream/faq/#are-there-any-recommended-upload-settings)); S3 egress charged at $0.09 per GB beyond the shared 100 GB/month free allowance. Full workings are in [Cost comparison](#cost-comparison-at-hypothetical-scales). One-off transcoding and moderation pass costs are listed separately because they are not monthly charges.

---

## Where modmixx Is Today

Facts from the current codebase that constrain any video design:

- **Storage.** Default storage is `S3Boto3Storage` (django-storages) on bucket `modmixx-v2-media` in `eu-west-2`, with `AWS_QUERYSTRING_AUTH=False` so media URLs are clean and public (`modmixx/settings.py:277`).
- **Track model.** A track has an `audio_file` and an optional `track_image`. There is no video field (`tracks/models.py:38`). Moderation state (`PENDING`/`APPROVED`/`REJECTED`) applies to the track image, and the dashboard moderation queue reviews images (`dashboard/views.py`).
- **Validation.** Audio uploads are limited to 100 MB and parsed with Mutagen in the form so a renamed non-audio file is rejected before storage (`tracks/forms.py:387`, `tracks/forms.py:417`). Images are limited to 10 MB.
- **Moderation.** Text is scored with the OpenAI Moderations API (`core/utils.py`) and images with the same API via `scan_image_bytes` (`tracks/services/moderation.py:51`), both configured at `modmixx/settings.py:359`. Audio file content is not moderated. (The README badges still mention Rekognition and Perspective; the code no longer uses them for these checks.)
- **Playback.** Playback is driven by the `<audio>` element, not Web Audio, because the S3 bucket sends no CORS headers. The waveform fetches bytes from a same-origin Django stream endpoint and decodes them with `OfflineAudioContext` (`static/js/player.js:13`, `tracks/views.py:699`). The spectrogram routes the element through Web Audio using a same-origin blob URL (`static/js/player.js:29`).
- **Content Security Policy.** `media-src` allows `'self'` and the S3 domain; `frame-src` allows only Google reCAPTCHA (`modmixx/settings.py:337`). Any iframe-based player needs CSP changes.
- **No async infrastructure.** No task queue, no Redis, and no ffmpeg/ffprobe binary in `requirements.txt` or `Procfile`. Pages run on Heroku with a single web dyno type; Heroku routers terminate requests that take longer than 30 seconds to process ([Heroku Dev Center: Request Timeout](https://devcenter.heroku.com/articles/request-timeout), checked 2026-12-11).
- **Planned feature.** The roadmap lists "Video Integration: Support for short performance video uploads and sharing" under Future Features (`README.md:126`).

---

## Storage and Delivery Options

### Option A: S3 only, progressive MP4

Store the uploaded MP4 in the existing bucket and point a `<video>` element at the public S3 URL. This is the smallest change: one new file field, existing storage backend, no new vendor.

Costs (checked 2026-12-11):

- **Storage:** S3 Standard in EU (London) is **$0.024 per GB-month for the first 50 TB** ($0.023 for the next 450 TB). Source: AWS Price List offer file for Amazon S3, publication date 2026-12-10, retrieved from `https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/20261210175531/index.json`. The same tier is listed on the [Amazon S3 Pricing page](https://aws.amazon.com/s3/pricing/); its region tables render in the browser, so the offer file was used to verify the London figure.
- **Egress:** the first **100 GB/month of data transfer out to the internet is free**, aggregated across all AWS services and regions, and data transferred from S3 to CloudFront is not charged as internet egress ([Amazon S3 Pricing](https://aws.amazon.com/s3/pricing/), checked 2026-12-11). Beyond that, AWS's European worked example on the same page uses **$0.09 per GB** for data transfer out to the internet from Europe (Ireland). **Flag:** the per-region tier table (first 10 TB / next 40 TB / next 100 TB) is rendered client-side on the pricing page and the public EC2 offer file no longer contains data-transfer tiers (checked 2026-12-11), so the $0.09 figure is verified for Europe generally, not re-verified for eu-west-2 specifically. Confirm in the AWS console before budgeting on it.
- **Requests** (GET $0.0004 per 1,000) are negligible at this scale and excluded from the table.

Limits of this option:

- **No transcoding.** Whatever bitrate the uploader's file has is what every viewer downloads. A phone-shot 1080p file at 8 Mbps costs about 180 MB of egress per full play, roughly three times an adaptive 720p-class rendition. Egress, not storage, becomes the dominant cost (see the table).
- **No adaptive bitrate.** One file for all connections. Playback quality and start-up time depend entirely on the upload.
- **Codec compatibility is the uploader's problem.** Browsers play MP4/H.264 + AAC broadly (see [Browser codec realities](#browser-codec-realities-playback-integration)); WebM/VP9 and AV1 support varies. Without transcoding, formats must be restricted at upload and validated.
- **Faststart matters.** Progressive MP4 playback in a browser needs the `moov` atom near the front of the file for quick start and seeking with range requests. Many editors and phones produce faststart files, but not all do; a file without it makes the browser download most of the file before playing. Detecting this needs ffprobe (see [Upload pipeline](#upload-pipeline)).
- **CORS for analysis.** The `<video>` element plays cross-origin media fine without CORS, which covers basic playback. But any Web Audio analysis (waveform peaks from the audio track, spectrogram) hits the same CORS silence problem documented in `static/js/player.js:13`. The current same-origin proxy endpoint (`tracks/views.py:699`) works for audio bytes; for video it would mean proxying a 45-180 MB file through Django on every analysis, which is not practical. Enabling CORS on the bucket is the alternative, and it changes the security posture from "public URLs, no cross-origin reads" to "any website can read the bytes" (playback of public objects is already possible; CORS additionally permits script reads).
- **No thumbnails or poster.** The poster image would have to come from the existing optional track image, or be extracted server-side.

### Option B: S3 + AWS Elemental MediaConvert

MediaConvert transcodes uploads (stored in S3) into an HLS ladder (Basic tier AVC) or wider codec sets (Professional tier), and the HLS output is served from S3, typically behind CloudFront. Jobs are submitted via the AWS API and complete asynchronously; completion is reactable via EventBridge/SNS or polling.

Costs (checked 2026-12-11, [Elemental MediaConvert Pricing](https://aws.amazon.com/mediaconvert/pricing/)):

- **Transcoding** is charged per minute of output, scaled by resolution/codec/frame-rate multipliers ("normalized minutes"). Basic tier AVC single-pass: SD = 1x, HD = 2x, 4K = 4x (at 30 fps or below). A three-rendition ladder (360p + 720p + 1080p) therefore costs 1 + 2 + 2 = **5 normalized minutes per source minute**.
- **Per-minute rates** in the worked examples on the pricing page (US East (Ohio)): first 100,000 normalized minutes per month at **$0.0075** (Basic), next 900,000 at $0.0053, then $0.0038. **Flag:** these example rates are region-specific; the eu-west-2 rates must be confirmed in the AWS console. The multipliers above are documented generally.
- At those example rates, encoding one stored minute (3-rendition ladder) costs 5 x $0.0075 = **$0.0375**, so building a library costs about **$11.25** (100 tracks / 300 min), **$112.50** (1,000 tracks / 3,000 min), and **$1,015** (10,000 tracks / 30,000 min, after the volume tiers). This is a one-off cost per upload, plus S3 storage for source and renditions and egress for delivery (the pricing page lists these as additional charges).
- **Delivery** still pays S3 egress unless CloudFront is added. CloudFront now also offers flat-rate plans: checked 2026-12-11, the Free plan is $0/month with a 100 GB data transfer allowance and the Pro plan is $15/month per distribution with a 50 TB allowance ([Amazon CloudFront Pricing](https://aws.amazon.com/cloudfront/pricing/)). Pay-as-you-go per-GB CloudFront rates were not verified in this pass.

Limits of this option:

- **Most build and operations work of the four options.** IAM roles and policies, a job template per ladder, output S3 layout, job submission, completion handling, failure handling, and cleanup of source files are all ours to own. There is no player included: HLS playback in Chrome/Firefox needs hls.js (Safari plays HLS natively), which is a new frontend dependency on top of the custom player work.
- **Egress remains ours** unless CloudFront is added, and CloudFront adds distribution configuration and cache-invalidation thinking for a members-only site whose existing media is served direct from S3 with public URLs.
- **Moderation is not included.** Frame capture is a MediaConvert feature (listed in the pricing page capability table), but scoring those frames is still our code calling OpenAI or another API.

### Option C: Cloudflare Stream

Hosted upload, encoding, storage, adaptive delivery, and an embeddable player. Encoding and ingress are free; bandwidth is included in delivery minutes with no separate egress fee ([Cloudflare Stream Pricing](https://developers.cloudflare.com/stream/pricing/), checked 2026-12-11).

Costs:

- **Storage:** prepaid blocks of **$5 per month per 1,000 minutes** of stored video. Consumption is by duration, regardless of file size, and multiple generated quality levels do not consume extra storage. Uploads have a 30 GB maximum file size by default ([Stream FAQ](https://developers.cloudflare.com/stream/faq/), checked 2026-12-11).
- **Delivery:** **$1 per 1,000 minutes delivered**, post-paid. Counted by segment requests, so browser preloading/buffering counts; playback served from browser cache does not.
- At the modelled scales: 300 stored minutes = one $5 block; 3,000 minutes = $15; 30,000 minutes = $150. Delivery of 1,500 / 15,000 / 150,000 minutes = $1.50 / $15 / $150.

Integration notes:

- **Player:** an iframe embed (`customer-<CODE>.cloudflarestream.com/<VIDEO_UID>/iframe`) with query-string options including `poster`, `primaryColor`, captions text-track selection, and start time ([Using the Stream Player](https://developers.cloudflare.com/stream/viewing-videos/using-the-stream-player/), checked 2026-12-11). Poster defaults to a thumbnail of the video.
- **CSP:** the FAQ gives exact directives. The iframe player needs `videodelivery.net` and `*.cloudflarestream.com` in `frame-src`; using our own player/HLS needs them in `media-src`, `img-src`, and `connect-src` ([Stream FAQ: CSP](https://developers.cloudflare.com/stream/faq/#how-do-i-configure-content-security-policy-csp-on-my-website), checked 2026-12-11). Our current `frame-src` allows only reCAPTCHA (`modmixx/settings.py:351`).
- **Originals are not downloadable.** Stream cannot return the exact uploaded file back; downloadable MP4s are re-encodes and count as delivery ([Stream FAQ](https://developers.cloudflare.com/stream/faq/#can-i-download-original-video-files-from-stream), checked 2026-12-11). Expectation-setting for users who want their file back matters.
- **Lock-in:** playback IDs and the iframe embed are Cloudflare-specific. Migrating later means re-uploading originals, which the account may no longer be able to retrieve exactly (above). Keep masters in S3 if that matters; note that keeping masters reintroduces S3 storage cost (small) and an upload path to us.

### Option D: Mux

Hosted video API: direct uploads, encoding, storage, adaptive delivery, Mux Player, analytics, auto-generated captions, signed URLs, and optional AI workflows (Mux Robots) on the same assets. Figures below are first-tier list rates from Mux's published pricing file ([mux.com/pricing.md](https://www.mux.com/pricing.md), which Mux publishes "so you can verify it is authentic"; checked 2026-12-11).

Costs for on-demand 1080p **basic** quality:

- **Input (encoding): free** at basic quality (live and higher qualities are charged).
- **Storage: $0.003 per minute per month.** 300 / 3,000 / 30,000 minutes = $0.90 / $9.00 / $90.00 per month. Mux prices by minutes and stores one standardized encoded version, not a copy per rendition.
- **Delivery: $0.001 per minute after the first 100,000 minutes per month free.** At the modelled viewing, delivery is $0 until the 10,000-track scenario (150,000 delivered minutes -> $50).
- **Player and Data (analytics) are included**, as are on-demand auto-generated captions and signed URLs. Pay-as-you-go includes a **$20 monthly usage credit**, which covers the 100- and 1,000-track scenarios entirely at list rates.
- Higher resolutions and qualities cost more (720p less, 2K/4K and Premium more); the started-at table above is the cheapest on-demand configuration. Contracted pricing below roughly $3,000/month is not the published PAYG price (per the same file) and was not pursued.

Integration notes:

- Uploads can be direct-to-Mux (browser uploads to Mux, Django creates the upload URL and receives webhooks), which removes large files from Heroku entirely. Asset lifecycle (ready/error) arrives by webhook.
- Mux Player is a web component, not an iframe, which fits the existing templates better than Cloudflare's iframe, but it is still a replacement for the custom player on video tracks.
- **Lock-in:** assets and playback IDs are Mux-specific. The master file is stored by Mux; export/migration paths exist via the API but should be verified before committing if exit matters.

### Option E: SproutVideo

A business-oriented hosted platform with transparent plan pricing ([SproutVideo Pricing](https://sproutvideo.com/pricing), checked 2026-12-11).

- **Seed plan: $15/month monthly ($12/month billed annually)**, including 150 GB of storage and 1,800 GB of bandwidth, a white-label HTML5 player with adaptive streaming, automated captions, and API access. Extra storage and bandwidth beyond the included amounts are billed per GB (Seed: **$0.25 per GB** for each). Concurrent encoding on Seed is 1 video.
- At 100 and 1,000 tracks (low-size scenario) usage fits inside Seed, so the cost is a flat $12-$15/month. At 10,000 tracks, stored volume (450 GB-1.8 TB) and delivered volume exceed the included allowances and Seed overage puts the modelled cost at roughly $202-$2,228/month, worse than the per-minute providers at that scale.
- The platform is aimed at marketing/lead-capture use cases (landing pages, CTAs, CRM hooks). For a members-only music community it works, but much of the plan pays for features the site does not need, and the player is an embed.

### Cost comparison at hypothetical scales

Monthly storage + delivery cost. Viewing assumption: every track played in full, 5 times per month. S3 ranges span the 45 MB and 180 MB average file sizes. One-off encode/moderation costs excluded here; see notes under each option.

| Option | 100 tracks (300 min) | 1,000 tracks (3,000 min) | 10,000 tracks (30,000 min) |
| --- | --- | --- | --- |
| A. S3 only | $0.11-$0.43 | $12.33-$76.32 | $204.30-$844.20 |
| B. S3 + MediaConvert | $0.46 | $20.87 | $289.98 |
| C. Cloudflare Stream | $6.50 | $30.00 | $300.00 |
| D. Mux (basic) | $0.90 (about $0 after $20 credit) | $9.00 (about $0 after $20 credit) | $140.00 (about $120 after credit) |
| E. SproutVideo Seed | $15.00 | $15.00 | $202.50-$2,227.50 |

Reading the table:

- At 100-1,000 tracks, **every option is cheap**. Nothing here justifies choosing on price alone at portfolio scale.
- **S3-direct egress is the trap at scale.** Option A's cost is dominated by $0.09/GB egress on full-bitrate files, and the 100 GB/month free allowance is shared with existing audio traffic. Options B-D exist largely to avoid paying per-GB egress on every play.
- **Hosted per-minute delivery is predictable.** Cloudflare and Mux charges scale with minutes stored/watched, not with the uploader's export bitrate, so a user uploading an unnecessarily huge 4K file does not create a surprise bill (Cloudflare storage is by duration; see their FAQ example in [Stream Pricing](https://developers.cloudflare.com/stream/pricing/)).

| Comparison axis | A. S3 only | B. S3 + MediaConvert | C. Cloudflare Stream | D. Mux | E. SproutVideo |
| --- | --- | --- | --- | --- | --- |
| Adaptive streaming | No | Yes (HLS, own player) | Yes | Yes | Yes |
| Transcoding handled by | Nobody | AWS (job we configure) | Cloudflare | Mux | SproutVideo |
| Egress billing | Per GB | Per GB (or CloudFront flat) | Per minute delivered | Per minute delivered | Per GB beyond allowance |
| Player | Our `<video>` | hls.js + our player | Cloudflare iframe player | Mux Player | SproutVideo embed |
| CORS/analysis integration | Same-origin proxy only; no CORS | Same constraints on outputs | CORS-tainted iframe; no sample access | Web component; still no raw sample access for analysis | Embed; no sample access |
| Lock-in | None (files ours) | Low (standard HLS in our S3) | High (IDs, no exact originals) | Medium-high (asset IDs) | High (platform library) |
| Django integration effort | Low | High | Medium (webhooks, embed) | Medium (webhooks, direct upload) | Medium (API, embed) |

---

## Playback Integration

### What changes in the player

The current player (`static/js/player.js`) assumes an `<audio>` element: one controller binds every `[data-audio-player]`, tracks "only one plays at a time", drives the seek slider and waveform from `currentTime`/`duration`, and offers playback-rate cycling.

For video, the media-element surface is largely the same API (`play`, `pause`, `currentTime`, `duration`, `timeupdate`, `loadedmetadata`, `ended`), so seek/volume/rate logic carries over conceptually. What does not carry over:

- **The waveform.** Peaks are computed by decoding the fetched audio bytes (`loadPeaks`, `player.js:364`). For a video track the equivalent bytes are the file's audio track. `decodeAudioData` on an MP4's AAC track works in some browsers but is not something to depend on across Chrome, Safari, and Firefox for arbitrary uploads. The robust options are (a) server-side peak extraction at upload time (needs ffmpeg and async storage of a peaks JSON), or (b) no waveform on video tracks.
- **The spectrogram.** It needs samples from a `MediaElementAudioSourceNode`. A `<video>` element can feed one, but only if the media is same-origin or CORS-clean, with the same silence problem as today (`player.js:13`). With hosted HLS (Cloudflare/Mux/MediaConvert outputs), there is no single media file to blob-route the way `routeSpectrogram` does today (`player.js:750`); MSE-based playback also blocks `createMediaElementSource` sample access in practice. Expect the spectrogram to be **audio-tracks-only** unless we keep a separate audio rendition for analysis.
- **Hosted players replace the custom player.** Cloudflare's player is an iframe: none of our controls, announcer, or waveform drawing run inside it, and our CSS/CSP (`frame-src`) must admit it. Mux Player is a web component we style, but it is still Mux's control set. The "one track plays at a time" behaviour across mixed audio/video feeds would need explicit coordination (pause audio players when a video starts and vice versa).
- **Poster/thumbnails.** Hosted providers generate thumbnails from the video (Cloudflare poster defaults to the first frame; Mux exposes thumbnail URLs). On the feed, a still image per video card replaces the current optional track image. S3-only would need server-side extraction or reuse of the uploaded track image.
- **Captions.** `<video>` supports `<track>` captions; hosted players add their own caption handling (Cloudflare `defaultTextTrack`; Mux auto-generated captions included). Performance videos are mostly instrumental/music, so captions are a secondary concern, but they are effectively free on hosted options and a build item on S3-only.
- **Fullscreen and picture-in-picture** come from the element/hosted player and need layout work in feed cards (aspect-ratio boxes), independent of provider.

### Browser codec realities

From MDN's [Media container formats](https://developer.mozilla.org/en-US/docs/Web/Media/Guides/Formats/Containers) guide (checked 2026-12-11), last modified 2026-11-08:

- **MP4** is listed as supported by all browsers as a container, and **H.264 video + AAC audio in MP4** is the broadly compatible combination (Firefox relies on the operating system's media framework for H.264). MDN's guidance for a single general-purpose video format is MP4.
- **VP9** in MP4/WebM is supported in Chrome/Edge/Firefox, but Safari support varies by OS version; offering VP9-only would exclude some Safari users.
- **AV1** support varies further: MDN notes Firefox AV1 is disabled on Windows on ARM by default and unavailable in Firefox for Android. AV1 renditions are an optimisation for Chrome-class browsers, not a baseline.
- **WebM** requires VP8/VP9 + Vorbis/Opus; it is not a safe single-format choice where Safari matters.

Practical consequence: any path that serves the uploader's original file (Option A) must restrict uploads to MP4/H.264 + AAC (faststart) or accept broken playback for some viewers. Any transcoding path (B-E) should include an H.264/AAC rendition as the compatibility floor, with VP9/AV1 only as optional extras.

---

## Moderation

Current state: text and images are scored by the OpenAI Moderations API. Per OpenAI's documentation (checked 2026-12-11, [Moderation guide](https://developers.openai.com/api/docs/guides/moderation)):

- `omni-moderation-latest` accepts **text and image inputs**, and **does not classify audio**. The moderation endpoint is **free to use**; image files can be up to 20 MB.
- Several categories are text-only (harassment, hate, illicit and related subcategories, `sexual/minors`). Sending images alone returns 0 for those categories.

So there is no "send the video to our existing moderation" option. The choices are:

### 1. Sample frames, reuse the OpenAI image endpoint

Extract frames at intervals (for example 1 frame every 10 seconds = 18 frames for a 3-minute video) and send each frame to `scan_image_bytes` as today.

- **API cost:** $0 (the endpoint is free). 
- **Coverage:** a frame every 10 seconds will miss anything brief that happens between samples. It catches content that is present for a sustained period, which describes most inappropriate uploads but not all.
- **Latency/build:** frame extraction needs ffmpeg/ffprobe server-side, or provider thumbnails (Cloudflare/Mux thumbnail URLs can be fetched without ffmpeg). Scoring 18 frames at the current 5-second timeout each cannot run inside form validation; this needs a background step or a provider-webhook step (see [Upload pipeline](#upload-pipeline)).
- **Audio is not covered.** Speech, lyrics, and sung content in the audio track are not classified by the image endpoint. This is the same gap that exists for audio-only tracks today (audio files are not moderated at all), so it is parity, not a regression — but it should be a recorded decision.

### 2. Amazon Rekognition Video content moderation

Rekognition has a stored-video content moderation API (the same service family the old image checks used). Pricing (checked 2026-12-11, [Amazon Rekognition Pricing](https://aws.amazon.com/rekognition/pricing/)): **Content Moderation on stored video is $0.10 per minute** in the pricing examples (US East example), with a free tier of 60 minutes of video analysis per month. A 3-minute upload costs about $0.30 to scan; a full-library pass at modelled scales costs $30 / $300 / $3,000.

- Jobs are asynchronous (submit, then poll or receive completion), and the video must be in S3, which suits Options A/B.
- It returns moderation labels with timestamps across the video, so coverage does not depend on our sampling choices.

### 3. Mux Robots "Moderate" (only if hosting on Mux)

Mux Robots moderation samples thumbnails from the hosted asset and scores sexual/violence categories, with optional transcript-window scoring when a caption track exists ([Mux Robots: Moderate a video](https://www.mux.com/docs/guides/robots-moderate.md), checked 2026-12-11).

- **Cost: $0.001 per sample** (100 units), default one sample every 10 seconds, i.e. about **$0.006 per minute**, or $0.018 per 3-minute video. A full-library pass costs $1.80 / $18 / $180 at modelled scales. Transcript moderation adds no cost when captions exist.
- It is asynchronous with a webhook on completion, and supports thresholds plus an `on_flagged` action that deletes playback IDs, which maps naturally onto our `PENDING` moderation state. Mux's own guidance is to treat automated moderation as triage into a human review queue, which matches the existing dashboard queue pattern.

### 4. Accept no video moderation (explicit risk decision)

Ship video with format validation only, relying on the existing report button (`tracks/models.py:199`) and the dashboard queue. This is exactly the current posture for audio files. It is a legitimate choice for a small members-only portfolio site, but it should be written down as a decision, because video raises the stakes of a bad upload compared with audio (a viewer sees it immediately, and feed cards may auto-render a poster frame).

### Copyright and Content ID (high level)

- **No content-ID equivalent was priced or verified in this pass.** Fingerprinting services for copyrighted music/video exist (YouTube's Content ID is not a purchasable API for a site like this), and none of the providers above include copyright matching in the prices quoted. Flag: unverified, treat as out of scope.
- The practical exposure for modmixx is the same as for audio today: members upload their own recordings, and the site's guidelines plus takedown-on-report is the control. Video adds a second copyright surface (footage of other people's performances, backing tracks played on camera). A terms/guidelines line covering video uploads would be needed before launch; this is not legal advice.

### Recommended moderation minimum if approved

Hosted thumbnails (or ffmpeg-extracted frames) sampled at most every 10 seconds, scored by the existing OpenAI image path at $0, with hits routed to the existing moderation queue as `PENDING`. That reuses current code and thresholds, costs nothing per video, and is honest about its sampling gaps. Rekognition Video ($0.10/min) or Mux Robots ($0.006/min) are the step-ups if denser coverage is ever needed.

---

## Upload Pipeline

### What exists

Audio upload is a synchronous form POST: size check (100 MB), MIME check, Mutagen parse in `clean()`, then storage via django-storages on save (`tracks/forms.py:387`). There is no virus scanning for audio today; the Mutagen parse is the content check, and it rejects files that do not parse as the claimed format.

### Size and duration limits suitable for this site

For short performance clips on a hobby/portfolio site:

- **Maximum duration: 3 minutes** (matches the "short performance video" roadmap item and keeps the cost model in [Cost comparison](#cost-comparison-at-hypothetical-scales) valid). Five minutes is the ceiling worth considering; beyond that, storage/delivery and moderation sampling costs grow linearly for no portfolio benefit.
- **Maximum file size: 200 MB.** A 3-minute 1080p clip at 8 Mbps is about 180 MB. Anything larger is either very long, very high bitrate, or both, and neither suits this site. Deliberately, this is tighter than Cloudflare's 30 GB upload ceiling.

### Validation: extending the Mutagen approach

Mutagen reads audio metadata and container families; it is not a video codec prober. The established pattern in `tracks/forms.py` (parse the bytes, compare the parsed family against the extension, reuse the parse for duration) extends naturally to **ffprobe** for video:

- Container and codec check (video codec, audio codec, resolution, frame rate).
- Duration check against the 3-minute cap.
- Faststart (`moov` position) check if Option A is ever used.
- Frame extraction for poster/moderation stills if Option A/B is used.

ffprobe needs an ffmpeg binary on the dyno or worker. It is not in the current build, and Heroku's documentation notes ffmpeg is a binary "that isn't included in the Heroku base image by default" ([Managing Buildpacks](https://devcenter.heroku.com/articles/managing-buildpacks), checked 2026-12-11 via search result). Adding it means a buildpack/apt change; slug size and memory impact on the current dyno type were **not verified** in this pass and must be checked before committing to a design that depends on it. Hosted options (C/D/E) reduce this to a validation-only question, and even that can be delegated: providers report duration, dimensions, and status via API/webhook, so the site may not need ffprobe at all for C/D/E.

**Virus scanning:** there is none today for audio. ClamAV would require an always-available scanning service (another dyno/process or a third-party API); it was not priced in this pass. The pragmatic minimum, consistent with today, is strict format/duration validation plus serving uploaded media from the S3 domain (not executed as site content), with `SECURE_CONTENT_TYPE_NOSNIFF` already set (`modmixx/settings.py:62`). Flag as an accepted gap, same as audio.

### Async processing

- **Synchronous is not viable for large uploads on Heroku.** The router allows 30 seconds after the request body reaches the dyno, and Heroku explicitly recommends direct-to-S3 uploads for large files ([Request Timeout: Uploading large files](https://devcenter.heroku.com/articles/request-timeout), checked 2026-12-11). A 180 MB upload over a slow connection will not reliably complete through the web dyno. **Direct-to-provider upload is required for video**: presigned S3 upload (Options A/B) or provider direct-upload URLs (C/D/E), with Django creating the session and receiving a callback.
- **Encoding:** handled asynchronously by MediaConvert/hosted providers; the site needs a webhook (or polling) endpoint and a processing state on the model (`processing` / `ready` / `error`). This is new code but no new infrastructure.
- **Frame extraction + moderation scoring:** if done server-side with ffmpeg, this is the one piece that genuinely wants a task queue (Celery/RQ + Redis) or a worker dyno. If provider thumbnails are used instead, scoring can happen in the webhook handler (fetch ~18 thumbnails, 18 OpenAI calls at up to 5 s each worst case is too slow for a webhook response; it would need to be quick or deferred, another argument for eventually adding a small worker). Minimum viable: score a reduced sample (poster frame + midpoint + end frame, 3 frames) synchronously at webhook time, accept the coverage gap, and revisit. This trade-off should be decided in the build issues, with eyes open.

---

## Recommendation and Phased Path if Approved

**Defer.** Video does not fit the current portfolio scope:

- The site's distinctive features (custom player, waveform, spectrogram) are audio-only and do not transfer to hosted video playback.
- The audience need is unproven: the roadmap lists video as a future feature, and audio uploads already cover the core "share a track and get feedback" loop.
- The build is not small (see breakdown below) and adds a permanent moderation and cost-monitoring surface (egress or per-minute delivery) for a feature with no measured demand.
- Nothing is lost by waiting: hosted prices have been flat or falling, and the S3-only analysis above will still be there.

Revisit triggers: repeated member requests for performance video, or a challenge format that needs video submissions.

**If approved anyway**, the recommended shape is:

- **Provider:** Mux (basic on-demand) for lowest marginal cost at small scale, included player/captions/analytics, direct uploads, webhooks, and a priced moderation add-on on the same assets (about $0.018 per 3-minute video). Cloudflare Stream is the alternative if prepaid, predictable storage blocks are preferred over per-minute metering; its iframe player and non-returnable originals are the trade-offs. Option B (MediaConvert) only if staying entirely on AWS is a hard requirement; it is the most build work. Option A only if the owner explicitly accepts progressive-MP4 limits and egress costs.
- **MVP scope:**
  - Formats: provider ingest of common uploads (MP4/MOV/WebM source files); playback renditions produced by the provider, H.264-based.
  - Limits: maximum 3 minutes, maximum 200 MB, members only (as today).
  - Upload: direct-to-provider; Django stores provider asset ID and state (`processing`/`ready`/`error`/`pending_moderation`) on the track.
  - Player: provider player embedded on track detail and feed cards; custom audio player unchanged for audio tracks; pausing coordination between the two player types.
  - Poster: provider thumbnail used as the track image fallback.
  - Moderation minimum: provider thumbnails sampled at most every 10 seconds into the existing OpenAI image moderation, results routed to the existing dashboard queue; plus the report button. Audio-track content not moderated (same gap as today, recorded as a decision).
  - CSP: add the provider's player domains to `frame-src` (and `media-src`/`img-src`/`connect-src` if not using an iframe player).

### Suggested follow-up issues (if approved)

Sizes use the Fibonacci scale already used in the README user-story tables.

| # | Issue | Size |
| --- | --- | --- |
| 1 | Spike: provider account, test direct upload, embed player, CSP change, confirm eu-west-2-equivalent pricing in console | 2 |
| 2 | Data model and upload flow: video fields/state on Track, direct-upload session creation, size/duration limits, replacement/deletion handling | 5 |
| 3 | Processing webhooks: ready/error states, thumbnail/poster wiring, moderation-pending state, failure recovery | 5 |
| 4 | Moderation v1: thumbnail sampling into existing OpenAI image path (or provider moderation), dashboard queue integration, tests | 5 |
| 5 | Playback UI: provider player in feed and detail templates, feed-card poster treatment, pause coordination with the audio player | 8 |
| 6 | Tests, documentation, and guidelines update (video rules, limits, copyright note) | 3 |

Total: 28 points. The S3 + MediaConvert variant would add roughly 8-13 points (IAM, job templates, HLS player integration) and ongoing egress cost attention.

---

## Sources

Accessed 2026-12-11 unless noted. Pricing pages change; re-check before budgeting.

1. [Amazon S3 Pricing](https://aws.amazon.com/s3/pricing/) — storage/request/transfer structure, 100 GB/month free egress terms, European egress worked example.
2. AWS Price List offer file for Amazon S3, version published 2026-12-10: `https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/20261210175531/index.json` — EU (London) S3 Standard storage tiers ($0.024/GB-month first 50 TB).
3. [AWS Elemental MediaConvert Pricing](https://aws.amazon.com/mediaconvert/pricing/) — normalized-minute multipliers, Basic/Professional tiers, worked-example per-minute rates (US East (Ohio) examples), frame capture capability.
4. [Amazon CloudFront Pricing](https://aws.amazon.com/cloudfront/pricing/) — flat-rate plans (Free $0/100 GB, Pro $15/50 TB per distribution); pay-as-you-go rates not verified in this pass.
5. [Cloudflare Stream Pricing](https://developers.cloudflare.com/stream/pricing/) — $5 per 1,000 stored minutes (prepaid blocks), $1 per 1,000 delivered minutes, encoding free, egress included, segment-based delivery counting.
6. [Cloudflare Stream FAQ](https://developers.cloudflare.com/stream/faq/) — 30 GB upload limit, originals not downloadable, CSP directives for player and own-player paths, recommended upload bitrates.
7. [Cloudflare Stream Player](https://developers.cloudflare.com/stream/viewing-videos/using-the-stream-player/) — iframe embed, poster/controls/captions options, browser support.
8. [Mux pricing file](https://www.mux.com/pricing.md) — first-tier 1080p basic rates (input free, storage $0.003/min/month, delivery $0.001/min after 100,000 free minutes), $20 PAYG monthly credit, included player/Data/captions, Robots unit pricing including Moderate at $0.001/sample.
9. [Mux Robots: Moderate a video](https://www.mux.com/docs/guides/robots-moderate.md) — thumbnail + transcript sampling, thresholds, async webhook completion, `on_flagged` behavior.
10. [SproutVideo Pricing](https://sproutvideo.com/pricing) — Seed $15/month ($12 annual), 150 GB storage / 1,800 GB bandwidth included, $0.25/GB overage on Seed, adaptive player and API.
11. [Amazon Rekognition Pricing](https://aws.amazon.com/rekognition/pricing/) — stored-video Content Moderation $0.10/min in worked examples, 60 free minutes/month free tier.
12. [OpenAI Moderation guide](https://developers.openai.com/api/docs/guides/moderation) — text and image inputs only, no audio classification, endpoint free, 20 MB image limit, text-only categories.
13. [MDN: Media container formats](https://developer.mozilla.org/en-US/docs/Web/Media/Guides/Formats/Containers) — container/codec browser support (MP4/H.264 baseline, VP9/AV1 variance).
14. [Heroku Dev Center: Request Timeout](https://devcenter.heroku.com/articles/request-timeout) — 30-second router timeout, direct-to-S3 uploads for large files.
15. [Heroku Dev Center: Managing Buildpacks](https://devcenter.heroku.com/articles/managing-buildpacks) — ffmpeg is a binary not included in the base image by default (via official search result, checked 2026-12-11).

### Explicitly not verified in this pass

- **AWS eu-west-2 internet egress tiers** beyond the $0.09/GB European example and the 100 GB/month free allowance (client-rendered tables; public offer files no longer carry data-transfer tiers).
- **MediaConvert eu-west-2 per-minute rates.** Multipliers are documented; dollar rates used here come from the pricing page's US East (Ohio) worked example.
- **CloudFront pay-as-you-go per-GB rates.**
- **ffmpeg on the current Heroku dyno/stack:** buildpack route exists, slug/memory cost unverified.
- **Virus scanning** cost/approach (no scanning today for audio either).
- **Copyright fingerprinting/Content ID** services and pricing: none verified; out of scope for the MVP above.
