/*
  Custom audio player, shared by the feed, track detail and profile pages.

  - One controller (this file) binds every [data-audio-player] on the page,
    so feed.js only has to call bindPlayers() for cards it appends later.
  - Only one track plays at a time, whichever page surface started it.
  - Without JS the controls stay hidden and the native <audio> controls
    show instead; bindPlayer() adds .is-enhanced to swap them over.
  - Screen readers hear play/pause/seek/volume changes via each player's
    announcer, but never the running clock: timeupdate only moves the
    visible times and the seek slider's aria-valuetext.

  Web Audio / CORS note (checked against the live S3 bucket 2026-12-10):
  media is served from modmixx-v2-media.s3.eu-west-2.amazonaws.com with
  AWS_QUERYSTRING_AUTH=False (modmixx/settings.py) and the bucket answers
  an Origin preflight with "CORS is not enabled for this bucket" and no
  Access-Control-Allow-Origin header. A MediaElementAudioSourceNode fed
  cross-origin media without CORS produces silence, so routing playback
  through Web Audio would break every track. Playback is therefore driven
  by the <audio> element itself, which needs no CORS headers.

  The waveform (#27) therefore does not decode the <audio> element's
  media at all: it fetches the same-origin stream endpoint
  (data-audio-stream-url, served by Django from storage), decodes those
  bytes with an OfflineAudioContext, and reduces them to ~120 peaks
  cached per track. Playback and waveform decoding never share a path,
  so a decode failure cannot mute or stall a track.

  The spectrogram (#28) is the one place that does route playback
  through Web Audio, because an AnalyserNode can only read samples
  from a MediaElementSource. To dodge the CORS silence above, the
  first spectrogram toggle for a player fetches the same-origin
  stream as a blob, points the element at that blob URL, then builds
  element -> AnalyserNode -> GainNode (unity) -> destination. A
  MediaElementSource can only be created once per element, and once
  it exists the element's output is the graph's output, so a routed
  element keeps its blob src and its pass-through gain for its
  lifetime: toggling the spectrogram off only hides the canvas and
  stops its rAF loop. The blob URL is revoked and the graph
  disconnected only when the element leaves the DOM. Changing track
  here is pauseOthers(), whose pause handler stops the loop; the
  shared AudioContext is suspended on pagehide rather than closed,
  because closing it would strand every element's one-and-only
  source. If fetching the blob or building the graph fails before a
  source exists, the element's original src is restored and direct
  playback carries on without a spectrogram.
*/
(function() {
  'use strict';

  const RATES = [1, 1.25, 1.5, 2, 0.5, 0.75];
  const boundPlayers = []; // { root, audio } for every enhanced player
  let activeAudio = null; // the one audio element allowed to be playing

  // Web Audio analysis graph, created on first use. analysisSources maps
  // an element to its one-and-only MediaElementSource: creating a second
  // source for the same element throws, so it must be cached and reused.
  let analysisContext = null;
  let analysisDisabled = false;
  const analysisSources = new window.WeakMap();
  const analysisGraphs = new window.WeakMap(); // audio -> { context, source, gain, analyser }

  // Spectrogram players that have been enhanced, for the page-level
  // cleanup below: stop() cancels a player's rAF loop, teardown()
  // additionally disconnects its graph and revokes its blob URL. A
  // single MutationObserver watches for routed roots leaving the DOM
  // (teardown), instead of one observer per player.
  const spectrogramEntries = new Set();
  let spectrogramObserver = null;

  // Waveform peaks, cached by stream URL so each track is fetched and
  // decoded once per page however often it is (re-)rendered. The cache
  // holds the in-flight promise, so simultaneous players for one track
  // share a single fetch; failures are evicted so a later play retries.
  const peaksCache = new window.Map();
  const WAVEFORM_PEAKS = 120;

  // Spectrogram rendering: log-spaced frequency bands (bass at the
  // bottom) scrolling over the last SPECTROGRAM_WINDOW_SECONDS of
  // audio, newest column at the right-hand playhead. Frames are
  // throttled to SPECTROGRAM_MIN_FRAME_MS (~30fps) so the drawing
  // cannot starve playback on low-power devices.
  const SPECTROGRAM_FFT_SIZE = 2048;
  const SPECTROGRAM_WINDOW_SECONDS = 12;
  const SPECTROGRAM_MIN_FRAME_MS = 33;
  const SPECTROGRAM_MIN_FREQ = 20;
  const SPECTROGRAM_MAX_FREQ = 16000;
  const SPECTROGRAM_BANDS = 72;
  const SPECTROGRAM_BACKGROUND = '#0b0618';
  let spectrogramPalette = null;

  // 256-entry heat palette (dark violet -> magenta -> orange ->
  // yellow), built once and shared by every player: the values are
  // analyser bytes, so a lookup table is cheaper than interpolating
  // a gradient on every column of every frame.
  function spectrogramColors() {
    if (spectrogramPalette) return spectrogramPalette;
    const stops = [
      [11, 6, 24],
      [59, 15, 79],
      [181, 21, 158],
      [255, 133, 0],
      [255, 210, 63]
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

  // Pause everything except the given element. Keeps the other tracks'
  // position (the old feed player rewound them; pausing is enough to
  // satisfy "only one track plays at a time" and loses nothing).
  function pauseOthers(except) {
    boundPlayers.forEach(function(player) {
      if (player.audio !== except && !player.audio.paused) {
        player.audio.pause();
      }
    });
    // Native (unenhanced) players have no controls here, but if one is
    // somehow playing it should not run alongside an enhanced one.
    document.querySelectorAll('audio[data-audio-element]').forEach(function(audio) {
      if (audio !== except && !audio.paused) audio.pause();
    });
  }

  /*
    Build (once per element) the graph an element's output then runs
    through for its lifetime: source -> analyser -> gain -> destination.
    The analyser sits in the chain, not tapped off it, because a node
    that never reaches the destination may not be rendered at all; the
    gain is unity, so the chain is a pass-through apart from letting
    the analyser read samples. Returns { context, source, gain,
    analyser } or null when Web Audio cannot be used for this element.
    Null is the normal production path for direct (non-spectrogram)
    playback of S3 media, so callers treat it as "carry on", never as
    a playback failure.
  */
  function ensureAnalysisGraph(audio) {
    if (!audio) return null;
    const cachedGraph = analysisGraphs.get(audio);
    if (cachedGraph) {
      if (cachedGraph.context.state === 'suspended') {
        const resumed = cachedGraph.context.resume();
        if (resumed && resumed.catch) resumed.catch(function() {});
      }
      return cachedGraph;
    }
    if (analysisDisabled) return null;
    let source = null;
    let analyser = null;
    let gain = null;
    try {
      const AudioContextCtor = window.AudioContext || window.webkitAudioContext;
      if (!AudioContextCtor) {
        analysisDisabled = true;
        return null;
      }
      if (!analysisContext) analysisContext = new AudioContextCtor();
      if (analysisContext.state === 'suspended') {
        const resumed = analysisContext.resume();
        if (resumed && resumed.catch) resumed.catch(function() {});
      }
      // One MediaElementSource per element, ever: creating a second
      // throws. The WeakMap cache above is what makes that safe.
      source = analysisContext.createMediaElementSource(audio);
      analyser = analysisContext.createAnalyser();
      analyser.fftSize = SPECTROGRAM_FFT_SIZE;
      analyser.smoothingTimeConstant = 0.8;
      analyser.minDecibels = -90;
      analyser.maxDecibels = -30;
      gain = analysisContext.createGain();
      gain.gain.value = 1;
      source.connect(analyser);
      analyser.connect(gain);
      gain.connect(analysisContext.destination);
      const graph = { context: analysisContext, source: source, gain: gain, analyser: analyser };
      analysisGraphs.set(audio, graph);
      analysisSources.set(audio, graph);
      return graph;
    } catch {
      // A failure here is about this element (a second source, or an
      // unsupported src), not every element, so it must not disable
      // analysis page-wide. If a source was created it owns the
      // element's output now, so the only audible fallback is wiring
      // it straight to the destination (and caching that, so routing
      // knows not to restore the CORS-tainted original src, which
      // through any source is silence); leaving it unconnected would
      // mute the track just as surely.
      try {
        if (analyser) analyser.disconnect();
      } catch {
        // Not connected yet; nothing to undo.
      }
      try {
        if (gain) gain.disconnect();
      } catch {
        // Not connected yet; nothing to undo.
      }
      if (source && analysisContext) {
        try {
          source.connect(analysisContext.destination);
          analysisGraphs.set(audio, {
            context: analysisContext, source: source, gain: null, analyser: null
          });
        } catch {
          // Already connected; the cached partial graph still marks
          // this element as routed-through-Web-Audio.
          analysisGraphs.set(audio, {
            context: analysisContext, source: source, gain: null, analyser: null
          });
        }
      }
      return null;
    }
  }

  /*
    Lazily build the analysis graph for naturally same-origin media.
    Cross-origin media (the S3 case, see the header comment) returns
    null without creates: without CORS it would be silence. The
    spectrogram reaches this graph by first pointing the element at
    a same-origin blob URL (routeSpectrogram in bindPlayer), never by
    relaxing this check. If CORS is ever enabled on the bucket, this
    is the check to relax.
  */
  function ensureAnalysis(audio) {
    if (analysisDisabled || !audio) return null;
    if (analysisGraphs.get(audio)) return ensureAnalysisGraph(audio);
    try {
      const src = audio.currentSrc || audio.src || '';
      if (!src) return null;
      const url = new window.URL(src, window.location.href);
      if (url.origin !== window.location.origin) return null;
      return ensureAnalysisGraph(audio);
    } catch {
      return null;
    }
  }

  // Resolves once the element has metadata for its (new) src. The
  // timeout keeps a blob the browser cannot decode from hanging the
  // spectrogram toggle forever; routing treats a rejection like any
  // other failure and restores the original src.
  function waitForLoadedMetadata(audio) {
    return new Promise(function(resolve, reject) {
      if (audio.readyState >= 1) {
        resolve();
        return;
      }
      const timer = window.setTimeout(function() {
        cleanup();
        reject(new Error('Audio metadata did not load'));
      }, 15000);
      function cleanup() {
        window.clearTimeout(timer);
        audio.removeEventListener('loadedmetadata', onLoad);
        audio.removeEventListener('error', onError, true);
      }
      function onLoad() {
        cleanup();
        resolve();
      }
      function onError() {
        cleanup();
        reject(new Error('Audio metadata did not load'));
      }
      audio.addEventListener('loadedmetadata', onLoad);
      audio.addEventListener('error', onError, true);
    });
  }

  // Page leaving or hiding: stop every spectrogram loop and suspend
  // the shared context. Suspending, not closing: closing would strand
  // the sources of any elements still on the page (e.g. restored from
  // bfcache), and play/ensureAnalysis() resumes it on return.
  function stopAllSpectrograms() {
    spectrogramEntries.forEach(function(entry) {
      entry.stop();
    });
    if (analysisContext && analysisContext.state === 'running') {
      const suspended = analysisContext.suspend();
      if (suspended && suspended.catch) suspended.catch(function() {});
    }
  }

  // One observer for every routed player: a root that is no longer
  // connected is being discarded (feed cards are appended, never
  // moved, so removal is the only way this fires), and its graph and
  // blob URL can finally be released.
  function ensureSpectrogramObserver() {
    if (spectrogramObserver || !window.MutationObserver) return;
    spectrogramObserver = new window.MutationObserver(function() {
      window.Array.from(spectrogramEntries).forEach(function(entry) {
        if (!entry.root.isConnected) entry.teardown();
      });
    });
    const target = document.body || document.documentElement;
    if (target) spectrogramObserver.observe(target, { childList: true, subtree: true });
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

  // Fetch same-origin audio bytes and decode them to peaks (cached per
  // stream URL). The bytes come from Django's stream endpoint, not the
  // S3 media URL the <audio> element plays: fetch() of the S3 URL is
  // blocked by the missing CORS headers noted at the top of this file.
  // An OfflineAudioContext is used purely as a decoder -- decoding
  // there needs no user gesture, and nothing connects to an output, so
  // a suspended page-lifetime context can never stall it.
  function loadPeaks(streamUrl) {
    const cached = peaksCache.get(streamUrl);
    if (cached) return cached;
    const promise = (async function() {
      const OfflineCtor = window.OfflineAudioContext || window.webkitOfflineAudioContext;
      if (!OfflineCtor || !window.fetch) {
        throw new Error('Waveform decoding is not supported here');
      }
      const response = await window.fetch(streamUrl);
      if (!response.ok) throw new Error(`Audio stream request failed: ${response.status}`);
      const bytes = await response.arrayBuffer();
      const decoder = new OfflineCtor(1, 1, 44100);
      const buffer = await decoder.decodeAudioData(bytes);
      return computePeaks(buffer);
    })();
    peaksCache.set(streamUrl, promise);
    promise.catch(function() {
      peaksCache.delete(streamUrl);
    });
    return promise;
  }

  function bindPlayer(root) {
    if (!root || root.dataset.playerBound) return;
    const audio = root.querySelector('[data-audio-element]');
    const toggle = root.querySelector('[data-player-toggle]');
    if (!audio || !toggle) return; // leave native controls in place

    const seek = root.querySelector('[data-player-seek]');
    const elapsed = root.querySelector('[data-player-elapsed]');
    const remaining = root.querySelector('[data-player-remaining]');
    const muteButton = root.querySelector('[data-player-mute]');
    const volume = root.querySelector('[data-player-volume]');
    const rateButton = root.querySelector('[data-player-rate]');
    const announcer = root.querySelector('[data-player-announcer]');
    const errorBox = root.querySelector('[data-player-error]');
    const toggleLabel = root.querySelector('[data-player-toggle-label]');
    const waveform = root.querySelector('[data-player-waveform]');
    const waveformCanvas = waveform ? waveform.querySelector('[data-player-waveform-canvas]') : null;
    const spectrogram = root.querySelector('[data-player-spectrogram]');
    const spectrogramCanvas = spectrogram ? spectrogram.querySelector('[data-player-spectrogram-canvas]') : null;
    const spectrogramToggle = root.querySelector('[data-player-spectrogram-toggle]');
    const streamUrl = root.dataset.audioStreamUrl || '';
    const title = root.dataset.trackTitle || 'track';
    let seeking = false;
    let waveformPeaks = null;
    let waveformStarted = false;
    let waveformDragging = false;
    // Spectrogram state for this player. spectrogramGraph and
    // spectrogramObjectUrl, once set, are retained until the element
    // leaves the DOM (see teardownSpectrogram): a routed element
    // cannot go back to direct playback, so its blob must stay alive
    // for it to remain audible. Only tracks the user actually toggles
    // a spectrogram on for ever hold a blob.
    let spectrogramEnabled = false;
    let spectrogramGraph = null;
    let spectrogramRouting = null;
    let spectrogramObjectUrl = null;
    let spectrogramOriginalSrc = '';
    let spectrogramData = null;
    let spectrogramRafId = null;
    let spectrogramLastFrameAt = 0;
    let spectrogramLastTime = 0;
    let spectrogramResizeObserver = null;
    let spectrogramPlayheadColor = '#F82170';
    const spectrogramHistory = spectrogramCanvas ? document.createElement('canvas') : null;
    const spectrogramEntry = {
      root: root,
      stop: stopSpectrogramLoop,
      teardown: teardownSpectrogram
    };

    root.dataset.playerBound = '1';
    root.classList.add('is-enhanced');
    boundPlayers.push({ root: root, audio: audio });

    function showError() {
      // Covers files the browser cannot decode (audio.error / a source
      // with an unplayable type) and play() rejections. The element has
      // already failed on its own; this only explains it to the user.
      if (errorBox) {
        errorBox.textContent = 'This track could not be played. Your browser may not support the audio file.';
        errorBox.hidden = false;
      }
    }

    function hideError() {
      if (errorBox) errorBox.hidden = true;
    }

    // Draw the cached peaks, colouring the played portion by
    // currentTime/duration. The canvas backing store is sized in
    // device pixels and drawn in CSS pixels via setTransform, so bars
    // stay crisp (and the right size after a resize) on retina screens.
    // Called from syncTimes(), so the waveform follows the same
    // timeupdate cadence as the seek slider and gets no animation of
    // its own -- under reduced-motion there is nothing extra to stop.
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
      const duration = audio.duration;
      const progress = window.Number.isFinite(duration) && duration > 0
        ? (audio.currentTime || 0) / duration
        : 0;
      const playedX = progress * width;
      const styles = window.getComputedStyle(waveform);
      const playedColor = styles.getPropertyValue('--color-primary-pink').trim() || '#F82170';
      const slot = width / waveformPeaks.length;
      const barWidth = Math.max(1, slot * 0.6);
      for (let i = 0; i < waveformPeaks.length; i++) {
        const barHeight = Math.max(2, waveformPeaks[i] * (height - 8));
        const x = i * slot + (slot - barWidth) / 2;
        ctx.fillStyle = x + barWidth / 2 <= playedX ? playedColor : '#d9dee3';
        ctx.fillRect(x, (height - barHeight) / 2, barWidth, barHeight);
      }
      // Playhead at the exact edge of the played portion.
      ctx.fillStyle = playedColor;
      ctx.fillRect(Math.min(Math.max(playedX - 1, 0), width - 2), 0, 2, height);
    }

    // Waveform failure (stream 404, decode error, no Web Audio) hides
    // the waveform and nothing else: the seek slider remains the
    // single source of truth for position and keeps working.
    // waveformStarted resets so the next play retries the load.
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
    // observer at the bottom of bindPlayer, and the play handler) so
    // a long feed does not decode every track on page load.
    function ensureWaveform() {
      if (!waveform || !waveformCanvas || !streamUrl || waveformStarted) return;
      const AudioCtor = window.OfflineAudioContext || window.webkitOfflineAudioContext;
      if (!window.fetch || !AudioCtor) return; // unsupported: stay hidden
      waveformStarted = true;
      waveform.hidden = false;
      waveform.classList.add('is-loading');
      waveform.setAttribute('aria-busy', 'true');
      loadPeaks(streamUrl).then(function(peaks) {
        // Decoded to nothing (zero-length buffer): hide rather than
        // draw a fake flat line. Silence is different -- it decodes
        // to all-zero peaks and draws as minimal bars (see drawWaveform).
        if (!peaks.length) {
          hideWaveform();
          return;
        }
        waveformPeaks = peaks;
        waveform.classList.remove('is-loading');
        waveform.removeAttribute('aria-busy');
        drawWaveform();
      }).catch(function() {
        hideWaveform();
      });
    }

    // Waveform pointer position -> audio.currentTime. The seek slider
    // mirrors this via syncTimes(), so there is still one position.
    function seekWaveform(clientX) {
      if (!waveform) return;
      if (!window.Number.isFinite(audio.duration) || audio.duration <= 0) return;
      const rect = waveform.getBoundingClientRect();
      if (!rect.width) return;
      const ratio = Math.min(Math.max((clientX - rect.left) / rect.width, 0), 1);
      audio.currentTime = ratio * audio.duration;
      syncTimes();
    }

    // --- Spectrogram -------------------------------------------------
    // The history is kept on an offscreen canvas at device-pixel
    // size: each throttled frame shifts it left by the number of
    // pixels the playhead advanced and draws one new frequency
    // column at the right edge, then copies it to the visible canvas
    // and draws the playhead over the top (so the playhead is not
    // smeared into the history as it scrolls). Shifting is a single
    // drawImage; the only per-pixel-per-frame work is one column.

    function spectrogramSupported() {
      const AudioContextCtor = window.AudioContext || window.webkitAudioContext;
      return !!(spectrogram && spectrogramCanvas && streamUrl && window.fetch &&
        AudioContextCtor && window.URL && window.URL.createObjectURL);
    }

    function clearSpectrogramHistory() {
      if (!spectrogramHistory || !spectrogramHistory.width || !spectrogramHistory.height) return;
      const ctx = spectrogramHistory.getContext('2d');
      if (!ctx) return;
      ctx.fillStyle = SPECTROGRAM_BACKGROUND;
      ctx.fillRect(0, 0, spectrogramHistory.width, spectrogramHistory.height);
    }

    // Match both canvases to the container at device pixels, as
    // drawWaveform() does. A resize discards the history: columns at
    // the old pixel size cannot be stretched onto the new one
    // without blurring the frequency axis.
    function sizeSpectrogram() {
      if (!spectrogram || !spectrogramCanvas || !spectrogramHistory) return false;
      const width = spectrogram.clientWidth;
      const height = spectrogram.clientHeight;
      if (!width || !height) return false;
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      const pixelWidth = Math.round(width * ratio);
      const pixelHeight = Math.round(height * ratio);
      if (spectrogramCanvas.width !== pixelWidth || spectrogramCanvas.height !== pixelHeight) {
        spectrogramCanvas.width = pixelWidth;
        spectrogramCanvas.height = pixelHeight;
        spectrogramHistory.width = pixelWidth;
        spectrogramHistory.height = pixelHeight;
        clearSpectrogramHistory();
        const styles = window.getComputedStyle(spectrogram);
        spectrogramPlayheadColor = styles.getPropertyValue('--color-primary-pink').trim() || '#F82170';
      }
      return true;
    }

    function drawSpectrogramFrame() {
      if (!spectrogramCanvas || !spectrogramHistory) return;
      if (!sizeSpectrogram()) return;
      const ctx = spectrogramCanvas.getContext('2d');
      if (!ctx) return;
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.drawImage(spectrogramHistory, 0, 0);
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      const lineWidth = Math.max(1, Math.round(2 * ratio));
      ctx.fillStyle = spectrogramPlayheadColor;
      ctx.fillRect(spectrogramCanvas.width - lineWidth, 0, lineWidth, spectrogramCanvas.height);
    }

    function pushSpectrogramColumn() {
      if (!spectrogramGraph || !spectrogramGraph.analyser || !spectrogramData) return;
      if (!sizeSpectrogram()) return;
      const historyCtx = spectrogramHistory.getContext('2d');
      if (!historyCtx) return;
      const pixelWidth = spectrogramHistory.width;
      const pixelHeight = spectrogramHistory.height;
      if (!pixelWidth || !pixelHeight) return;
      spectrogramGraph.analyser.getByteFrequencyData(spectrogramData);
      const current = audio.currentTime || 0;
      let elapsed = current - spectrogramLastTime;
      if (elapsed < -0.05 || elapsed > 1) {
        // A seek, restart or stall: the old columns belong to another
        // point in the track. Drop them rather than drawing a smear
        // across the gap; new columns start at the playhead.
        clearSpectrogramHistory();
        elapsed = 0;
      }
      let dx = Math.round(elapsed * (pixelWidth / SPECTROGRAM_WINDOW_SECONDS));
      if (dx < 1) dx = 1;
      if (dx > pixelWidth) dx = pixelWidth;
      historyCtx.setTransform(1, 0, 0, 1, 0, 0);
      if (dx >= pixelWidth) {
        clearSpectrogramHistory();
      } else {
        historyCtx.drawImage(spectrogramHistory, -dx, 0);
      }
      historyCtx.fillStyle = SPECTROGRAM_BACKGROUND;
      historyCtx.fillRect(pixelWidth - dx, 0, dx, pixelHeight);
      const palette = spectrogramColors();
      const sampleRate = spectrogramGraph.context.sampleRate || 44100;
      const maxFreq = Math.min(SPECTROGRAM_MAX_FREQ, sampleRate / 2);
      const bandHeight = pixelHeight / SPECTROGRAM_BANDS;
      for (let band = 0; band < SPECTROGRAM_BANDS; band++) {
        // band 0 is the lowest frequencies (bottom row); rows are
        // painted top-down over the column, so flip the axis.
        const t = band / (SPECTROGRAM_BANDS - 1);
        const freq = SPECTROGRAM_MIN_FREQ * Math.pow(maxFreq / SPECTROGRAM_MIN_FREQ, t);
        let bin = Math.floor(freq * SPECTROGRAM_FFT_SIZE / sampleRate);
        if (bin < 1) bin = 1;
        if (bin >= spectrogramData.length) bin = spectrogramData.length - 1;
        historyCtx.fillStyle = palette[spectrogramData[bin] || 0];
        const y = pixelHeight - (band + 1) * bandHeight;
        historyCtx.fillRect(pixelWidth - dx, y, dx, bandHeight + 1);
      }
      spectrogramLastTime = current;
    }

    function spectrogramFrame(timestamp) {
      spectrogramRafId = null;
      if (!spectrogramEnabled || !spectrogramGraph || !spectrogramGraph.analyser) return;
      if (audio.paused || audio.ended) return; // the play handler restarts the loop
      if (!spectrogramLastFrameAt || timestamp - spectrogramLastFrameAt >= SPECTROGRAM_MIN_FRAME_MS) {
        spectrogramLastFrameAt = timestamp;
        pushSpectrogramColumn();
        drawSpectrogramFrame();
      }
      spectrogramRafId = window.requestAnimationFrame(spectrogramFrame);
    }

    function startSpectrogramLoop() {
      if (spectrogramRafId !== null || !spectrogramEnabled || !spectrogramGraph || !spectrogramGraph.analyser) return;
      spectrogramLastFrameAt = 0;
      spectrogramLastTime = audio.currentTime || 0;
      spectrogramRafId = window.requestAnimationFrame(spectrogramFrame);
    }

    function stopSpectrogramLoop() {
      if (spectrogramRafId !== null) {
        window.cancelAnimationFrame(spectrogramRafId);
        spectrogramRafId = null;
      }
      spectrogramLastFrameAt = 0;
    }

    function setSpectrogramToggle(on) {
      if (!spectrogramToggle) return;
      spectrogramToggle.setAttribute('aria-pressed', on ? 'true' : 'false');
      spectrogramToggle.setAttribute('aria-label', `${on ? 'Hide' : 'Show'} spectrogram for ${title}`);
    }

    // Toggle off is deliberately shallow: hide the canvas and stop
    // the loop, but keep the blob src and the pass-through graph (see
    // the header comment on why a routed element cannot go back).
    // Playback continues through the unity gain either way.
    function hideSpectrogram() {
      spectrogramEnabled = false;
      stopSpectrogramLoop();
      if (spectrogram) spectrogram.hidden = true;
      setSpectrogramToggle(false);
    }

    // Full release, used only when this player leaves the DOM: after
    // that the element is discarded, so disconnecting its graph and
    // revoking its blob cannot silence anything still playing.
    function teardownSpectrogram() {
      stopSpectrogramLoop();
      if (spectrogramResizeObserver) {
        spectrogramResizeObserver.disconnect();
        spectrogramResizeObserver = null;
      }
      if (spectrogramGraph) {
        try {
          if (spectrogramGraph.analyser) spectrogramGraph.analyser.disconnect();
          if (spectrogramGraph.gain) spectrogramGraph.gain.disconnect();
          if (spectrogramGraph.source) spectrogramGraph.source.disconnect();
        } catch {
          // A node may already be disconnected; the rest still go.
        }
        spectrogramGraph = null;
      }
      analysisGraphs.delete(audio);
      analysisSources.delete(audio);
      spectrogramData = null;
      spectrogramRouting = null;
      if (spectrogramObjectUrl) {
        window.URL.revokeObjectURL(spectrogramObjectUrl);
        spectrogramObjectUrl = null;
      }
      spectrogramEnabled = false;
      spectrogramEntries.delete(spectrogramEntry);
    }

    function ensureSpectrogramResizeObserver() {
      if (spectrogramResizeObserver || !spectrogram || !('ResizeObserver' in window)) return;
      spectrogramResizeObserver = new window.ResizeObserver(function() {
        drawSpectrogramFrame();
      });
      spectrogramResizeObserver.observe(spectrogram);
    }

    // Point the element at a same-origin blob of the stream and
    // build its analysis graph on that. The graph is created only
    // after metadata loads for the blob src, so the element never
    // plays a frame through a source built on the cross-origin S3
    // media. Position and playing state are saved across the swap
    // and restored once the graph is in place. Any failure before a
    // graph exists restores the original src and rethrows: direct
    // playback is untouched, only the spectrogram is unavailable.
    function routeSpectrogram() {
      if (spectrogramGraph) return Promise.resolve(spectrogramGraph);
      if (spectrogramRouting) return spectrogramRouting;
      const wasPlaying = !audio.paused && !audio.ended;
      const savedTime = audio.currentTime || 0;
      spectrogramRouting = (async function() {
        let objectUrl = '';
        let swapped = false;
        try {
          const response = await window.fetch(streamUrl);
          if (!response.ok) throw new Error(`Audio stream request failed: ${response.status}`);
          const blob = await response.blob();
          if (!spectrogramEnabled) return null; // toggled off mid-fetch: nothing swapped yet
          const sourceElement = audio.querySelector('source');
          spectrogramOriginalSrc = audio.currentSrc || (sourceElement ? sourceElement.src : '') || audio.src || '';
          objectUrl = window.URL.createObjectURL(blob);
          audio.src = objectUrl;
          swapped = true;
          await waitForLoadedMetadata(audio);
          const graph = ensureAnalysisGraph(audio);
          if (!graph || !graph.analyser) throw new Error('Spectrogram graph is not available here');
          spectrogramGraph = graph;
          spectrogramObjectUrl = objectUrl;
          spectrogramData = new window.Uint8Array(graph.analyser.frequencyBinCount);
          if (window.Number.isFinite(audio.duration) && savedTime > 0) {
            try {
              audio.currentTime = Math.min(savedTime, audio.duration);
            } catch {
              // Seeking to the saved position is best-effort; starting
              // from the top beats failing the whole spectrogram.
            }
          }
          spectrogramLastTime = audio.currentTime || 0;
          if (graph.context.state === 'suspended') {
            const resumed = graph.context.resume();
            if (resumed && resumed.catch) resumed.catch(function() {});
          }
          // Resume even if the spectrogram was toggled off mid-route:
          // the src swap paused the element, and leaving it paused
          // would silently stop a track the user only asked to hide
          // a canvas on. The graph is a pass-through either way.
          if (wasPlaying) {
            pauseOthers(audio);
            const attempt = audio.play();
            if (attempt && attempt.catch) {
              attempt.catch(function(err) {
                if (err && err.name === 'AbortError') return;
                if (err && err.name === 'NotAllowedError') {
                  announce(announcer, `Press Play to continue ${title}`);
                } else {
                  showError();
                }
              });
            }
          }
          return graph;
        } catch (error) {
          // Restore the original src only when no source was created
          // for this element: with one, the element's output is the
          // graph's, and the S3 src through it would be silence.
          if (swapped && objectUrl && !spectrogramObjectUrl && analysisGraphs.get(audio)) {
            // A partial graph exists (see ensureAnalysisGraph): the
            // element stays on its blob through it, so keep the URL
            // reference for teardown to revoke.
            spectrogramObjectUrl = objectUrl;
          }
          if (swapped && !spectrogramGraph && !analysisGraphs.get(audio)) {
            if (objectUrl) window.URL.revokeObjectURL(objectUrl);
            if (spectrogramOriginalSrc) {
              audio.src = spectrogramOriginalSrc;
            } else {
              audio.removeAttribute('src');
            }
            waitForLoadedMetadata(audio).then(function() {
              if (window.Number.isFinite(audio.duration) && savedTime > 0) {
                try {
                  audio.currentTime = Math.min(savedTime, audio.duration);
                } catch {
                  // Best-effort position restore, as above.
                }
              }
              if (wasPlaying) {
                const attempt = audio.play();
                if (attempt && attempt.catch) {
                  attempt.catch(function() {});
                }
              }
            }).catch(function() {});
          }
          throw error;
        } finally {
          spectrogramRouting = null;
        }
      })();
      return spectrogramRouting;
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
      sizeSpectrogram();
      drawSpectrogramFrame();
      try {
        const graph = await routeSpectrogram();
        if (!spectrogramEnabled) return; // toggled off while routing
        if (!graph) {
          hideSpectrogram();
          announce(announcer, `Spectrogram is not available for ${title}`);
          return;
        }
        ensureSpectrogramResizeObserver();
        spectrogramLastTime = audio.currentTime || 0;
        clearSpectrogramHistory();
        drawSpectrogramFrame();
        if (!audio.paused && !audio.ended) startSpectrogramLoop();
        announce(announcer, `Spectrogram on for ${title}`);
      } catch {
        if (!spectrogramEnabled) return;
        hideSpectrogram();
        announce(announcer, `Spectrogram is not available for ${title}`);
      }
    }

    function syncToggle() {
      const playing = !audio.paused && !audio.ended;
      root.classList.toggle('is-playing', playing);
      toggle.setAttribute('aria-pressed', playing ? 'true' : 'false');
      toggle.setAttribute('aria-label', `${playing ? 'Pause' : 'Play'} ${title}`);
      if (toggleLabel) toggleLabel.textContent = playing ? 'Pause' : 'Play';
    }

    function syncTimes() {
      const duration = audio.duration;
      const current = audio.currentTime || 0;
      if (elapsed) elapsed.textContent = formatTime(current);
      if (remaining) {
        remaining.textContent = window.Number.isFinite(duration) ? `-${formatTime(duration - current)}` : '-0:00';
      }
      if (seek) {
        if (!seeking && window.Number.isFinite(duration) && duration > 0) {
          seek.value = String((current / duration) * 100);
        }
        seek.setAttribute('aria-valuetext', `${formatTime(current)} of ${formatTime(duration)}`);
      }
      drawWaveform();
    }

    function syncMute() {
      const effectiveMuted = audio.muted || audio.volume === 0;
      root.classList.toggle('is-muted', effectiveMuted);
      if (muteButton) {
        muteButton.setAttribute('aria-pressed', effectiveMuted ? 'true' : 'false');
        muteButton.setAttribute('aria-label', `${effectiveMuted ? 'Unmute' : 'Mute'} ${title}`);
      }
      if (volume) {
        volume.value = String(audio.volume);
        volume.setAttribute('aria-valuetext', audio.muted ? 'Muted' : `${Math.round(audio.volume * 100)} percent`);
      }
    }

    function syncRate() {
      if (!rateButton) return;
      rateButton.textContent = `${audio.playbackRate}x`;
      rateButton.setAttribute('aria-label', `Playback speed for ${title}, currently ${audio.playbackRate}x. Activate to change speed`);
    }

    toggle.addEventListener('click', function() {
      if (audio.paused) {
        pauseOthers(audio);
        ensureAnalysis(audio);
        const attempt = audio.play();
        if (attempt && attempt.catch) {
          attempt.catch(function(err) {
            // AbortError just means pause() interrupted play(); the
            // pause handler already updated the UI for that case.
            if (err && err.name !== 'AbortError') showError();
          });
        }
      } else {
        audio.pause();
        announce(announcer, `Paused ${title} at ${formatTime(audio.currentTime)}`);
      }
    });

    audio.addEventListener('play', function() {
      activeAudio = audio;
      pauseOthers(audio);
      ensureAnalysis(audio);
      ensureWaveform();
      if (spectrogramEnabled && spectrogramGraph) startSpectrogramLoop();
      hideError();
      syncToggle();
      announce(announcer, `Playing ${title}`);
    });

    // No announce here: pausing another track to start a new one would
    // otherwise talk over the "Playing ..." message. The toggle click
    // above announces deliberate pauses.
    audio.addEventListener('pause', function() {
      if (activeAudio === audio) activeAudio = null;
      // Pausing (including pauseOthers() switching tracks) freezes
      // the spectrogram on its last frame; the play handler restarts
      // the loop, so no rAF burns while nothing is playing.
      stopSpectrogramLoop();
      syncToggle();
    });

    audio.addEventListener('ended', function() {
      stopSpectrogramLoop();
      syncToggle();
      syncTimes();
      announce(announcer, `Finished ${title}`);
    });

    // Capture phase so a failing <source> counts too: the error event
    // lands on the source element in most browsers, not on <audio>.
    audio.addEventListener('error', function() {
      showError();
      syncToggle();
    }, true);

    audio.addEventListener('loadedmetadata', syncTimes);
    audio.addEventListener('durationchange', syncTimes);
    // A seek while the spectrogram is up (slider, waveform drag, or
    // the route restore) invalidates the scrolled columns: clear
    // them here rather than only catching the jump on the next frame.
    audio.addEventListener('seeked', function() {
      if (!spectrogramEnabled) return;
      spectrogramLastTime = audio.currentTime || 0;
      clearSpectrogramHistory();
      drawSpectrogramFrame();
    });
    audio.addEventListener('timeupdate', function() {
      if (!seeking) syncTimes();
    });

    if (seek) {
      seek.addEventListener('input', function() {
        seeking = true;
        if (window.Number.isFinite(audio.duration) && audio.duration > 0) {
          audio.currentTime = (parseFloat(seek.value) / 100) * audio.duration;
        }
        syncTimes();
      });
      // 'change' fires once when the slider is released / keys settle,
      // which is the point worth announcing. Arrow-key seeks announce
      // the same way, without spamming on every timeupdate tick.
      seek.addEventListener('change', function() {
        seeking = false;
        syncTimes();
        announce(announcer, `At ${formatTime(audio.currentTime)} of ${formatTime(audio.duration)}`);
      });
    }

    if (volume) {
      volume.addEventListener('input', function() {
        audio.volume = parseFloat(volume.value);
        if (audio.muted && audio.volume > 0) audio.muted = false;
        syncMute();
      });
      volume.addEventListener('change', function() {
        announce(announcer, audio.muted ? `Muted ${title}` : `Volume ${Math.round(audio.volume * 100)} percent`);
      });
    }

    if (muteButton) {
      muteButton.addEventListener('click', function() {
        audio.muted = !audio.muted;
        syncMute();
        announce(announcer, audio.muted ? `Muted ${title}` : `Unmuted ${title}`);
      });
    }

    if (rateButton) {
      rateButton.addEventListener('click', function() {
        const current = RATES.indexOf(audio.playbackRate);
        const next = RATES[(current + 1) % RATES.length];
        audio.playbackRate = next;
        syncRate();
        announce(announcer, `Playback speed ${next}x`);
      });
    }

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
      // Click or drag on the waveform seeks, mirroring the slider:
      // `seeking` holds syncTimes() off the slider while dragging,
      // and the release announces the new position once. Pointer
      // capture keeps the drag alive outside the element. The seek
      // slider stays the keyboard path; the waveform is aria-hidden
      // in the markup (the canvas is decorative) so assistive tech
      // is not offered a second, keyboard-inaccessible slider.
      waveform.addEventListener('pointerdown', function(event) {
        waveformDragging = true;
        seeking = true;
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
        seeking = false;
        syncTimes();
        announce(announcer, `At ${formatTime(audio.currentTime)} of ${formatTime(audio.duration)}`);
      }
      waveform.addEventListener('pointerup', endWaveformDrag);
      waveform.addEventListener('pointercancel', endWaveformDrag);

      // Redraw at the new size whenever the container itself changes
      // (window resize, card reflow); drawWaveform() no-ops until
      // peaks have loaded, so this is cheap before that.
      if ('ResizeObserver' in window) {
        new window.ResizeObserver(function() { drawWaveform(); }).observe(waveform);
      } else {
        window.addEventListener('resize', drawWaveform);
      }

      // Lazy decode: start when this player first approaches the
      // viewport (the play handler above is the other trigger, and
      // the fallback where IntersectionObserver is unavailable), so
      // binding a long feed does not fetch every track at page load.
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

    // Register for page-level cleanup (rAF stop on pagehide, graph
    // teardown when this root leaves the DOM) from the first moment
    // the player is bound; teardown is a no-op until a spectrogram
    // has actually been routed for this element.
    if (spectrogram && spectrogramCanvas) {
      spectrogramEntries.add(spectrogramEntry);
      ensureSpectrogramObserver();
    }

    syncToggle();
    syncTimes();
    syncMute();
    syncRate();
  }

  // Bind every player under root (or the whole page), skipping any that
  // are already bound. feed.js calls this after appending new cards.
  function bindPlayers(root) {
    const scope = root || document;
    if (scope.matches && scope.matches('[data-audio-player]')) bindPlayer(scope);
    if (scope.querySelectorAll) {
      scope.querySelectorAll('[data-audio-player]:not([data-player-bound])').forEach(bindPlayer);
    }
  }

  // Internal hook for analysis work: getAnalysisContext(audio)
  // returns the element's { context, source, gain, analyser } graph
  // (building it for same-origin media via ensureAnalysis()), or null
  // when Web Audio cannot be used for that element (the normal case
  // for our S3 media before spectrogram routing). Callers must handle
  // null by carrying on without analysis data. The waveform (#27)
  // does not use this graph: it fetches same-origin stream bytes and
  // decodes them itself (loadPeaks above), keeping waveform peaks
  // independent of element playback. The spectrogram (#28) is the
  // graph's consumer, via routeSpectrogram() in bindPlayer.
  window.ModmixxPlayer = {
    bindPlayers: bindPlayers,
    init: bindPlayers,
    getAnalysisContext: ensureAnalysis,
    getActiveAudio: function() { return activeAudio; }
  };

  // Page-level spectrogram cleanup: no rAF loop outlives the page,
  // and the shared context is suspended (not closed -- closing would
  // strand routed elements restored from bfcache) when hidden or
  // unloading. Returning to the page resumes it via play handlers.
  window.addEventListener('pagehide', stopAllSpectrograms);
  window.addEventListener('beforeunload', stopAllSpectrograms);
  document.addEventListener('visibilitychange', function() {
    if (!document.hidden) return;
    spectrogramEntries.forEach(function(entry) {
      entry.stop();
    });
  });

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function() { bindPlayers(document); });
  } else {
    bindPlayers(document);
  }
})();
