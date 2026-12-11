/*
  Pinned audio player + partial navigation, shared by the whole site (#84).

  One <audio> element only:
  - templates/base.html renders a single #pinned-player-audio inside the
    pinned now-playing bar (fixed at the bottom, hidden until a track is
    loaded). There are no per-card/per-page <audio> elements left: the
    feed, track detail and profile templates render play triggers
    ([data-audio-player] with slug/title/artist/src/stream-url data
    attributes), and clicking one loads that track into the pinned
    element (clicking the same slug again toggles pause). Single
    playback is therefore structural -- one element cannot play two
    tracks -- instead of the old per-root pauseOthers bookkeeping, and
    there is no native-controls fallback: without JS the triggers stay
    hidden and nothing plays, which matches #26, where the custom
    controls had already replaced native ones on every surface anyway.
  - The pinned events (play/pause/ended/error/timeupdate/...) are bound
    once, on that one element, and update every bound root whose slug
    matches the current track plus the pinned bar. Errors are reported
    in the pinned bar only.
  - Now-playing state is saved to localStorage (throttled on
    timeupdate, and on pause/ended) and restored paused at the saved
    position after a full reload or bookmark: browsers will not honour
    autoplay after a reload without a fresh user gesture, so a paused
    restore is the honest behaviour. The close button stops playback,
    hides the bar and clears the saved state.

  Partial navigation (PJAX-lite, below in this file) is what keeps that
  element alive while moving around the site: same-origin GET link
  clicks fetch the target page, swap #main-content, and rebind the page
  scripts, so feed -> track detail never reloads the document.

  Web Audio / CORS note (checked against the live S3 bucket 2026-12-10):
  media is served from modmixx-v2-media.s3.eu-west-2.amazonaws.com with
  AWS_QUERYSTRING_AUTH=False (modmixx/settings.py) and the bucket answers
  an Origin preflight with "CORS is not enabled for this bucket" and no
  Access-Control-Allow-Origin header. A MediaElementAudioSourceNode fed
  cross-origin media without CORS produces silence, so routing playback
  through Web Audio would break every track. Playback is therefore
  driven by the <audio> element itself, which needs no CORS headers.

  The waveform (#27) therefore does not decode the <audio> element's
  media at all: it fetches the same-origin stream endpoint
  (data-audio-stream-url, served by Django from storage), decodes those
  bytes with an OfflineAudioContext, reduces them to ~120 peaks, and
  on the detail page (the only spectrogram surface, #75; rendered in
  the audio-analysis section below the player, #94) the
  decoded-cache below also retains the AudioBuffer per stream URL so
  the spectrogram can reuse the same decode. Playback and decoding
  never share a path, so a decode failure cannot mute or stall a track.

  The spectrogram (#28, reworked in #74) is static, Audacity-style:
  computed offline from that decoded buffer with a small plain-JS FFT
  and rendered for the whole track. Its plot is inset by a frequency
  axis on the left (#90), so spectrogram time zero sits that inset
  (~44px) right of the waveform's start and its end a few px inside
  the right edge; within the plot, left is still time zero and right
  is the end, and the playhead is drawn at currentTime/duration
  across the plot only. Nothing in the spectrogram touches the
  <audio> element: no MediaElementSource
  graph and no assignment to its src, ever. The earlier live version
  swapped the element to a blob URL to feed an AnalyserNode; that swap
  could itself fail to load and surface the "could not be played"
  error, breaking playback over a visualisation. Now computed columns
  come from the buffer alone (no AudioContext is needed for the FFT;
  the OfflineAudioContext above is only the decoder), and any
  spectrogram failure hides the canvas and leaves playback as it was,
  so a spectrogram starting or failing can never produce that error.
  Waveform/spectrogram roots bind to the pinned element only while
  their slug is the current track; waveform clicks then seek it (or
  load that track at the clicked position when it is not current).
*/

(function() {
  'use strict';
  // Decoded audio, cached by stream URL so each track is fetched and
  // decoded once per page: entries hold { buffer, peaks } (the peaks
  // for the waveform, the buffer retained -- see loadDecodedAudio --
  // for the spectrogram). The cache holds the in-flight promise, so
  // simultaneous players for one track share a single fetch; failures
  // are evicted so a later play retries.
  const decodedCache = new window.Map();
  const WAVEFORM_PEAKS = 120;

  // Static spectrogram (#74): 72 log-spaced rows from 20Hz to 16kHz
  // (bass at the bottom, as in Audacity) over the whole track. The FFT
  // is 2048 points over Hann-windowed frames; the hop adapts to the
  // track length so there are never more than ~600 timeline columns,
  // which caps the FFT work for long tracks.
  const SPECTROGRAM_FFT_SIZE = 2048;
  const SPECTROGRAM_MIN_HOP = 1024;
  const SPECTROGRAM_MAX_COLUMNS = 600;
  const SPECTROGRAM_MIN_FREQ = 20;
  const SPECTROGRAM_MAX_FREQ = 16000;
  const SPECTROGRAM_BANDS = 72;
  // Axis insets inside the spectrogram canvas (#90): the plot (the
  // scaled whole-track image) gives up a left strip for frequency
  // labels and a bottom strip for time labels, so both sit on the
  // same canvas as the graph they annotate and resize with it.
  const SPECTROGRAM_AXIS_LEFT = 44;
  const SPECTROGRAM_AXIS_BOTTOM = 20;
  const SPECTROGRAM_AXIS_TOP = 8;
  const SPECTROGRAM_AXIS_RIGHT = 8;
  const SPECTROGRAM_FREQ_LABELS = [
    [20, '20Hz'],
    [100, '100Hz'],
    [500, '500Hz'],
    [1000, '1kHz'],
    [4000, '4kHz'],
    [16000, '16kHz']
  ];
  // Magnitudes are mapped relative to the track's loudest bin, so a
  // quiet recording still uses the palette; -80dB below that peak is
  // the dark end. Relative mapping keeps a track's soft/loud balance.
  const SPECTROGRAM_MIN_DB = -80;
  const SPECTROGRAM_BACKGROUND = '#211b24';
  let spectrogramPalette = null;
  let fftTables = null; // bit-reversal, twiddles and Hann window, built once

  // 256-entry muted palette (#94, replacing the saturated brand ramp
  // from #90): silence and low energy stay in deep plum-charcoal
  // (#211B24, the canvas background -- near the --color-text family so
  // quiet areas recede instead of carrying colour), then muted mauve
  // #7A3E54 -> dusty raspberry #A64D54 -> softened coral #CC7858 ->
  // warm sand #E0BA78 as energy rises. The pink identity is kept but
  // desaturated and darkened, and only peaks reach the warm sand end,
  // so a 240px graph no longer reads garish. A sixth stop stretches
  // the dark end over more of the range for the same reason. Built
  // once and shared by every player: indices are the 0..255 magnitude
  // steps computeSpectrogramColumns() produces, so a lookup table is
  // cheaper than interpolating a gradient per cell.
  function spectrogramColors() {
    if (spectrogramPalette) return spectrogramPalette;
    const stops = [
      [33, 27, 36],
      [74, 44, 62],
      [122, 62, 84],
      [166, 77, 84],
      [204, 120, 88],
      [224, 186, 120]
    ];
    spectrogramPalette = [];
    for (let i = 0; i < 256; i++) {
      const scaled = (i / 255) * (stops.length - 1);
      const index = Math.min(Math.floor(scaled), stops.length - 2);
      const fraction = scaled - index;
      const from = stops[index];
      const to = stops[index + 1];
      const r = Math.round(from[0] + (to[0] - from[0]) * fraction);
      const g = Math.round(from[1] + (to[1] - from[1]) * fraction);
      const b = Math.round(from[2] + (to[2] - from[2]) * fraction);
      spectrogramPalette.push(`rgb(${r},${g},${b})`);
    }
    return spectrogramPalette;
  }

  function formatTime(seconds) {
    if (!window.Number.isFinite(seconds) || seconds < 0) return '0:00';
    const total = Math.floor(seconds);
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const secs = String(total % 60).padStart(2, '0');
    if (hours > 0) return `${hours}:${String(minutes).padStart(2, '0')}:${secs}`;
    return `${minutes}:${secs}`;
  }

  function announce(announcer, message) {
    if (announcer) announcer.textContent = message;
  }


  // Reduce decoded audio to WAVEFORM_PEAKS bucket maxima (0..1), taking
  // the loudest sample across all channels in each bucket. A silent
  // track yields all-zero peaks; the renderer draws those as minimal
  // bars so the empty waveform stays visible and seekable.
  function computePeaks(buffer) {
    const channels = [];
    for (let ch = 0; ch < buffer.numberOfChannels; ch++) {
      channels.push(buffer.getChannelData(ch));
    }
    const length = channels.length ? channels[0].length : 0;
    if (!length) return [];
    const bucketSize = Math.max(1, Math.floor(length / WAVEFORM_PEAKS));
    const peaks = [];
    let maxPeak = 0;
    for (let start = 0; start < length && peaks.length < WAVEFORM_PEAKS; start += bucketSize) {
      let peak = 0;
      const end = Math.min(start + bucketSize, length);
      channels.forEach(function(data) {
        for (let i = start; i < end; i++) {
          const value = Math.abs(data[i]);
          if (value > peak) peak = value;
        }
      });
      peaks.push(peak);
      if (peak > maxPeak) maxPeak = peak;
    }
    if (maxPeak > 0) {
      for (let i = 0; i < peaks.length; i++) peaks[i] /= maxPeak;
    }
    return peaks;
  }

  // Bit-reversal order, twiddle factors and the Hann window for the
  // spectrogram FFT, computed once: every frame reuses them, and the
  // Hann window (tapering frame edges to zero) keeps a tone's energy
  // from leaking into neighbouring bins.
  function spectrogramFftTables() {
    if (fftTables) return fftTables;
    const size = SPECTROGRAM_FFT_SIZE;
    const levels = Math.round(Math.log2(size));
    const reversed = new Int32Array(size);
    for (let i = 0; i < size; i++) {
      let value = i;
      let bits = 0;
      for (let level = 0; level < levels; level++) {
        bits = (bits << 1) | (value & 1);
        value >>= 1;
      }
      reversed[i] = bits;
    }
    const half = size / 2;
    const cosines = new Float32Array(half);
    const sines = new Float32Array(half);
    const window = new Float32Array(size);
    for (let i = 0; i < half; i++) {
      const angle = (-2 * Math.PI * i) / size;
      cosines[i] = Math.cos(angle);
      sines[i] = Math.sin(angle);
    }
    for (let i = 0; i < size; i++) {
      window[i] = 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / (size - 1));
    }
    fftTables = { reversed: reversed, cosines: cosines, sines: sines, window: window };
    return fftTables;
  }

  // In-place iterative radix-2 FFT over re/im (length must be the FFT
  // size). Iterative + precomputed twiddles keeps this the allocation-
  // free inner loop for every frame of every column.
  function fftInPlace(re, im, tables) {
    const size = re.length;
    for (let i = 0; i < size; i++) {
      const j = tables.reversed[i];
      if (j > i) {
        let temp = re[i]; re[i] = re[j]; re[j] = temp;
        temp = im[i]; im[i] = im[j]; im[j] = temp;
      }
    }
    for (let length = 2; length <= size; length *= 2) {
      const half = length / 2;
      const step = size / length;
      for (let base = 0; base < size; base += length) {
        for (let k = 0; k < half; k++) {
          const twiddle = k * step;
          const wr = tables.cosines[twiddle];
          const wi = tables.sines[twiddle];
          const even = base + k;
          const odd = even + half;
          const oddRe = re[odd] * wr - im[odd] * wi;
          const oddIm = re[odd] * wi + im[odd] * wr;
          re[odd] = re[even] - oddRe;
          im[odd] = im[even] - oddIm;
          re[even] += oddRe;
          im[even] += oddIm;
        }
      }
    }
  }

  // Reduce a decoded buffer to one palette index (0..255) per
  // (column, band) cell for the whole track. Columns are time: column
  // i starts at i*hop samples, and hop grows with track length so a
  // long track stays at ~600 columns instead of thousands of FFTs.
  // Bands are log-spaced edges; each band takes the loudest bin it
  // covers (not the average), because high bands span only a bin or
  // two and averaging would wash a lone harmonic tone out. Indices
  // are cached -- not pixels -- so a resize redraws from the same
  // columns scaled to the new canvas size.
  function computeSpectrogramColumns(buffer) {
    if (!buffer || !buffer.length || !buffer.numberOfChannels) return null;
    const sampleRate = buffer.sampleRate;
    const maxFreq = Math.min(SPECTROGRAM_MAX_FREQ, sampleRate / 2);
    if (maxFreq <= SPECTROGRAM_MIN_FREQ) return null;
    const tables = spectrogramFftTables();
    const size = SPECTROGRAM_FFT_SIZE;
    const length = buffer.length;
    // Mono mixdown: the spectrogram shows one timeline, and summing
    // channels keeps a hard-panned part visible in its time slot.
    const mono = new Float32Array(length);
    for (let ch = 0; ch < buffer.numberOfChannels; ch++) {
      const data = buffer.getChannelData(ch);
      for (let i = 0; i < length; i++) mono[i] += data[i] / buffer.numberOfChannels;
    }
    const hop = Math.max(
      SPECTROGRAM_MIN_HOP,
      Math.ceil(length / SPECTROGRAM_MAX_COLUMNS)
    );
    const columnCount = Math.ceil(length / hop);
    const bandLow = new Int32Array(SPECTROGRAM_BANDS);
    const bandHigh = new Int32Array(SPECTROGRAM_BANDS);
    const ratio = maxFreq / SPECTROGRAM_MIN_FREQ;
    for (let band = 0; band < SPECTROGRAM_BANDS; band++) {
      const lowFreq = SPECTROGRAM_MIN_FREQ * Math.pow(ratio, band / SPECTROGRAM_BANDS);
      const highFreq = SPECTROGRAM_MIN_FREQ * Math.pow(ratio, (band + 1) / SPECTROGRAM_BANDS);
      let low = Math.floor((lowFreq * size) / sampleRate);
      let high = Math.ceil((highFreq * size) / sampleRate);
      if (low < 1) low = 1;
      if (low > size / 2 - 1) low = size / 2 - 1;
      if (high <= low) high = low + 1;
      if (high > size / 2) high = size / 2;
      bandLow[band] = low;
      bandHigh[band] = high;
    }
    const re = new Float32Array(size);
    const im = new Float32Array(size);
    const magnitudes = new Float32Array(size / 2);
    const raw = new Float32Array(columnCount * SPECTROGRAM_BANDS);
    let peak = 0;
    for (let column = 0; column < columnCount; column++) {
      const start = column * hop;
      for (let i = 0; i < size; i++) {
        const index = start + i;
        re[i] = index < length ? mono[index] * tables.window[i] : 0;
        im[i] = 0;
      }
      fftInPlace(re, im, tables);
      for (let bin = 0; bin < size / 2; bin++) {
        magnitudes[bin] = Math.sqrt(re[bin] * re[bin] + im[bin] * im[bin]);
      }
      for (let band = 0; band < SPECTROGRAM_BANDS; band++) {
        let loudest = 0;
        for (let bin = bandLow[band]; bin < bandHigh[band]; bin++) {
          if (magnitudes[bin] > loudest) loudest = magnitudes[bin];
        }
        raw[column * SPECTROGRAM_BANDS + band] = loudest;
        if (loudest > peak) peak = loudest;
      }
    }
    const indices = new Uint8Array(columnCount * SPECTROGRAM_BANDS);
    if (peak > 0) {
      for (let i = 0; i < raw.length; i++) {
        // Silence (raw 0) stays index 0; the rest map from the -80dB
        // floor up to the track peak, per SPECTROGRAM_MIN_DB above.
        if (!raw[i]) continue;
        let db = 20 * Math.log10(raw[i] / peak);
        if (db < SPECTROGRAM_MIN_DB) db = SPECTROGRAM_MIN_DB;
        indices[i] = Math.round(((db - SPECTROGRAM_MIN_DB) / -SPECTROGRAM_MIN_DB) * 255);
      }
    }
    // maxFreq/duration ride along so the axis labels (#90) align to
    // the bands actually computed (maxFreq is capped by the decode
    // sample rate) and to the decoded track length.
    return { indices: indices, columnCount: columnCount, maxFreq: maxFreq, duration: buffer.duration };
  }

  // Fetch same-origin audio bytes and decode them once per stream URL,
  // caching { buffer, peaks }: the waveform draws the peaks, the
  // spectrogram keeps the buffer (retained here specifically so the
  // two share one fetch/decode). Callers with no spectrogram to feed
  // (feed/profile, #75) pass retainBuffer=false so scrolled-past feed
  // tracks do not hold a decoded AudioBuffer each for the page's
  // lifetime; the detail player always retains. The bytes come from
  // Django's stream
  // endpoint, not the S3 media URL the <audio> element plays: fetch()
  // of the S3 URL is blocked by the missing CORS headers noted at the
  // top of this file. An OfflineAudioContext is used purely as a
  // decoder -- decoding there needs no user gesture, and nothing
  // connects to an output, so a suspended page-lifetime context can
  // never stall it.
  function loadDecodedAudio(streamUrl, retainBuffer) {
    const cached = decodedCache.get(streamUrl);
    if (cached) return cached;
    const promise = (async function() {
      const OfflineCtor = window.OfflineAudioContext || window.webkitOfflineAudioContext;
      if (!OfflineCtor || !window.fetch) {
        throw new Error('Audio decoding is not supported here');
      }
      const response = await window.fetch(streamUrl);
      if (!response.ok) throw new Error(`Audio stream request failed: ${response.status}`);
      const bytes = await response.arrayBuffer();
      const decoder = new OfflineCtor(1, 1, 44100);
      const buffer = await decoder.decodeAudioData(bytes);
      return { buffer: retainBuffer === false ? null : buffer, peaks: computePeaks(buffer) };
    })();
    decodedCache.set(streamUrl, promise);
    promise.catch(function() {
      decodedCache.delete(streamUrl);
    });
    return promise;
  }

  // --- Pinned playback (#84) -------------------------------------------
  // One element (#pinned-player-audio in base.html) drives every trigger
  // root and the pinned bar. boundPlayers holds one context per bound
  // trigger root (for its waveform/spectrogram); contexts for roots a
  // PJAX swap removed are pruned on the next sync.
  const STORAGE_KEY = 'modmixx:pinned-player:v1';
  const audio = document.getElementById('pinned-player-audio');
  const pinnedBar = document.getElementById('pinned-player');
  const boundPlayers = []; // { root, slug, syncToggle, syncTimes, ensureWaveform }
  let currentTrack = null; // { slug, title, artist, src, streamUrl, artwork }
  let pinnedSeeking = false;
  let lastPersistAt = 0;
  let pendingRestoreTime = null;
  let pendingStartFraction = null;

  const pinnedToggle = pinnedBar ? pinnedBar.querySelector('[data-pinned-toggle]') : null;
  const pinnedToggleLabel = pinnedBar ? pinnedBar.querySelector('[data-pinned-toggle-label]') : null;
  const pinnedSeek = pinnedBar ? pinnedBar.querySelector('[data-pinned-seek]') : null;
  const pinnedElapsed = pinnedBar ? pinnedBar.querySelector('[data-pinned-elapsed]') : null;
  const pinnedRemaining = pinnedBar ? pinnedBar.querySelector('[data-pinned-remaining]') : null;
  const pinnedMute = pinnedBar ? pinnedBar.querySelector('[data-pinned-mute]') : null;
  const pinnedVolume = pinnedBar ? pinnedBar.querySelector('[data-pinned-volume]') : null;
  const pinnedClose = pinnedBar ? pinnedBar.querySelector('[data-pinned-close]') : null;
  const pinnedTitleEl = pinnedBar ? pinnedBar.querySelector('[data-pinned-title]') : null;
  const pinnedArtistEl = pinnedBar ? pinnedBar.querySelector('[data-pinned-artist]') : null;
  const pinnedArtwork = pinnedBar ? pinnedBar.querySelector('[data-pinned-artwork]') : null;
  const pinnedAnnouncer = pinnedBar ? pinnedBar.querySelector('[data-pinned-announcer]') : null;
  const pinnedError = pinnedBar ? pinnedBar.querySelector('[data-pinned-error]') : null;

  function isCurrentSlug(slug) {
    return !!(currentTrack && slug && currentTrack.slug === slug);
  }

  function currentTitle() {
    return (currentTrack && currentTrack.title) || 'current track';
  }

  function showPinnedBar() {
    if (!pinnedBar) return;
    pinnedBar.hidden = false;
    pinnedBar.classList.add('is-visible');
    document.body.classList.add('has-pinned-player');
  }

  function hidePinnedBar() {
    if (!pinnedBar) return;
    pinnedBar.hidden = true;
    pinnedBar.classList.remove('is-visible');
    document.body.classList.remove('has-pinned-player');
  }

  function showError() {
    // Pinned bar only (#84): a failing track is announced where the
    // controls are, not on whichever trigger root started it.
    if (!currentTrack || !pinnedError) return;
    pinnedError.textContent = 'This track could not be played. Your browser may not support the audio file.';
    pinnedError.hidden = false;
  }

  function hideError() {
    if (pinnedError) pinnedError.hidden = true;
  }

  function persistNow() {
    if (!currentTrack) return;
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify({
        slug: currentTrack.slug,
        title: currentTrack.title,
        artist: currentTrack.artist || '',
        src: currentTrack.src,
        streamUrl: currentTrack.streamUrl || '',
        artwork: currentTrack.artwork || '',
        currentTime: audio ? (audio.currentTime || 0) : 0,
        paused: !audio || audio.paused || audio.ended
      }));
    } catch {
      // Storage can be unavailable (private mode, quota); persistence
      // across reloads is a nicety, playback must not depend on it.
    }
  }

  function persistThrottled() {
    const now = Date.now();
    if (now - lastPersistAt < 5000) return;
    lastPersistAt = now;
    persistNow();
  }

  function clearPersisted() {
    lastPersistAt = 0;
    try {
      window.localStorage.removeItem(STORAGE_KEY);
    } catch {
      // See persistNow: storage may simply be unavailable.
    }
  }

  function pruneBoundPlayers() {
    for (let i = boundPlayers.length - 1; i >= 0; i--) {
      if (!boundPlayers[i].root.isConnected) boundPlayers.splice(i, 1);
    }
  }

  function syncPinnedToggle() {
    if (!pinnedBar || !pinnedToggle) return;
    const playing = !!(currentTrack && audio && !audio.paused && !audio.ended);
    pinnedBar.classList.toggle('is-playing', playing);
    pinnedToggle.setAttribute('aria-pressed', playing ? 'true' : 'false');
    pinnedToggle.setAttribute('aria-label', `${playing ? 'Pause' : 'Play'} ${currentTitle()}`);
    if (pinnedToggleLabel) pinnedToggleLabel.textContent = playing ? 'Pause' : 'Play';
  }

  function syncPinnedTimes() {
    if (!currentTrack || !audio) return;
    const duration = audio.duration;
    const current = audio.currentTime || 0;
    if (pinnedElapsed) pinnedElapsed.textContent = formatTime(current);
    if (pinnedRemaining) {
      pinnedRemaining.textContent = window.Number.isFinite(duration) ? `-${formatTime(duration - current)}` : '-0:00';
    }
    if (pinnedSeek) {
      if (!pinnedSeeking && window.Number.isFinite(duration) && duration > 0) {
        pinnedSeek.value = String((current / duration) * 100);
      }
      pinnedSeek.setAttribute('aria-valuetext', `${formatTime(current)} of ${formatTime(duration)}`);
    }
  }

  function syncPinnedMute() {
    if (!pinnedBar || !audio) return;
    const effectiveMuted = audio.muted || audio.volume === 0;
    pinnedBar.classList.toggle('is-muted', effectiveMuted);
    if (pinnedMute) {
      pinnedMute.setAttribute('aria-pressed', effectiveMuted ? 'true' : 'false');
      pinnedMute.setAttribute('aria-label', `${effectiveMuted ? 'Unmute' : 'Mute'} ${currentTitle()}`);
    }
    if (pinnedVolume) {
      pinnedVolume.value = String(audio.volume);
      pinnedVolume.setAttribute('aria-valuetext', audio.muted ? 'Muted' : `${Math.round(audio.volume * 100)} percent`);
    }
  }

  function syncAllRoots() {
    pruneBoundPlayers();
    boundPlayers.forEach(function(ctx) {
      ctx.syncToggle();
      ctx.syncTimes();
    });
  }

  function playCurrent() {
    if (!audio) return;
    const attempt = audio.play();
    if (attempt && attempt.catch) {
      attempt.catch(function(err) {
        // AbortError just means pause() interrupted play(); the
        // pause handler already updated the UI for that case.
        if (err && err.name !== 'AbortError') showError();
      });
    }
  }

  function applyPendingPosition() {
    if (!audio) return;
    const duration = audio.duration;
    if (!window.Number.isFinite(duration) || duration <= 0) return;
    if (pendingRestoreTime !== null) {
      try {
        audio.currentTime = Math.min(Math.max(pendingRestoreTime, 0), duration);
      } catch {
        // Seeking before data is ready can throw in some browsers;
        // the restore simply stays at the start then.
      }
      pendingRestoreTime = null;
    }
    if (pendingStartFraction !== null) {
      try {
        audio.currentTime = Math.min(Math.max(pendingStartFraction, 0), 1) * duration;
      } catch {
        // As above: a refused seek must not break playback.
      }
      pendingStartFraction = null;
    }
  }

  function loadTrack(track, autoplay, opts) {
    if (!audio || !track || !track.slug || !track.src) return;
    const options = opts || {};
    const previous = currentTrack;
    currentTrack = track;
    pendingRestoreTime = (typeof options.restoreTime === 'number' && window.Number.isFinite(options.restoreTime))
      ? options.restoreTime : null;
    pendingStartFraction = (typeof options.startFraction === 'number' && window.Number.isFinite(options.startFraction))
      ? options.startFraction : null;
    if (!previous || previous.slug !== track.slug || previous.src !== track.src) {
      audio.src = track.src;
    }
    showPinnedBar();
    hideError();
    if (pinnedTitleEl) pinnedTitleEl.textContent = track.title || '';
    if (pinnedArtistEl) pinnedArtistEl.textContent = track.artist || '';
    if (pinnedArtwork) {
      if (track.artwork) {
        pinnedArtwork.src = track.artwork;
        pinnedArtwork.hidden = false;
      } else {
        pinnedArtwork.removeAttribute('src');
        pinnedArtwork.hidden = true;
      }
    }
    syncPinnedToggle();
    syncPinnedTimes();
    syncPinnedMute();
    syncAllRoots();
    if (autoplay) playCurrent();
  }

  function trackFromRoot(root) {
    return {
      slug: root.dataset.playerSlug || root.dataset.trackSlug || '',
      title: root.dataset.trackTitle || 'track',
      artist: root.dataset.trackArtist || '',
      src: root.dataset.audioSrc || '',
      streamUrl: root.dataset.audioStreamUrl || '',
      artwork: root.dataset.trackArtwork || ''
    };
  }

  function stopPlayback() {
    if (audio) {
      audio.pause();
      audio.removeAttribute('src');
      try {
        audio.load();
      } catch {
        // Clearing src on an empty element can throw nowhere useful;
        // hiding the bar below is the real stop.
      }
    }
    currentTrack = null;
    pendingRestoreTime = null;
    pendingStartFraction = null;
    hideError();
    hidePinnedBar();
    clearPersisted();
    syncPinnedToggle();
    syncAllRoots();
  }

  function restorePersisted() {
    let saved = null;
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      saved = raw ? JSON.parse(raw) : null;
    } catch {
      return; // Unavailable/corrupt storage: start with no bar.
    }
    if (!saved || typeof saved.slug !== 'string' || typeof saved.src !== 'string' || !saved.src) return;
    // Paused restore (#84): autoplay after a reload is not honoured
    // without a user gesture, so the bar reappears loaded and paused
    // at the saved position instead of pretending to resume.
    loadTrack({
      slug: saved.slug,
      title: typeof saved.title === 'string' ? saved.title : 'track',
      artist: typeof saved.artist === 'string' ? saved.artist : '',
      src: saved.src,
      streamUrl: typeof saved.streamUrl === 'string' ? saved.streamUrl : '',
      artwork: typeof saved.artwork === 'string' ? saved.artwork : ''
    }, false, { restoreTime: typeof saved.currentTime === 'number' ? saved.currentTime : null });
  }

  function bindPlayer(root) {
    if (!root || root.dataset.playerBound) return;
    const toggle = root.querySelector('[data-player-toggle]');
    if (!toggle) return; // not a trigger root

    const announcer = root.querySelector('[data-player-announcer]');
    const toggleLabel = root.querySelector('[data-player-toggle-label]');
    const waveform = root.querySelector('[data-player-waveform]');
    const waveformCanvas = waveform ? waveform.querySelector('[data-player-waveform-canvas]') : null;
    // The spectrogram lives in the audio-analysis section below the
    // player (#94), outside this root, so fall back to the id pairing
    // the markup declares (spectrogram-<slug>) to find this track's
    // graph and toggle. Feed/profile roots have neither (#75).
    const slug = root.dataset.playerSlug || root.dataset.trackSlug || '';
    let spectrogram = root.querySelector('[data-player-spectrogram]');
    if (!spectrogram && slug) {
      spectrogram = document.getElementById(`spectrogram-${slug}`);
    }
    const spectrogramCanvas = spectrogram ? spectrogram.querySelector('[data-player-spectrogram-canvas]') : null;
    let spectrogramToggle = root.querySelector('[data-player-spectrogram-toggle]');
    if (!spectrogramToggle && spectrogram) {
      spectrogramToggle = document.querySelector(
        `[data-player-spectrogram-toggle][aria-controls="${spectrogram.id}"]`
      );
    }
    const streamUrl = root.dataset.audioStreamUrl || '';
    const title = root.dataset.trackTitle || 'track';
    const artist = root.dataset.trackArtist || '';
    let waveformPeaks = null;
    let waveformStarted = false;
    let waveformDragging = false;
    // Static spectrogram state (#74): spectrogramImage is the
    // whole-track render built once from the decoded buffer (see
    // buildSpectrogramImage) and is reused on every redraw/toggle;
    // there is no loop, graph or blob to keep alive between toggles.
    let spectrogramEnabled = false;
    let spectrogramImage = null;
    let spectrogramResizeObserver = null;
    let spectrogramPlayheadColor = '#F82170';
    let spectrogramDuration = 0;
    let spectrogramMaxFreq = SPECTROGRAM_MAX_FREQ;
    let spectrogramLabelColor = '#24343c';

    root.dataset.playerBound = '1';
    root.classList.add('is-enhanced');

    // Draw the cached peaks, colouring the played portion by the
    // pinned element's currentTime/duration -- but only while this
    // root's track is the current one; otherwise progress is 0, so a
    // root whose track was replaced does not inherit the new track's
    // playhead. Canvas sizing/drawing as before (device pixels,
    // drawn in CSS pixels via setTransform).
    function drawWaveform() {
      if (!waveform || !waveformCanvas || !waveformPeaks || !waveformPeaks.length) return;
      const width = waveform.clientWidth;
      const height = waveform.clientHeight;
      if (!width || !height) return;
      const ctx = waveformCanvas.getContext('2d');
      if (!ctx) return;
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      const pixelWidth = Math.round(width * ratio);
      const pixelHeight = Math.round(height * ratio);
      if (waveformCanvas.width !== pixelWidth || waveformCanvas.height !== pixelHeight) {
        waveformCanvas.width = pixelWidth;
        waveformCanvas.height = pixelHeight;
      }
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.clearRect(0, 0, width, height);
      let progress = 0;
      if (isCurrentSlug(slug) && audio && window.Number.isFinite(audio.duration) && audio.duration > 0) {
        progress = (audio.currentTime || 0) / audio.duration;
      }
      const playedX = progress * width;
      const styles = window.getComputedStyle(waveform);
      const playedColor = styles.getPropertyValue('--color-primary-pink').trim() || '#F82170';
      const unplayedColor = '#d9dee3';
      const slot = width / waveformPeaks.length;
      const barWidth = Math.max(2, slot * 0.6);
      for (let i = 0; i < waveformPeaks.length; i++) {
        const barHeight = Math.max(3, waveformPeaks[i] * (height - 8));
        const x = i * slot + (slot - barWidth) / 2;
        const y = (height - barHeight) / 2;
        const played = x + barWidth / 2 <= playedX;
        ctx.fillStyle = played ? playedColor : unplayedColor;
        const radius = Math.min(barWidth / 2, barHeight / 2);
        if (ctx.roundRect) {
          ctx.beginPath();
          ctx.roundRect(x, y, barWidth, barHeight, radius);
          ctx.fill();
        } else {
          ctx.fillRect(x, y, barWidth, barHeight);
        }
      }
      ctx.globalAlpha = 1;
      ctx.fillStyle = playedColor;
      ctx.fillRect(Math.min(Math.max(playedX - 1, 0), width - 2), 0, 2, height);
    }

    function hideWaveform() {
      waveformStarted = false;
      waveformPeaks = null;
      if (waveform) {
        waveform.hidden = true;
        waveform.classList.remove('is-loading');
        waveform.removeAttribute('aria-busy');
      }
    }

    // Start loading peaks once per player. Triggered lazily (see the
    // observer below, and play) so a long feed does not decode every
    // track on page load. Decoding is independent of playback (see
    // the header): a failure hides the waveform and nothing else.
    function ensureWaveform() {
      if (!waveform || !waveformCanvas || !streamUrl || waveformStarted) return;
      const AudioCtor = window.OfflineAudioContext || window.webkitOfflineAudioContext;
      if (!window.fetch || !AudioCtor) return; // unsupported: stay hidden
      waveformStarted = true;
      waveform.hidden = false;
      waveform.classList.add('is-loading');
      waveform.setAttribute('aria-busy', 'true');
      loadDecodedAudio(streamUrl, !!(spectrogram && spectrogramCanvas)).then(function(decoded) {
        if (!decoded.peaks.length) {
          hideWaveform();
          return;
        }
        waveformPeaks = decoded.peaks;
        waveform.classList.remove('is-loading');
        waveform.removeAttribute('aria-busy');
        drawWaveform();
      }).catch(function() {
        hideWaveform();
      });
    }

    // Waveform pointer position drives the pinned element: seek it
    // when this root is the current track, otherwise load this track
    // at the clicked fraction (applied once metadata lands).
    function seekWaveform(clientX) {
      if (!waveform) return;
      const rect = waveform.getBoundingClientRect();
      if (!rect.width) return;
      const ratio = Math.min(Math.max((clientX - rect.left) / rect.width, 0), 1);
      if (isCurrentSlug(slug)) {
        if (!audio || !window.Number.isFinite(audio.duration) || audio.duration <= 0) return;
        audio.currentTime = ratio * audio.duration;
      } else {
        loadTrack(trackFromRoot(root), true, { startFraction: ratio });
      }
      syncTimes();
    }

    function spectrogramSupported() {
      const OfflineCtor = window.OfflineAudioContext || window.webkitOfflineAudioContext;
      return !!(spectrogram && spectrogramCanvas && streamUrl && window.fetch && OfflineCtor);
    }

    function buildSpectrogramImage(buffer) {
      const columns = computeSpectrogramColumns(buffer);
      if (!columns || !columns.columnCount) return null;
      spectrogramDuration = columns.duration || buffer.duration || 0;
      spectrogramMaxFreq = columns.maxFreq || SPECTROGRAM_MAX_FREQ;
      const image = document.createElement('canvas');
      image.width = columns.columnCount;
      image.height = SPECTROGRAM_BANDS;
      const ctx = image.getContext('2d');
      if (!ctx) return null;
      const palette = spectrogramColors();
      for (let column = 0; column < columns.columnCount; column++) {
        for (let band = 0; band < SPECTROGRAM_BANDS; band++) {
          const y = SPECTROGRAM_BANDS - 1 - band;
          ctx.fillStyle = palette[columns.indices[column * SPECTROGRAM_BANDS + band] || 0];
          ctx.fillRect(column, y, 1, 1);
        }
      }
      return image;
    }

    function drawSpectrogram() {
      // Only the current track's graph follows the pinned playhead;
      // another track's graph keeps its last frame rather than
      // showing this element's position.
      if (!spectrogram || !spectrogramCanvas || !spectrogramImage || !spectrogramEnabled) return;
      if (!isCurrentSlug(slug) || !audio) return;
      const width = spectrogram.clientWidth;
      const height = spectrogram.clientHeight;
      if (!width || !height) return;
      const ctx = spectrogramCanvas.getContext('2d');
      if (!ctx) return;
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      const pixelWidth = Math.round(width * ratio);
      const pixelHeight = Math.round(height * ratio);
      if (spectrogramCanvas.width !== pixelWidth || spectrogramCanvas.height !== pixelHeight) {
        spectrogramCanvas.width = pixelWidth;
        spectrogramCanvas.height = pixelHeight;
        const styles = window.getComputedStyle(spectrogram);
        spectrogramPlayheadColor = styles.getPropertyValue('--color-primary-pink').trim() || '#F82170';
        spectrogramLabelColor = styles.getPropertyValue('--color-text').trim() || '#24343c';
      }
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      const plotLeft = SPECTROGRAM_AXIS_LEFT;
      const plotTop = SPECTROGRAM_AXIS_TOP;
      const plotWidth = Math.max(1, width - plotLeft - SPECTROGRAM_AXIS_RIGHT);
      const plotHeight = Math.max(1, height - plotTop - SPECTROGRAM_AXIS_BOTTOM);
      const plotRight = plotLeft + plotWidth;
      const plotBottom = plotTop + plotHeight;
      ctx.fillStyle = SPECTROGRAM_BACKGROUND;
      ctx.fillRect(0, 0, width, height);
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, plotLeft, height);
      ctx.fillRect(0, plotBottom, width, height - plotBottom);
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(spectrogramImage, plotLeft, plotTop, plotWidth, plotHeight);
      ctx.font = '11px system-ui, sans-serif';
      const maxFreq = spectrogramMaxFreq || SPECTROGRAM_MAX_FREQ;
      const logRange = Math.log(maxFreq / SPECTROGRAM_MIN_FREQ);
      ctx.textBaseline = 'middle';
      ctx.textAlign = 'right';
      SPECTROGRAM_FREQ_LABELS.forEach(function(entry) {
        const freq = entry[0];
        if (freq > maxFreq) return;
        const y = plotBottom - (Math.log(freq / SPECTROGRAM_MIN_FREQ) / logRange) * plotHeight;
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.18)';
        ctx.beginPath();
        ctx.moveTo(plotLeft, y);
        ctx.lineTo(plotRight, y);
        ctx.stroke();
        ctx.fillStyle = spectrogramLabelColor;
        ctx.fillText(entry[1], plotLeft - 6, y);
      });
      const trackDuration = spectrogramDuration ||
        (window.Number.isFinite(audio.duration) ? audio.duration : 0);
      ctx.textBaseline = 'top';
      ctx.fillStyle = spectrogramLabelColor;
      ctx.textAlign = 'left';
      ctx.fillText('0:00', plotLeft, plotBottom + 3);
      ctx.textAlign = 'center';
      ctx.fillText(formatTime(trackDuration / 2), plotLeft + plotWidth / 2, plotBottom + 3);
      ctx.textAlign = 'right';
      ctx.fillText(formatTime(trackDuration), plotRight, plotBottom + 3);
      const duration = audio.duration;
      const progress = window.Number.isFinite(duration) && duration > 0
        ? (audio.currentTime || 0) / duration
        : 0;
      const playedX = plotLeft + progress * plotWidth;
      ctx.fillStyle = spectrogramPlayheadColor;
      ctx.fillRect(Math.min(Math.max(playedX - 1, plotLeft), plotRight - 2), plotTop, 2, plotHeight);
    }

    function setSpectrogramToggle(on) {
      if (!spectrogramToggle) return;
      spectrogramToggle.setAttribute('aria-pressed', on ? 'true' : 'false');
      spectrogramToggle.setAttribute('aria-label', `${on ? 'Hide' : 'Show'} spectrogram for ${title}`);
    }

    function hideSpectrogram() {
      spectrogramEnabled = false;
      if (spectrogram) spectrogram.hidden = true;
      setSpectrogramToggle(false);
    }

    function ensureSpectrogramResizeObserver() {
      if (spectrogramResizeObserver || !spectrogram || !('ResizeObserver' in window)) return;
      spectrogramResizeObserver = new window.ResizeObserver(function() {
        drawSpectrogram();
      });
      spectrogramResizeObserver.observe(spectrogram);
    }

    async function enableSpectrogram() {
      spectrogramEnabled = true;
      setSpectrogramToggle(true);
      if (spectrogram) spectrogram.hidden = false;
      if (!spectrogramSupported()) {
        hideSpectrogram();
        announce(announcer, `Spectrogram is not available for ${title} in this browser`);
        return;
      }
      try {
        ensureWaveform();
        const decoded = await loadDecodedAudio(streamUrl, true);
        if (!spectrogramEnabled) return; // toggled off while decoding
        if (!spectrogramImage) spectrogramImage = buildSpectrogramImage(decoded.buffer);
        if (!spectrogramImage) {
          hideSpectrogram();
          announce(announcer, `Spectrogram is not available for ${title}`);
          return;
        }
        ensureSpectrogramResizeObserver();
        drawSpectrogram();
        announce(announcer, `Spectrogram on for ${title}`);
      } catch {
        if (!spectrogramEnabled) return;
        hideSpectrogram();
        announce(announcer, `Spectrogram is not available for ${title}`);
      }
    }

    function syncToggle() {
      const playing = isCurrentSlug(slug) && audio && !audio.paused && !audio.ended;
      root.classList.toggle('is-playing', !!playing);
      toggle.setAttribute('aria-pressed', playing ? 'true' : 'false');
      toggle.setAttribute('aria-label', `${playing ? 'Pause' : 'Play'} ${title}${artist ? ` by ${artist}` : ''}`);
      if (toggleLabel) toggleLabel.textContent = playing ? 'Pause' : 'Play';
    }

    function syncTimes() {
      drawWaveform();
      drawSpectrogram();
    }

    toggle.addEventListener('click', function() {
      if (!audio) return;
      if (isCurrentSlug(slug)) {
        if (audio.paused) {
          playCurrent();
        } else {
          audio.pause();
          announce(announcer, `Paused ${title} at ${formatTime(audio.currentTime)}`);
        }
      } else {
        loadTrack(trackFromRoot(root), true);
      }
    });

    if (spectrogramToggle) {
      spectrogramToggle.addEventListener('click', function() {
        if (spectrogramEnabled) {
          hideSpectrogram();
          announce(announcer, `Spectrogram off for ${title}`);
        } else {
          enableSpectrogram();
        }
      });
    }

    if (waveform) {
      waveform.addEventListener('pointerdown', function(event) {
        waveformDragging = true;
        if (waveform.setPointerCapture && event.pointerId !== undefined) {
          try {
            waveform.setPointerCapture(event.pointerId);
          } catch {
            // Capture is a nicety for drags crossing the edge; a
            // browser refusing it still seeks on the next move.
          }
        }
        seekWaveform(event.clientX);
      });
      waveform.addEventListener('pointermove', function(event) {
        if (waveformDragging) seekWaveform(event.clientX);
      });
      function endWaveformDrag() {
        if (!waveformDragging) return;
        waveformDragging = false;
        syncTimes();
        if (isCurrentSlug(slug) && audio) {
          announce(announcer, `At ${formatTime(audio.currentTime)} of ${formatTime(audio.duration)}`);
        }
      }
      waveform.addEventListener('pointerup', endWaveformDrag);
      waveform.addEventListener('pointercancel', endWaveformDrag);

      if ('ResizeObserver' in window) {
        new window.ResizeObserver(function() { drawWaveform(); }).observe(waveform);
      } else {
        window.addEventListener('resize', drawWaveform);
      }

      if (streamUrl && 'IntersectionObserver' in window) {
        const visibilityObserver = new window.IntersectionObserver(function(entries) {
          entries.forEach(function(entry) {
            if (entry.isIntersecting) {
              ensureWaveform();
              visibilityObserver.disconnect();
            }
          });
        }, { rootMargin: '200px' });
        visibilityObserver.observe(root);
      }
    }

    boundPlayers.push({
      root: root,
      slug: slug,
      syncToggle: syncToggle,
      syncTimes: syncTimes,
      ensureWaveform: ensureWaveform
    });
    syncToggle();
    syncTimes();
  }

  // Bind every trigger root under root (or the whole page), skipping
  // any already bound. feed.js calls this for cards it appends, and
  // the PJAX rebind below calls it after every swap.
  function bindPlayers(root) {
    const scope = root || document;
    if (scope.matches && scope.matches('[data-audio-player]')) bindPlayer(scope);
    if (scope.querySelectorAll) {
      scope.querySelectorAll('[data-audio-player]:not([data-player-bound])').forEach(bindPlayer);
    }
    pruneBoundPlayers();
  }

  // --- Pinned bar controls + the element's own events (bound once) -----
  function bindPinnedControls() {
    if (!audio || !pinnedBar) return;

    if (pinnedToggle) {
      pinnedToggle.addEventListener('click', function() {
        if (!currentTrack) return;
        if (audio.paused) {
          playCurrent();
        } else {
          audio.pause();
          announce(pinnedAnnouncer, `Paused ${currentTrack.title} at ${formatTime(audio.currentTime)}`);
        }
      });
    }

    if (pinnedSeek) {
      pinnedSeek.addEventListener('input', function() {
        pinnedSeeking = true;
        if (window.Number.isFinite(audio.duration) && audio.duration > 0) {
          audio.currentTime = (parseFloat(pinnedSeek.value) / 100) * audio.duration;
        }
        syncPinnedTimes();
        syncAllRoots();
      });
      pinnedSeek.addEventListener('change', function() {
        pinnedSeeking = false;
        syncPinnedTimes();
        syncAllRoots();
        announce(pinnedAnnouncer, `At ${formatTime(audio.currentTime)} of ${formatTime(audio.duration)}`);
      });
    }

    if (pinnedVolume) {
      pinnedVolume.addEventListener('input', function() {
        audio.volume = parseFloat(pinnedVolume.value);
        if (audio.muted && audio.volume > 0) audio.muted = false;
        syncPinnedMute();
      });
      pinnedVolume.addEventListener('change', function() {
        announce(pinnedAnnouncer, audio.muted ? `Muted ${currentTitle()}` : `Volume ${Math.round(audio.volume * 100)} percent`);
      });
    }

    if (pinnedMute) {
      pinnedMute.addEventListener('click', function() {
        audio.muted = !audio.muted;
        syncPinnedMute();
        announce(pinnedAnnouncer, audio.muted ? `Muted ${currentTitle()}` : `Unmuted ${currentTitle()}`);
      });
    }

    if (pinnedClose) {
      pinnedClose.addEventListener('click', function() {
        stopPlayback();
        announce(pinnedAnnouncer, 'Player closed');
      });
    }

    audio.addEventListener('play', function() {
      hideError();
      syncPinnedToggle();
      syncAllRoots();
      if (currentTrack) {
        boundPlayers.forEach(function(ctx) {
          if (isCurrentSlug(ctx.slug)) ctx.ensureWaveform();
        });
        announce(pinnedAnnouncer, `Playing ${currentTrack.title}`);
      }
      persistNow();
    });

    // No announce here: pausing via a trigger root or the pinned
    // toggle already announces deliberate pauses, and a pause caused
    // by loading another track must not talk over its announcement.
    audio.addEventListener('pause', function() {
      syncPinnedToggle();
      syncAllRoots();
      persistNow();
    });

    audio.addEventListener('ended', function() {
      syncPinnedToggle();
      syncPinnedTimes();
      syncAllRoots();
      if (currentTrack) announce(pinnedAnnouncer, `Finished ${currentTrack.title}`);
      persistNow();
    });

    // Capture phase so a failing <source> counts too. The element has
    // no <source> child now (src is set from the trigger root), but
    // the capture registration costs nothing and covers browsers
    // that report load failures on the element differently.
    audio.addEventListener('error', function() {
      if (!currentTrack) return; // e.g. the empty src after Close
      showError();
      syncPinnedToggle();
    }, true);

    audio.addEventListener('loadedmetadata', function() {
      applyPendingPosition();
      syncPinnedTimes();
      syncAllRoots();
    });
    audio.addEventListener('durationchange', function() {
      syncPinnedTimes();
      syncAllRoots();
    });
    audio.addEventListener('seeked', function() {
      syncAllRoots();
    });
    audio.addEventListener('timeupdate', function() {
      if (!pinnedSeeking) syncPinnedTimes();
      syncAllRoots();
      persistThrottled();
    });
  }

  // --- Partial navigation (PJAX-lite, #84) -----------------------------
  // WHY the guardrails: anything that is not a plain same-origin GET
  // anchor click must keep the browser's own behaviour, because a
  // full navigation is the correct semantics for it and partial
  // swapping would break it --
  //   * forms (POST, multipart uploads, logout, login) submit for real;
  //     only <a> clicks are intercepted here, never form submits;
  //   * downloads and new-tab/window links (target/download) cannot be
  //     swapped into <main>;
  //   * modified clicks (ctrl/cmd/shift/alt/middle) mean "open
  //     elsewhere", which the user stated explicitly;
  //   * external and oauth/provider links leave the site's document;
  //   * /contact/ is excluded because its reCAPTCHA widget script
  //     (form.media, inside <main>) does not execute when inserted via
  //     innerHTML, so a swapped-in contact form could not verify;
  //   * /admin/ has its own layout/template contract, not base.html's
  //     #main-content one, and is excluded for the same reason.
  // Those excluded navigations are full reloads and the pinned element
  // does not survive them (a reload restores it paused from storage).
  // Swapped-in <script> tags are never re-executed: innerHTML insertion
  // does not run scripts anyway, and base.html loads every page script
  // on every page, each exposing an idempotent init(container) that
  // rebindPage() calls after a swap.
  const PJAX_EXCLUDED_PREFIXES = ['/admin/', '/contact/', '/google/'];
  const PJAX_REGISTRIES = ['ModmixxFeed', 'ModmixxUpload', 'ModmixxComments', 'ModmixxProfile', 'ModmixxContact', 'ModmixxProfileEdit'];
  let pjaxNavigating = false;

  function rebindPage(container) {
    const scope = container || document;
    bindPlayers(scope);
    PJAX_REGISTRIES.forEach(function(name) {
      const mod = window[name];
      if (mod && typeof mod.init === 'function') {
        try {
          mod.init(scope);
        } catch (err) {
          console.error(`Failed to initialise ${name} after navigation:`, err);
        }
      }
    });
    // Page inits may have appended/bound roots of their own (feed
    // cards); make sure every root reflects the current track.
    bindPlayers(scope);
    syncAllRoots();
  }

  function mergeNavState(fetchedDoc) {
    const fetchedLinks = fetchedDoc.querySelectorAll('.navbar-nav .nav-link');
    document.querySelectorAll('.navbar-nav .nav-link').forEach(function(link) {
      const href = link.getAttribute('href');
      let match = null;
      fetchedLinks.forEach(function(candidate) {
        if (!match && candidate.getAttribute('href') === href) match = candidate;
      });
      if (match && match.hasAttribute('aria-current')) {
        link.setAttribute('aria-current', 'page');
      } else {
        link.removeAttribute('aria-current');
      }
      const existingBadge = link.querySelector('.badge');
      const fetchedBadge = match ? match.querySelector('.badge') : null;
      if (existingBadge) existingBadge.remove();
      if (fetchedBadge) link.appendChild(fetchedBadge.cloneNode(true));
    });
  }

  function closeOpenModals() {
    // A modal open on the page being swapped out lives inside <main>;
    // removing its markup would orphan Bootstrap's backdrop on <body>,
    // so close modals and clear their backdrop/body state explicitly.
    document.querySelectorAll('.modal.show').forEach(function(modal) {
      const instance = window.bootstrap && window.bootstrap.Modal
        ? window.bootstrap.Modal.getInstance(modal) : null;
      if (instance) instance.hide();
    });
    document.querySelectorAll('.modal-backdrop').forEach(function(node) { node.remove(); });
    document.body.classList.remove('modal-open');
    document.body.style.removeProperty('overflow');
    document.body.style.removeProperty('padding-right');
  }

  async function navigate(url, push) {
    if (pjaxNavigating) return;
    pjaxNavigating = true;
    try {
      const response = await window.fetch(url, {
        headers: { 'X-Requested-With': 'XMLHttpRequest', 'Accept': 'text/html' },
        credentials: 'same-origin'
      });
      if (!response.ok) throw new Error(`Navigation request failed: ${response.status}`);
      const html = await response.text();
      const fetchedDoc = new window.DOMParser().parseFromString(html, 'text/html');
      const newMain = fetchedDoc.querySelector('#main-content');
      const main = document.getElementById('main-content');
      if (!newMain || !main) throw new Error('Fetched page has no #main-content to swap in');
      closeOpenModals();
      main.innerHTML = newMain.innerHTML;
      closeOpenModals();
      if (fetchedDoc.title) document.title = fetchedDoc.title;
      mergeNavState(fetchedDoc);
      const targetUrl = response.url || url;
      if (push) window.history.pushState({ pjax: true }, '', targetUrl);
      const collapse = document.getElementById('navbarNav');
      if (collapse) collapse.classList.remove('show');
      let scrolledToHash = false;
      try {
        const hash = new URL(targetUrl).hash;
        if (hash) {
          const target = document.getElementById(decodeURIComponent(hash.slice(1)));
          if (target) {
            target.scrollIntoView();
            scrolledToHash = true;
          }
        }
      } catch {
        // A malformed hash just falls through to scrolling top.
      }
      if (!scrolledToHash) window.scrollTo(0, 0);
      rebindPage(main);
    } catch {
      // Any failure (network, no swap target) falls back to a normal
      // navigation to the same URL: slower, but always correct.
      window.location.href = url;
    } finally {
      pjaxNavigating = false;
    }
  }

  function shouldPjaxLink(link, event) {
    if (event.defaultPrevented || event.button !== 0) return false;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return false;
    if (link.target && link.target !== '_self') return false;
    if (link.hasAttribute('download')) return false;
    if (link.dataset.noPjax) return false;
    let url = null;
    try {
      url = new URL(link.href);
    } catch {
      return false;
    }
    if (url.origin !== window.location.origin) return false;
    // Same page (hash-only or identical URL): let the default anchor
    // behaviour handle it instead of refetching the current page.
    if (url.pathname === window.location.pathname && url.search === window.location.search) return false;
    if (PJAX_EXCLUDED_PREFIXES.some(function(prefix) { return url.pathname.startsWith(prefix); })) return false;
    if (url.search.includes('process=login') || url.search.includes('process=connect')) return false;
    return true;
  }

  function bindPjax() {
    document.addEventListener('click', function(event) {
      const target = event.target;
      const link = target && target.closest ? target.closest('a[href]') : null;
      if (!link || !shouldPjaxLink(link, event)) return;
      event.preventDefault();
      navigate(link.href, true);
    });
    window.addEventListener('popstate', function() {
      navigate(window.location.href, false);
    });
  }

  // No getAnalysisContext hook any more: it handed out the live
  // per-element Web Audio graph that the spectrogram used to route
  // playback through, and that graph is gone (#74 -- see the header).
  // There is no live graph for a future caller to reuse, and keeping
  // a stub that always returned null would only invite routing the
  // element again. Future analysis (#76) should build on the decoded
  // buffer in loadDecodedAudio() instead, which by construction
  // cannot disturb playback. No in-repo caller used the hook.
  window.ModmixxPlayer = {
    bindPlayers: bindPlayers,
    init: function(container) { rebindPage(container || document); },
    getActiveAudio: function() { return (currentTrack && audio && !audio.paused) ? audio : null; },
    getCurrentTrack: function() { return currentTrack; }
  };

  bindPinnedControls();
  bindPjax();

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function() {
      bindPlayers(document);
      restorePersisted();
    });
  } else {
    bindPlayers(document);
    restorePersisted();
  }
})();
