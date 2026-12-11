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
*/
(function() {
  'use strict';

  const boundPlayers = []; // { root, audio } for every enhanced player
  let activeAudio = null; // the one audio element allowed to be playing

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
    const announcer = root.querySelector('[data-player-announcer]');
    const errorBox = root.querySelector('[data-player-error]');
    const toggleLabel = root.querySelector('[data-player-toggle-label]');
    const waveform = root.querySelector('[data-player-waveform]');
    const waveformCanvas = waveform ? waveform.querySelector('[data-player-waveform-canvas]') : null;
    // The spectrogram now lives in the audio-analysis section below
    // the player (#94), outside this root, so fall back to the
    // id/aria-controls pairing the markup already declares
    // (spectrogram-<slug>, named by the toggle) to find this track's
    // graph and toggle. The in-root queries still run first, so a
    // player whose markup keeps them inside keeps working; feed and
    // profile players have neither and simply get nulls (#75).
    let spectrogram = root.querySelector('[data-player-spectrogram]');
    if (!spectrogram && root.dataset.trackSlug) {
      spectrogram = document.getElementById(`spectrogram-${root.dataset.trackSlug}`);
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
    let seeking = false;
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
    // Axis label inputs (#90): decoded duration/top frequency from
    // the columns the image was built from (see buildSpectrogramImage),
    // and the charcoal label colour read from --color-text alongside
    // the playhead colour, so labels follow the brand text colour.
    let spectrogramDuration = 0;
    let spectrogramMaxFreq = SPECTROGRAM_MAX_FREQ;
    let spectrogramLabelColor = '#24343c';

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
      // Hot pink for the played part (#89, the original waveform
      // colour), pale grey for the rest -- the unplayed tone the
      // waveform started with, kept flat (no alpha) on the clear
      // background the page shows through (see player.css).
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
        // Rounded (pill) ends; the radius is capped by the bar's own
        // width/height so a 2-3px bar still draws instead of failing.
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
      // Only a player that also owns a spectrogram (detail, #75)
      // retains the buffer; see loadDecodedAudio.
      loadDecodedAudio(streamUrl, !!(spectrogram && spectrogramCanvas)).then(function(decoded) {
        // Decoded to nothing (zero-length buffer): hide rather than
        // draw a fake flat line. Silence is different -- it decodes
        // to all-zero peaks and draws as minimal bars (see drawWaveform).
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

    // --- Spectrogram (static, #74; axes #90) -----------------------
    // The whole-track image is rendered once at column resolution
    // (columnCount x SPECTROGRAM_BANDS pixels) from the cached column
    // indices, then scaled to the plot area on every draw: a resize
    // or a playhead move is one drawImage plus the playhead line and
    // axis labels. The plot gives up insets for those labels (left
    // for frequency, bottom for time), so its timeline starts
    // SPECTROGRAM_AXIS_LEFT px right of the waveform's start -- the
    // canvas still spans the container's full width, which keeps the
    // offset to that one inset. This section never touches the
    // <audio> element -- no graph, no src -- so nothing here can
    // break or silence playback.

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
          // Band 0 is the lowest frequencies (bottom row); rows are
          // painted top-down over the column, so flip the axis.
          const y = SPECTROGRAM_BANDS - 1 - band;
          ctx.fillStyle = palette[columns.indices[column * SPECTROGRAM_BANDS + band] || 0];
          ctx.fillRect(column, y, 1, 1);
        }
      }
      return image;
    }

    function drawSpectrogram() {
      if (!spectrogram || !spectrogramCanvas || !spectrogramImage || !spectrogramEnabled) return;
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
      // Plot area inside the axis insets (#90): setting the image
      // into this rect (instead of the whole canvas) is what leaves
      // room for the frequency labels on the left and time labels
      // below, on every redraw including resizes.
      const plotLeft = SPECTROGRAM_AXIS_LEFT;
      const plotTop = SPECTROGRAM_AXIS_TOP;
      const plotWidth = Math.max(1, width - plotLeft - SPECTROGRAM_AXIS_RIGHT);
      const plotHeight = Math.max(1, height - plotTop - SPECTROGRAM_AXIS_BOTTOM);
      const plotRight = plotLeft + plotWidth;
      const plotBottom = plotTop + plotHeight;
      ctx.fillStyle = SPECTROGRAM_BACKGROUND;
      ctx.fillRect(0, 0, width, height);
      // Pale axis strips: the labels are charcoal (above), which
      // would vanish on the dark plot background, so the insets
      // themselves are painted page-white like a printed graph axis.
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, plotLeft, height);
      ctx.fillRect(0, plotBottom, width, height - plotBottom);
      // Crisp blocks rather than interpolation between columns.
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(spectrogramImage, plotLeft, plotTop, plotWidth, plotHeight);
      ctx.font = '11px system-ui, sans-serif';
      // Frequency axis: labels (and a faint gridline each) at the
      // log positions the bands were computed for, so a label sits
      // level with the frequencies it names. Labels above the
      // computed top frequency (a low sample rate caps it) are
      // skipped rather than drawn past the plot edge.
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
      // Time axis: start, midpoint and the decoded track length
      // (spectrogramDuration, from the buffer the image was built
      // from; the element's own duration is the fallback before
      // that decode lands).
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

    // Hiding is the whole cleanup: the image and its columns are
    // cheap to keep, and playback was never involved.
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
        // Reuse the waveform's lazy decode: this starts (or joins)
        // the shared fetch/decode and lets the waveform render too.
        // Awaiting it here is the only async step; the FFT/build
        // below is bounded synchronous work over at most ~600 columns.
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
        // Offline work failed: hide the canvas and leave playback
        // exactly as it was -- the element was never touched.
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
      drawSpectrogram();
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

    toggle.addEventListener('click', function() {
      if (audio.paused) {
        pauseOthers(audio);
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
      ensureWaveform();
      hideError();
      syncToggle();
      announce(announcer, `Playing ${title}`);
    });

    // No announce here: pausing another track to start a new one would
    // otherwise talk over the "Playing ..." message. The toggle click
    // above announces deliberate pauses.
    audio.addEventListener('pause', function() {
      if (activeAudio === audio) activeAudio = null;
      syncToggle();
    });

    audio.addEventListener('ended', function() {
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
    // A seek while the spectrogram is up only moves its playhead
    // (the static image does not change), so just redraw it here
    // rather than waiting for the next timeupdate tick.
    audio.addEventListener('seeked', function() {
      drawSpectrogram();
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

    syncToggle();
    syncTimes();
    syncMute();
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
    init: bindPlayers,
    getActiveAudio: function() { return activeAudio; }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function() { bindPlayers(document); });
  } else {
    bindPlayers(document);
  }
})();
