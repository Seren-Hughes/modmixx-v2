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
  The analysis education tools (#76: EQ energy by band, stereo
  width, loudness/headroom) are sibling panels of the spectrogram
  in that same below-player section. They are computed lazily, on
  first toggle, from the buffer loadDecodedAudio() already retains
  for the detail page, by pure helpers (analyseEQ/analyseStereo/
  analyseLoudness on channel Float32Arrays, exposed as
  window.ModmixxPlayerAnalysis) with thin DOM rendering in
  bindPlayer(). EQ reuses the spectrogram's FFT tables and hop
  instead of a second FFT. Like the spectrogram they never touch
  the <audio> element: a decode or analysis failure hides the
  panel and leaves playback exactly as it was.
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

  // ONE muted brand ramp shared by every analysis visualiser
  // (#117, the spectrogram's #94 palette generalised): silence and
  // low energy stay in deep plum-charcoal (#211B24, the canvas
  // background -- near the --color-text family so quiet areas recede
  // instead of carrying colour), then muted mauve #7A3E54 -> dusty
  // raspberry #A64D54 -> softened coral #CC7858 -> warm sand #E0BA78
  // as energy rises. WHY desaturated/darkened: the stops derive from
  // the brand pink/orange/purple but pulled down so large coloured
  // areas recede and only peaks/high energy carry the brighter coral
  // or sand -- full-strength brand colour over a 240px graph read
  // garish. Axis strips/labels stay charcoal on pale (#90) so text
  // never fights the ramp. The six stops stretch the dark end over
  // more of the range for the same reason. brandPalette() builds the
  // 256-entry lookup once (indices are the 0..255 magnitude steps
  // computeSpectrogramColumns() produces, cheaper than interpolating
  // per cell); brandColor(fraction, alpha) interpolates the same
  // stops for the graphs that colour by a continuous value (EQ bar
  // heights via the lookup, stereo points and the loudness timeline
  // via brandColor). Waveform colours are deliberately not on this
  // ramp: the hot-pink played portion is owner-approved (#89).
  const ANALYSIS_BRAND_STOPS = [
    [33, 27, 36],
    [74, 44, 62],
    [122, 62, 84],
    [166, 77, 84],
    [204, 120, 88],
    [224, 186, 120]
  ];

  function interpolateBrandStop(fraction) {
    const clamped = Math.min(Math.max(fraction, 0), 1);
    const scaled = clamped * (ANALYSIS_BRAND_STOPS.length - 1);
    const index = Math.min(Math.floor(scaled), ANALYSIS_BRAND_STOPS.length - 2);
    const part = scaled - index;
    const from = ANALYSIS_BRAND_STOPS[index];
    const to = ANALYSIS_BRAND_STOPS[index + 1];
    return [
      Math.round(from[0] + (to[0] - from[0]) * part),
      Math.round(from[1] + (to[1] - from[1]) * part),
      Math.round(from[2] + (to[2] - from[2]) * part)
    ];
  }

  function brandPalette() {
    if (spectrogramPalette) return spectrogramPalette;
    spectrogramPalette = [];
    for (let i = 0; i < 256; i++) {
      const rgb = interpolateBrandStop(i / 255);
      spectrogramPalette.push(`rgb(${rgb[0]},${rgb[1]},${rgb[2]})`);
    }
    return spectrogramPalette;
  }

  function brandColor(fraction, alpha) {
    const rgb = interpolateBrandStop(window.Number.isFinite(fraction) ? fraction : 0);
    if (alpha === undefined) return `rgb(${rgb[0]},${rgb[1]},${rgb[2]})`;
    return `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${alpha})`;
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

  // --- Analysis education tools (#76) ----------------------------------
  // Pure helpers over channel Float32Arrays (no DOM, no <audio>), so
  // synthetic signals can be fed through them in Node via
  // window.ModmixxPlayerAnalysis (assigned at the bottom of this
  // file). The browser adapter is channelsFromBuffer(); rendering in
  // bindPlayer() is deliberately thin and only formats results.

  // EQ bands for the long-term average spectrum. WHY these edges:
  // they are the conventional learner-facing ranges (sub bass through
  // presence/brilliance) and they tile 20Hz-16kHz with no gaps, so
  // the band percentages sum to 100% of the measured energy.
  const ANALYSIS_EQ_BANDS = [
    { name: 'Sub bass', low: 20, high: 60 },
    { name: 'Bass', low: 60, high: 250 },
    { name: 'Low mids', low: 250, high: 500 },
    { name: 'Mids', low: 500, high: 2000 },
    { name: 'Upper mids', low: 2000, high: 4000 },
    { name: 'Presence', low: 4000, high: 6000 },
    { name: 'Brilliance', low: 6000, high: 16000 }
  ];

  // Mono mixdown (average of channels) shared by the spectrogram and
  // EQ: one timeline/spectrum, and a hard-panned part stays visible
  // in its time slot instead of vanishing from an L-only view.
  function monoMixdown(channels) {
    const length = channels.length ? channels[0].length : 0;
    const mono = new Float32Array(length);
    channels.forEach(function(data) {
      const count = Math.min(length, data.length);
      for (let i = 0; i < count; i++) mono[i] += data[i] / channels.length;
    });
    return mono;
  }

  // Frame hop shared by the spectrogram columns and the EQ average:
  // at least SPECTROGRAM_MIN_HOP, growing so long tracks stay near
  // SPECTROGRAM_MAX_COLUMNS frames (the FFT-work cap).
  function spectrumHop(length) {
    return Math.max(
      SPECTROGRAM_MIN_HOP,
      Math.ceil(length / SPECTROGRAM_MAX_COLUMNS)
    );
  }

  // AudioBuffer -> channel arrays for the pure helpers. Buffers from
  // decodeAudioData always have equal-length channels; the helpers
  // still guard short reads.
  function channelsFromBuffer(buffer) {
    const channels = [];
    if (!buffer || !buffer.numberOfChannels) return channels;
    for (let ch = 0; ch < buffer.numberOfChannels; ch++) {
      channels.push(buffer.getChannelData(ch));
    }
    return channels;
  }

  // The newer visualiser helpers take either channel arrays (like
  // analyseEQ) or an AudioBuffer(-like) object, so a Node test can
  // pass whichever shape it already built. Both reduce to channels.
  function channelsFromSource(source) {
    if (!source) return [];
    if (Array.isArray(source)) return source;
    if (typeof source.getChannelData === 'function') return channelsFromBuffer(source);
    return [];
  }

  // Long-term average spectrum power per FFT bin, summed over every
  // frame of the mono mixdown (the same FFT/hop the spectrogram and
  // analyseEQ use). One shared pass keeps the seven-band figures and
  // the spectrum graph (#108) describing the same average, instead
  // of two FFT passes that could drift apart.
  function averageSpectrumPower(channels) {
    if (!channels || !channels.length) return null;
    const mono = monoMixdown(channels);
    const length = mono.length;
    if (!length) return null;
    const tables = spectrogramFftTables();
    const size = SPECTROGRAM_FFT_SIZE;
    const hop = spectrumHop(length);
    const power = new Float64Array(size / 2);
    const re = new Float32Array(size);
    const im = new Float32Array(size);
    for (let start = 0; start < length; start += hop) {
      for (let i = 0; i < size; i++) {
        const index = start + i;
        re[i] = index < length ? mono[index] * tables.window[i] : 0;
        im[i] = 0;
      }
      fftInPlace(re, im, tables);
      for (let bin = 1; bin < size / 2; bin++) {
        power[bin] += re[bin] * re[bin] + im[bin] * im[bin];
      }
    }
    return power;
  }

  // Spectrum analyser bars (#108): ~28 log-spaced bars across the
  // same 20Hz-16kHz range as the seven EQ bands. WHY log spacing and
  // this many bars: pitch is perceived logarithmically, so equal
  // bars per octave (roughly three per octave here) show the shape a
  // learner recognises, while 28 is enough detail to read without
  // turning the hover readout into noise. Each bar carries its edge
  // frequencies, summed bin power as `energy`, and that energy as a
  // `share` (0..1) / `percent` (0..100) of all bar energy -- the
  // shares sum to the whole track's measured energy by construction
  // (total is the sum of the bars themselves).
  const ANALYSIS_SPECTRUM_BARS = 28;

  function analyseSpectrumBars(source, sampleRateArg) {
    const channels = channelsFromSource(source);
    const sampleRate = sampleRateArg > 0 ? sampleRateArg : (source && source.sampleRate) || 0;
    if (!channels.length || !(sampleRate > 0)) return [];
    const power = averageSpectrumPower(channels);
    if (!power) return [];
    const size = SPECTROGRAM_FFT_SIZE;
    const maxFreq = Math.min(SPECTROGRAM_MAX_FREQ, sampleRate / 2);
    if (maxFreq <= SPECTROGRAM_MIN_FREQ) return [];
    const ratio = maxFreq / SPECTROGRAM_MIN_FREQ;
    const energies = new Float64Array(ANALYSIS_SPECTRUM_BARS);
    const edges = [];
    for (let bar = 0; bar <= ANALYSIS_SPECTRUM_BARS; bar++) {
      edges.push(SPECTROGRAM_MIN_FREQ * Math.pow(ratio, bar / ANALYSIS_SPECTRUM_BARS));
    }
    for (let bar = 0; bar < ANALYSIS_SPECTRUM_BARS; bar++) {
      let lowBin = Math.max(1, Math.floor((edges[bar] * size) / sampleRate));
      let highBin = Math.ceil((edges[bar + 1] * size) / sampleRate);
      if (lowBin > size / 2 - 1) lowBin = size / 2 - 1;
      if (highBin <= lowBin) highBin = lowBin + 1;
      if (highBin > size / 2) highBin = size / 2;
      let energy = 0;
      for (let bin = lowBin; bin < highBin; bin++) energy += power[bin];
      energies[bar] = energy;
    }
    let total = 0;
    energies.forEach(function(energy) { total += energy; });
    // Array.from first: a typed-array .map would coerce each bar
    // object back to a number and hand the renderer empty bars.
    return Array.from(energies).map(function(energy, bar) {
      const fromHz = edges[bar];
      const toHz = edges[bar + 1];
      const centre = Math.sqrt(fromHz * toHz);
      // The bar's coarse band name (by its centre) prefixes the hover
      // readout; the exact edges are in fromHz/toHz, so a bar sitting
      // on a band boundary is still described honestly.
      let label = ANALYSIS_EQ_BANDS[ANALYSIS_EQ_BANDS.length - 1].name;
      ANALYSIS_EQ_BANDS.forEach(function(band) {
        if (centre >= band.low && centre < band.high) label = band.name;
      });
      const share = total > 0 ? energy / total : 0;
      return {
        label: label,
        name: label,
        fromHz: fromHz,
        toHz: toHz,
        low: fromHz,
        high: toHz,
        energy: energy,
        share: share,
        percent: share * 100
      };
    });
  }

  function emptyEqResult() {
    return {
      bands: ANALYSIS_EQ_BANDS.map(function(band) {
        return { name: band.name, low: band.low, high: band.high, percent: 0 };
      }),
      silent: true,
      strongest: null,
      weakest: null,
      tip: 'This track is silent or empty, so there is no EQ energy to show.'
    };
  }

  // Long-term average spectrum grouped into ANALYSIS_EQ_BANDS. Uses
  // the spectrogram's own machinery (2048-point FFT, Hann window via
  // spectrogramFftTables()/fftInPlace(), same hop) over a mono
  // mixdown, summing bin power (magnitude squared) over every frame,
  // then reports each band's share of the total band energy (20Hz-
  // 16kHz; energy outside that range, DC included, is not counted).
  function analyseEQ(channels, sampleRate) {
    if (!channels || !channels.length || !(sampleRate > 0)) return emptyEqResult();
    // Shared average-power pass (see averageSpectrumPower): the
    // seven bands below and the spectrum bars group the same sums.
    const power = averageSpectrumPower(channels);
    if (!power) return emptyEqResult();
    const size = SPECTROGRAM_FFT_SIZE;
    const energies = ANALYSIS_EQ_BANDS.map(function(band) {
      const high = Math.min(band.high, sampleRate / 2);
      let lowBin = Math.max(1, Math.floor((band.low * size) / sampleRate));
      let highBin = Math.ceil((high * size) / sampleRate);
      if (lowBin > size / 2 - 1) lowBin = size / 2 - 1;
      if (highBin <= lowBin) highBin = lowBin + 1;
      if (highBin > size / 2) highBin = size / 2;
      let energy = 0;
      for (let bin = lowBin; bin < highBin; bin++) energy += power[bin];
      return energy;
    });
    let total = 0;
    energies.forEach(function(energy) { total += energy; });
    if (!(total > 0) || !window.Number.isFinite(total)) return emptyEqResult();
    const bands = ANALYSIS_EQ_BANDS.map(function(band, i) {
      return {
        name: band.name,
        low: band.low,
        high: band.high,
        percent: (energies[i] / total) * 100
      };
    });
    let strongest = bands[0];
    let weakest = bands[0];
    bands.forEach(function(band) {
      if (band.percent > strongest.percent) strongest = band;
      if (band.percent < weakest.percent) weakest = band;
    });
    // WHY these tip thresholds: seven bands share 100%, so an even
    // spread is ~14% per band. 40% is roughly triple that -- one
    // region carrying the track, worth naming. 1% over a whole
    // track is near-absent for a whole band. Between the two, the
    // quietest/loudest pair is the honest one-line summary.
    let tip;
    if (strongest.percent >= 40) {
      tip = `Most of this track's energy sits in ${strongest.name.toLowerCase()} (${strongest.percent.toFixed(1)}%).`;
    } else if (weakest.percent <= 1) {
      tip = `Very little energy sits in ${weakest.name.toLowerCase()} (${weakest.percent.toFixed(1)}%), so that range barely contributes.`;
    } else if (strongest.percent < 20 && weakest.percent >= 5) {
      tip = 'Energy is spread fairly evenly across the bands.';
    } else {
      tip = `${weakest.name} is the quietest band (${weakest.percent.toFixed(1)}%), while ${strongest.name.toLowerCase()} carries the most (${strongest.percent.toFixed(1)}%).`;
    }
    return { bands: bands, silent: false, strongest: strongest, weakest: weakest, tip: tip };
  }

  function channelRms(data, length) {
    let sumSq = 0;
    for (let i = 0; i < length; i++) sumSq += data[i] * data[i];
    return length ? Math.sqrt(sumSq / length) : 0;
  }

  // Stereo image from the first two channels: Pearson correlation
  // between L and R (means removed, so a DC offset cannot fake a
  // correlation), per-channel RMS, and the left share of the total
  // RMS as the balance. A single-channel track is reported as mono
  // with no correlation/balance rather than inventing a right side.
  // WHY these width cut-offs: correlation near 1 means the channels
  // are nearly identical (centred, little width); near 0 they are
  // uncorrelated (wide); negative means they partly cancel when
  // summed to mono (the warning case). 0.3/0.8 split that range into
  // the plain words learners get: very wide / wide / mono-centred.
  function analyseStereo(channels) {
    const silentTip = 'This track is silent or empty, so there is no stereo image to describe.';
    const silent = {
      mono: true, silent: true, correlation: null,
      leftRms: 0, rightRms: null, leftPercent: null, rightPercent: null,
      description: 'Silence or empty', outOfPhase: false, tip: silentTip
    };
    if (!channels || !channels.length) return silent;
    const left = channels[0];
    if (channels.length === 1) {
      const rms = channelRms(left, left.length);
      if (!(rms > 0)) return silent;
      return {
        mono: true, silent: false, correlation: null,
        leftRms: rms, rightRms: null, leftPercent: null, rightPercent: null,
        description: 'Mono', outOfPhase: false,
        tip: 'This is a mono track: one centred channel, with no left/right width.'
      };
    }
    const right = channels[1];
    const length = Math.min(left.length, right.length);
    if (!length) return silent;
    let sumL = 0;
    let sumR = 0;
    let sumSqL = 0;
    let sumSqR = 0;
    let sumLR = 0;
    for (let i = 0; i < length; i++) {
      const l = left[i];
      const r = right[i];
      sumL += l;
      sumR += r;
      sumSqL += l * l;
      sumSqR += r * r;
      sumLR += l * r;
    }
    const leftRms = Math.sqrt(sumSqL / length);
    const rightRms = Math.sqrt(sumSqR / length);
    if (!(leftRms > 0) && !(rightRms > 0)) {
      return {
        mono: false, silent: true, correlation: null,
        leftRms: 0, rightRms: 0, leftPercent: null, rightPercent: null,
        description: 'Silence or empty', outOfPhase: false, tip: silentTip
      };
    }
    const meanL = sumL / length;
    const meanR = sumR / length;
    const varL = sumSqL - length * meanL * meanL;
    const varR = sumSqR - length * meanR * meanR;
    const cov = sumLR - length * meanL * meanR;
    let correlation = null;
    if (varL > 0 && varR > 0) {
      // Clamped: floating-point sums can land a hair outside [-1, 1]
      // for identical/opposite signals, which would read as a bug.
      correlation = Math.max(-1, Math.min(1, cov / Math.sqrt(varL * varR)));
    }
    const leftPercent = (leftRms / (leftRms + rightRms)) * 100;
    const rightPercent = 100 - leftPercent;
    let description;
    let tip;
    if (correlation !== null && correlation < 0) {
      description = 'Out of phase';
      tip = 'Out-of-phase warning: the channels partly cancel, so this may sound thin or disappear in mono.';
    } else if (correlation === null) {
      description = rightRms === 0 ? 'Left only' : 'Right only';
      tip = 'Only one channel carries signal, so there is no stereo width.';
    } else if (correlation < 0.3) {
      description = 'Very wide';
      tip = 'The channels are very different, which gives a very wide stereo image.';
    } else if (correlation < 0.8) {
      description = 'Wide';
      tip = 'The channels differ enough to give a wide stereo image.';
    } else {
      description = 'Mono / centred';
      tip = 'The channels are nearly identical, so the image sits in the centre with little width.';
    }
    // A strong lean is more useful to a learner than the width word,
    // unless the out-of-phase warning already took the tip slot.
    // 65/35 is the point where the lean is obvious without a meter.
    if (description !== 'Out of phase' && (leftPercent >= 65 || leftPercent <= 35)) {
      tip = leftPercent >= 65
        ? `The balance leans left (left ${leftPercent.toFixed(1)}%, right ${rightPercent.toFixed(1)}%).`
        : `The balance leans right (left ${leftPercent.toFixed(1)}%, right ${rightPercent.toFixed(1)}%).`;
    }
    return {
      mono: false, silent: false, correlation: correlation,
      leftRms: leftRms, rightRms: rightRms,
      leftPercent: leftPercent, rightPercent: rightPercent,
      description: description, outOfPhase: correlation !== null && correlation < 0,
      tip: tip
    };
  }

  // Vectorscope snapshot points (#109) for the stereo visualiser:
  // sampled (L, R) pairs rotated into mid/side coordinates,
  // x = L - R (side: horizontal, 0 in the centre for mono) and
  // y = L + R (mid: vertical, up is louder mono). WHY rotate: a raw
  // L/R scatter hides width, while this rotation puts mono on the
  // vertical centre line and width as horizontal spread -- the
  // picture Ozone's stereo imager shows, so a learner can read
  // "centred" versus "wide" off the shape. Striding to at most
  // maxPoints samples keeps a long track's plot a density snapshot
  // rather than millions of overdrawn dots. A single channel is
  // duplicated (x = 0 everywhere); opposite polarity (R = -L) gives
  // y = 0 with the widest x, the horizontal extreme.
  const STEREO_SNAPSHOT_DEFAULT_POINTS = 30000;

  function stereoSnapshotPoints(source, maxPoints) {
    const channels = channelsFromSource(source);
    if (!channels.length) return [];
    const left = channels[0];
    const right = channels.length > 1 ? channels[1] : left;
    const length = Math.min(left.length, right.length);
    if (!length) return [];
    const target = maxPoints > 0 ? Math.floor(maxPoints) : STEREO_SNAPSHOT_DEFAULT_POINTS;
    const step = Math.max(1, Math.ceil(length / target));
    const points = [];
    for (let i = 0; i < length; i += step) {
      points.push({ x: left[i] - right[i], y: left[i] + right[i] });
    }
    return points;
  }

  // Loudness/headroom, pooled over every channel's samples rather
  // than a mono mixdown: summing channels first would let
  // out-of-phase L/R cancel and understate both numbers, while
  // pooling reports the levels as stored. RMS here is a plain average
  // level in dBFS, not LUFS -- streaming loudness applies K-weighting
  // and gating that this readout deliberately does not, hence the
  // "Average level (RMS)" label and disclaimer in the panel.
  function analyseLoudness(channels) {
    const silent = {
      silent: true, peakDb: null, rmsDb: null, crestDb: null, headroomDb: null,
      tip: 'This track is silent or empty, so there are no levels to show.'
    };
    if (!channels || !channels.length) return silent;
    let peak = 0;
    let sumSq = 0;
    let samples = 0;
    channels.forEach(function(data) {
      for (let i = 0; i < data.length; i++) {
        const value = Math.abs(data[i]);
        if (value > peak) peak = value;
        sumSq += data[i] * data[i];
        samples++;
      }
    });
    if (!samples || !(peak > 0)) return silent;
    const rms = Math.sqrt(sumSq / samples);
    const peakDb = 20 * Math.log10(peak);
    const rmsDb = 20 * Math.log10(rms);
    const crestDb = peakDb - rmsDb;
    const headroomDb = -peakDb;
    // WHY these tip thresholds: under 1 dB of headroom the peaks sit
    // essentially at the ceiling, where clipping/distortion risk
    // lives. A crest under 6 dB means peaks barely rise above the
    // average (heavily compressed, consistently loud); over 14 dB
    // the quiet-to-loud swing is large (dynamic). Between them the
    // track is neither squashed nor unusually wide-ranging.
    let tip;
    if (headroomDb < 1) {
      tip = `Peaks sit almost at 0 dB, with only ${headroomDb.toFixed(1)} dB of headroom, so loud parts may clip.`;
    } else if (crestDb < 6) {
      tip = `The gap between peaks and average is small (crest ${crestDb.toFixed(1)} dB), which suggests heavily compressed, consistently loud audio.`;
    } else if (crestDb > 14) {
      tip = `The gap between peaks and average is large (crest ${crestDb.toFixed(1)} dB), so quiet and loud parts differ a lot and the track feels dynamic.`;
    } else {
      tip = `There is ${headroomDb.toFixed(1)} dB of headroom above the peaks, with dynamics between compressed and wide open.`;
    }
    return {
      silent: false, peak: peak, rms: rms,
      peakDb: peakDb, rmsDb: rmsDb, crestDb: crestDb, headroomDb: headroomDb,
      tip: tip
    };
  }

  // Horizontal loudness meter fractions (#109): where the RMS fill,
  // the peak marker and the headroom segment sit on a -48dB..0dB
  // scale. WHY a straight dB scale with a -48 floor: the ticks the
  // meter draws (0, -6, -12, -24, -48) are the markings a learner
  // reads meters by, and a linear-in-dB position puts exactly those
  // ticks at 100%, 87.5%, 75%, 50% and 0% of the track, so the tick
  // labels and the bar widths can never disagree. Values below the
  // floor (or missing, for silence) clamp to the left edge; values
  // above 0 clamp to the right, so a slightly-over-0 peak still
  // draws a full meter instead of overflowing it.
  const LOUDNESS_METER_FLOOR_DB = -48;

  function loudnessMeterFractions(peakDb, rmsDb) {
    function fraction(db) {
      if (typeof db !== 'number' || !window.Number.isFinite(db)) return 0;
      const value = (db - LOUDNESS_METER_FLOOR_DB) / -LOUDNESS_METER_FLOOR_DB;
      return Math.min(1, Math.max(0, value));
    }
    const peakFraction = fraction(peakDb);
    const rmsFraction = fraction(rmsDb);
    return {
      peak: peakFraction,
      rms: rmsFraction,
      headroom: 1 - peakFraction,
      peakFraction: peakFraction,
      rmsFraction: rmsFraction,
      headroomFraction: 1 - peakFraction
    };
  }

  // Loudness over time (#116): per-segment RMS/peak (in dBFS) across
  // the track timeline, from a mono mixdown so a hard-panned passage
  // still shows at its moment. WHY ~120 columns from 0.25s windows:
  // the graph is read at panel width, so more columns than pixels
  // would just alias, while 0.25s is short enough that a quiet
  // intro or a loud chorus still reads as its own block; the count
  // caps at 120 for long tracks (windows widen) and a short track
  // gets fewer, wider windows rather than hundreds of noisy ones.
  // Accepts an AudioBuffer(-like) or channel arrays like the other
  // newer helpers; the browser feeds the retained decoded buffer.
  // Silent segments report null levels (the same convention as
  // analyseLoudness' silent result) and the renderer draws them at
  // the -48dB floor.
  const LOUDNESS_TIMELINE_MAX_SEGMENTS = 120;
  const LOUDNESS_TIMELINE_WINDOW_SECONDS = 0.25;

  function loudnessTimeline(source, sampleRateArg) {
    const channels = channelsFromSource(source);
    const sampleRate = sampleRateArg > 0 ? sampleRateArg : (source && source.sampleRate) || 0;
    if (!channels.length || !(sampleRate > 0)) return [];
    const mono = monoMixdown(channels);
    const length = mono.length;
    if (!length) return [];
    const duration = length / sampleRate;
    const segmentCount = Math.max(
      1,
      Math.min(
        LOUDNESS_TIMELINE_MAX_SEGMENTS,
        Math.ceil(duration / LOUDNESS_TIMELINE_WINDOW_SECONDS)
      )
    );
    const samplesPerSegment = Math.ceil(length / segmentCount);
    const segments = [];
    for (let segment = 0; segment < segmentCount; segment++) {
      const startSample = segment * samplesPerSegment;
      if (startSample >= length) break;
      const endSample = Math.min(startSample + samplesPerSegment, length);
      let peak = 0;
      let sumSq = 0;
      for (let i = startSample; i < endSample; i++) {
        const value = mono[i];
        const magnitude = Math.abs(value);
        if (magnitude > peak) peak = magnitude;
        sumSq += value * value;
      }
      const count = endSample - startSample;
      const rms = count ? Math.sqrt(sumSq / count) : 0;
      segments.push({
        startSeconds: startSample / sampleRate,
        rmsDb: rms > 0 ? 20 * Math.log10(rms) : null,
        peakDb: peak > 0 ? 20 * Math.log10(peak) : null
      });
    }
    return segments;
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
    const mono = monoMixdown(channelsFromBuffer(buffer));
    const hop = spectrumHop(length);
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
    if (cached) {
      if (retainBuffer === false) return cached;
      // A buffer-retaining caller (detail spectrogram/analysis,
      // #76) must not be served a bufferless entry cached by a
      // feed/profile root for the same track before a PJAX swap to
      // the detail page: that entry decoded fine, it just discarded
      // the buffer. Re-decode once, retaining, instead of reporting
      // the track unavailable. Rejections propagate as before.
      return cached.then(function(decoded) {
        if (decoded.buffer) return decoded;
        decodedCache.delete(streamUrl);
        return loadDecodedAudio(streamUrl, true);
      });
    }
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
    // Analysis panels (#76): siblings of the spectrogram in the
    // below-player section, found by the same slug/id pairing (they
    // live outside this root). Feed/profile roots have none, so
    // analysisPanels stays empty there and nothing binds.
    const ANALYSIS_LABELS = { eq: 'EQ analysis', stereo: 'Stereo width', loudness: 'Loudness and headroom' };
    const analysisPanels = {};
    ['eq', 'stereo', 'loudness'].forEach(function(kind) {
      const panel = slug ? document.getElementById(`analysis-${kind}-${slug}`) : null;
      if (!panel) return;
      const toggle = document.querySelector(
        `[data-player-analysis-toggle="${kind}"][aria-controls="${panel.id}"]`
      );
      const body = panel.querySelector('[data-analysis-body]');
      if (toggle && body) {
        analysisPanels[kind] = { toggle: toggle, panel: panel, body: body, enabled: false, rendered: false };
        if (kind === 'eq') {
          // Spectrum graph (#108) with hover tooltip (#115): static
          // canvas/wrapper/tooltip in the panel, outside
          // [data-analysis-body] so rendering the tip text into the
          // body never clears the graph. The readout hook is the
          // visually-hidden aria-live mirror of the tooltip text.
          analysisPanels[kind].spectrumWrap = panel.querySelector('[data-analysis-spectrum]');
          analysisPanels[kind].spectrumCanvas = panel.querySelector('[data-analysis-spectrum-canvas]');
          analysisPanels[kind].spectrumTooltip = panel.querySelector('[data-spectrum-tooltip]');
          analysisPanels[kind].spectrumReadout = panel.querySelector('[data-spectrum-readout]');
          analysisPanels[kind].spectrumBars = null;
          analysisPanels[kind].spectrumBands = null;
          analysisPanels[kind].spectrumSelected = -1;
          analysisPanels[kind].spectrumMaxFreq = SPECTROGRAM_MAX_FREQ;
          analysisPanels[kind].spectrumLabelColor = '#24343c';
          analysisPanels[kind].spectrumResizeObserver = null;
        }
        if (kind === 'stereo') {
          // Vectorscope canvas (#109): static in the panel, outside
          // the body the numeric readouts render into.
          analysisPanels[kind].stereoWrap = panel.querySelector('[data-analysis-stereo]');
          analysisPanels[kind].stereoCanvas = panel.querySelector('[data-analysis-stereo-canvas]');
          analysisPanels[kind].stereoPoints = null;
          analysisPanels[kind].stereoResizeObserver = null;
        }
        if (kind === 'loudness') {
          // Meter skeleton (#109) plus the loudness-over-time strip
          // (#116): static track/scale/labels and canvas in the
          // panel; the renderer only fills widths, values and the
          // timeline in.
          analysisPanels[kind].meterWrap = panel.querySelector('[data-loudness-meter]');
          analysisPanels[kind].meterTrack = panel.querySelector('[data-loudness-meter-track]');
          analysisPanels[kind].meterFill = panel.querySelector('[data-loudness-meter-fill]');
          analysisPanels[kind].meterPeak = panel.querySelector('[data-loudness-meter-peak]');
          analysisPanels[kind].meterHeadroom = panel.querySelector('[data-loudness-meter-headroom]');
          analysisPanels[kind].meterPeakLabel = panel.querySelector('[data-loudness-meter-peak-label]');
          analysisPanels[kind].meterHeadroomLabel = panel.querySelector('[data-loudness-meter-headroom-label]');
          analysisPanels[kind].timelineWrap = panel.querySelector('[data-loudness-timeline]');
          analysisPanels[kind].timelineCanvas = panel.querySelector('[data-loudness-timeline-canvas]');
          analysisPanels[kind].timelineSegments = null;
          analysisPanels[kind].timelineDuration = 0;
          analysisPanels[kind].timelineLabelColor = '#24343c';
          analysisPanels[kind].timelinePlayheadColor = '#F82170';
          analysisPanels[kind].timelineResizeObserver = null;
        }
      }
    });
    const hasAnalysisPanels = Object.keys(analysisPanels).length > 0;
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
      // Detail-page analysis panels (#76) retain the buffer for
      // the same reason the spectrogram does, so the first decode
      // here is never cached without one.
      loadDecodedAudio(streamUrl, !!(spectrogram && spectrogramCanvas) || hasAnalysisPanels).then(function(decoded) {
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
      const palette = brandPalette();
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
      // aria-expanded, like the other analysis toggles (#107): the
      // spectrogram collapses/expands a panel, it is not a press toggle.
      spectrogramToggle.setAttribute('aria-expanded', on ? 'true' : 'false');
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

    function analysisElement(tag, className, text) {
      const element = document.createElement(tag);
      if (className) element.className = className;
      if (text !== undefined) element.textContent = text;
      return element;
    }

    function renderAnalysisMessage(entry, text) {
      entry.body.textContent = '';
      entry.body.appendChild(analysisElement('p', 'audio-analysis__note', text));
    }

    // --- Spectrum analyser graph (#108) with hover tooltip (#115) --
    // Canvas bars for the long-term average spectrum, on the shared
    // muted brand ramp (#117) so it reads as the same family as the
    // spectrogram, not a rainbow EQ.
    // WHY dB bar heights: averaged bin power spans decades between
    // the lowest and highest bands, so linear heights would leave
    // everything above the bass as slivers. Heights are therefore
    // 10*log10(energy/loudest-bar-energy) over a -60dB floor --
    // relative shape normalised to the loudest bar at full height,
    // not an absolute SPL reading. The tooltip still reports each
    // bar's linear share of energy (and its parent seven-band
    // total), so the % figures are not the dB heights.
    // WHY the band details live in the tooltip (#115): the old
    // seven-band list under the graph duplicated the graph in text
    // and pushed the tip down the panel; folding each bar's range,
    // share and parent-band total into its tooltip puts the figure
    // next to the bar it describes, and the visually-hidden live
    // readout carries the same text to screen readers.
    const SPECTRUM_AXIS_BOTTOM = 22;
    const SPECTRUM_AXIS_TOP = 8;
    const SPECTRUM_AXIS_SIDE = 6;

    function fitAnalysisCanvas(canvas) {
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      if (!width || !height) return null;
      const ctx = canvas.getContext('2d');
      if (!ctx) return null;
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      const pixelWidth = Math.round(width * ratio);
      const pixelHeight = Math.round(height * ratio);
      if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
        canvas.width = pixelWidth;
        canvas.height = pixelHeight;
      }
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      return { ctx: ctx, width: width, height: height };
    }

    function formatSpectrumFreq(hz) {
      if (hz >= 1000) return `${(hz / 1000).toFixed(hz >= 10000 ? 0 : 1)} kHz`;
      return `${Math.round(hz)} Hz`;
    }

    function spectrumTooltipText(entry, bar) {
      const range = `${formatSpectrumFreq(bar.fromHz)} - ${formatSpectrumFreq(bar.toHz)}`;
      const shareLine = `${bar.percent.toFixed(1)}% of energy`;
      let bandLine = `${bar.label}`;
      const bands = entry ? entry.spectrumBands : null;
      if (bands) {
        for (let i = 0; i < bands.length; i++) {
          if (bands[i].name === bar.label) {
            bandLine = `${bar.label} total ${bands[i].percent.toFixed(1)}%`;
            break;
          }
        }
      }
      return `${range}\n${shareLine}\n${bandLine}`;
    }

    function positionSpectrumTooltip(entry, index) {
      const tooltip = entry.spectrumTooltip;
      const wrap = entry.spectrumWrap;
      const canvas = entry.spectrumCanvas;
      if (!tooltip || !wrap || !canvas || !entry.spectrumBars || index < 0) return;
      const wrapWidth = wrap.clientWidth;
      const wrapHeight = wrap.clientHeight;
      const tooltipWidth = tooltip.offsetWidth;
      const tooltipHeight = tooltip.offsetHeight;
      if (!wrapWidth || !tooltipWidth) return;
      const plot = spectrumPlotGeometry(entry, canvas.clientWidth, canvas.clientHeight);
      const slot = plot.width / entry.spectrumBars.length;
      const centreX = plot.left + (index + 0.5) * slot;
      // Clamp inside the wrapper horizontally so a bar at either
      // edge cannot push its tooltip outside the rounded box.
      let left = centreX - tooltipWidth / 2;
      left = Math.min(Math.max(left, 4), Math.max(4, wrapWidth - tooltipWidth - 4));
      // Sit above the bar where there is room; the centre of a tall
      // bar is near the top, so clamp to the wrapper instead.
      let top = plot.top + 4;
      // Bar fraction mirrors drawSpectrum's dB height so the tooltip
      // tracks the bar it describes without a second measurement.
      let maxEnergy = 0;
      entry.spectrumBars.forEach(function(bar) {
        if (bar.energy > maxEnergy) maxEnergy = bar.energy;
      });
      const bar = entry.spectrumBars[index];
      if (maxEnergy > 0 && bar && bar.energy > 0) {
        let db = 10 * Math.log10(bar.energy / maxEnergy);
        if (db < -60) db = -60;
        const barTop = plot.bottom - ((db + 60) / 60) * plot.height;
        top = Math.max(4, barTop - tooltipHeight - 6);
      }
      if (wrapHeight && tooltipHeight) {
        top = Math.min(top, Math.max(4, wrapHeight - tooltipHeight - 4));
      }
      tooltip.style.left = `${left}px`;
      tooltip.style.top = `${top}px`;
    }

    function spectrumPlotGeometry(entry, width, height) {
      const plotLeft = SPECTRUM_AXIS_SIDE;
      const plotTop = SPECTRUM_AXIS_TOP;
      const plotWidth = Math.max(1, width - plotLeft - SPECTRUM_AXIS_SIDE);
      const plotHeight = Math.max(1, height - plotTop - SPECTRUM_AXIS_BOTTOM);
      return {
        left: plotLeft,
        top: plotTop,
        width: plotWidth,
        height: plotHeight,
        right: plotLeft + plotWidth,
        bottom: plotTop + plotHeight
      };
    }

    function drawSpectrum(entry) {
      if (!entry || !entry.spectrumCanvas || !entry.spectrumBars || !entry.spectrumBars.length) return;
      const sized = fitAnalysisCanvas(entry.spectrumCanvas);
      if (!sized) return;
      const ctx = sized.ctx;
      const width = sized.width;
      const height = sized.height;
      const bars = entry.spectrumBars;
      const palette = brandPalette();
      let maxEnergy = 0;
      bars.forEach(function(bar) {
        if (bar.energy > maxEnergy) maxEnergy = bar.energy;
      });
      const plot = spectrumPlotGeometry(entry, width, height);
      ctx.fillStyle = SPECTROGRAM_BACKGROUND;
      ctx.fillRect(0, 0, width, height);
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, plot.bottom, width, height - plot.bottom);
      const slot = plot.width / bars.length;
      const barWidth = Math.max(1, slot * 0.7);
      bars.forEach(function(bar, index) {
        let fraction = 0;
        if (maxEnergy > 0 && bar.energy > 0) {
          let db = 10 * Math.log10(bar.energy / maxEnergy);
          if (db < -60) db = -60;
          fraction = (db + 60) / 60;
        }
        let barHeight = fraction * plot.height;
        if (bar.energy > 0 && barHeight < 2) barHeight = 2;
        const x = plot.left + index * slot + (slot - barWidth) / 2;
        const y = plot.bottom - barHeight;
        // Palette floor at index 70 keeps even the quietest audible
        // bar in the mauve range instead of blending into the plum
        // background; only the loudest bar reaches the sand end.
        // The selected bar keeps full saturation while the rest dim
        // (#115), so the tooltip's bar stays identifiable at a glance.
        ctx.globalAlpha = entry.spectrumSelected >= 0 && index !== entry.spectrumSelected ? 0.35 : 1;
        ctx.fillStyle = palette[Math.min(255, Math.round(70 + fraction * 185))];
        ctx.fillRect(x, y, barWidth, barHeight);
        ctx.globalAlpha = 1;
        if (index === entry.spectrumSelected) {
          ctx.strokeStyle = '#ffffff';
          ctx.lineWidth = 2;
          ctx.strokeRect(x - 1, y - 1, barWidth + 2, barHeight + 2);
        }
      });
      // The 0 line: bar bottoms sit on it, so it stays a calm axis
      // rather than another grid the bars compete with.
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.35)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(plot.left, plot.bottom - 0.5);
      ctx.lineTo(plot.right, plot.bottom - 0.5);
      ctx.stroke();
      const maxFreq = entry.spectrumMaxFreq || SPECTROGRAM_MAX_FREQ;
      const logRange = Math.log(maxFreq / SPECTROGRAM_MIN_FREQ);
      ctx.font = '11px system-ui, sans-serif';
      ctx.fillStyle = entry.spectrumLabelColor || '#24343c';
      ctx.textBaseline = 'middle';
      [[20, '20Hz'], [100, '100Hz'], [1000, '1kHz'], [10000, '10kHz']].forEach(function(labelEntry) {
        const freq = labelEntry[0];
        if (freq > maxFreq) return;
        const x = plot.left + (Math.log(freq / SPECTROGRAM_MIN_FREQ) / logRange) * plot.width;
        ctx.textAlign = freq === 20 ? 'left' : (freq === 10000 ? 'right' : 'center');
        ctx.fillText(labelEntry[1], x, plot.bottom + SPECTRUM_AXIS_BOTTOM / 2);
      });
    }

    function setSpectrumSelection(entry, index) {
      entry.spectrumSelected = index;
      const bar = index >= 0 && entry.spectrumBars ? entry.spectrumBars[index] : null;
      const text = bar ? spectrumTooltipText(entry, bar) : '';
      if (entry.spectrumReadout) {
        // Visually-hidden live mirror (#115): screen readers get the
        // tooltip's figures without a permanent readout line.
        entry.spectrumReadout.textContent = text.split('\n').join('. ');
      }
      if (entry.spectrumTooltip) {
        if (bar) {
          entry.spectrumTooltip.textContent = text;
          entry.spectrumTooltip.hidden = false;
          positionSpectrumTooltip(entry, index);
        } else {
          entry.spectrumTooltip.hidden = true;
          entry.spectrumTooltip.textContent = '';
        }
      }
      drawSpectrum(entry);
    }

    function spectrumBarAt(entry, clientX, clientY) {
      if (!entry.spectrumCanvas || !entry.spectrumBars || !entry.spectrumBars.length) return -1;
      const rect = entry.spectrumCanvas.getBoundingClientRect();
      const x = clientX - rect.left;
      const y = clientY - rect.top;
      const plot = spectrumPlotGeometry(entry, entry.spectrumCanvas.clientWidth, entry.spectrumCanvas.clientHeight);
      if (x < plot.left || x >= plot.right || y < plot.top || y > plot.bottom) return -1;
      const index = Math.floor((x - plot.left) / (plot.width / entry.spectrumBars.length));
      return Math.min(Math.max(index, 0), entry.spectrumBars.length - 1);
    }

    function bindSpectrumInteraction(entry) {
      if (entry.spectrumBound || !entry.spectrumCanvas) return;
      entry.spectrumBound = true;
      function selectAt(event) {
        const index = spectrumBarAt(entry, event.clientX, event.clientY);
        if (index !== entry.spectrumSelected) setSpectrumSelection(entry, index);
      }
      entry.spectrumCanvas.addEventListener('pointermove', selectAt);
      // Pointerdown covers touch taps (pointermove alone may be
      // swallowed once the browser takes over the gesture to scroll);
      // a second touch tap on the same bar dismisses its tooltip.
      entry.spectrumCanvas.addEventListener('pointerdown', function(event) {
        const index = spectrumBarAt(entry, event.clientX, event.clientY);
        if (event.pointerType && event.pointerType !== 'mouse' && index >= 0 && index === entry.spectrumSelected) {
          setSpectrumSelection(entry, -1);
          return;
        }
        selectAt(event);
      });
      entry.spectrumCanvas.addEventListener('pointerleave', function() {
        if (entry.spectrumSelected !== -1) setSpectrumSelection(entry, -1);
      });
      if (entry.spectrumWrap) {
        entry.spectrumWrap.addEventListener('keydown', function(event) {
          if (!entry.spectrumBars || !entry.spectrumBars.length) return;
          const last = entry.spectrumBars.length - 1;
          let next = entry.spectrumSelected;
          if (event.key === 'ArrowRight') next = next < 0 ? 0 : Math.min(next + 1, last);
          else if (event.key === 'ArrowLeft') next = next < 0 ? last : Math.max(next - 1, 0);
          else if (event.key === 'Home') next = 0;
          else if (event.key === 'End') next = last;
          else return;
          event.preventDefault();
          setSpectrumSelection(entry, next);
        });
        if (!entry.spectrumResizeObserver && 'ResizeObserver' in window) {
          entry.spectrumResizeObserver = new window.ResizeObserver(function() {
            drawSpectrum(entry);
            if (entry.spectrumSelected >= 0) positionSpectrumTooltip(entry, entry.spectrumSelected);
          });
          entry.spectrumResizeObserver.observe(entry.spectrumWrap);
        }
      }
    }

    // The seven-band figures no longer render as a list under the
    // graph (#115): each bar's tooltip carries its parent band's
    // combined share, and the visually-hidden live readout mirrors
    // the same text for screen readers. Only the one-line tip stays
    // in the body as the always-readable summary.
    function renderEqAnalysis(result, spectrumBars) {
      const entry = analysisPanels.eq;
      if (!entry) return;
      if (result.silent) {
        if (entry.spectrumWrap) entry.spectrumWrap.hidden = true;
        if (entry.spectrumReadout) entry.spectrumReadout.hidden = true;
        if (entry.spectrumTooltip) entry.spectrumTooltip.hidden = true;
        entry.spectrumBars = null;
        entry.spectrumBands = null;
        entry.spectrumSelected = -1;
        renderAnalysisMessage(entry, result.tip);
        return;
      }
      if (entry.spectrumWrap) entry.spectrumWrap.hidden = false;
      if (entry.spectrumReadout) {
        entry.spectrumReadout.hidden = false;
        entry.spectrumReadout.textContent = '';
      }
      if (entry.spectrumTooltip) entry.spectrumTooltip.hidden = true;
      entry.spectrumBars = spectrumBars && spectrumBars.length ? spectrumBars : null;
      entry.spectrumBands = result.bands && result.bands.length ? result.bands : null;
      entry.spectrumSelected = -1;
      if (entry.spectrumBars) {
        entry.spectrumMaxFreq = entry.spectrumBars[entry.spectrumBars.length - 1].toHz || SPECTROGRAM_MAX_FREQ;
      }
      if (entry.spectrumWrap) {
        const styles = window.getComputedStyle(entry.spectrumWrap);
        entry.spectrumLabelColor = styles.getPropertyValue('--color-text').trim() || '#24343c';
      }
      entry.body.textContent = '';
      entry.body.appendChild(analysisElement('p', 'audio-analysis__tip', result.tip));
      if (entry.spectrumBars) {
        bindSpectrumInteraction(entry);
        drawSpectrum(entry);
      }
    }

    // Vectorscope snapshot (#109): the sampled points from
    // stereoSnapshotPoints() plotted as x=(L-R), y=(L+R) -- centre
    // is silence, the vertical line is mono, horizontal spread is
    // width, and the diagonals are one channel falling silent.
    // Points use the shared brand ramp's mid-stop at low alpha
    // (#117) on a white plot with a faint charcoal grid, so repeated
    // samples build up density where the track spends its time,
    // which is what makes the average image readable at a glance.
    // Scaling is relative to the loudest sampled point (the plot
    // fills the box for any track level); the correlation and
    // balance figures under it carry the absolute description.
    function drawStereo(entry) {
      if (!entry || !entry.stereoCanvas || !entry.stereoPoints || !entry.stereoPoints.length) return;
      const sized = fitAnalysisCanvas(entry.stereoCanvas);
      if (!sized) return;
      const ctx = sized.ctx;
      const width = sized.width;
      const height = sized.height;
      const cx = width / 2;
      const cy = height / 2;
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, width, height);
      ctx.lineWidth = 1;
      ctx.strokeStyle = 'rgba(36, 52, 60, 0.16)';
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.lineTo(width, height);
      ctx.moveTo(width, 0);
      ctx.lineTo(0, height);
      ctx.stroke();
      ctx.strokeStyle = 'rgba(36, 52, 60, 0.32)';
      ctx.beginPath();
      ctx.moveTo(cx, 0);
      ctx.lineTo(cx, height);
      ctx.moveTo(0, cy);
      ctx.lineTo(width, cy);
      ctx.stroke();
      ctx.strokeStyle = 'rgba(36, 52, 60, 0.22)';
      ctx.strokeRect(0.5, 0.5, width - 1, height - 1);
      let maxAbs = 0;
      entry.stereoPoints.forEach(function(point) {
        const magnitude = Math.max(Math.abs(point.x), Math.abs(point.y));
        if (magnitude > maxAbs) maxAbs = magnitude;
      });
      if (maxAbs > 0) {
        const scale = (Math.min(width, height) / 2 - 16) / maxAbs;
        // Shared-ramp mid-stop (fraction 0.5) at low alpha: overlaps
        // darken towards the raspberry end, which is the density
        // reading, without any per-point colour work.
        ctx.fillStyle = brandColor(0.5, 0.16);
        entry.stereoPoints.forEach(function(point) {
          ctx.fillRect(cx + point.x * scale - 1, cy - point.y * scale - 1, 2, 2);
        });
      }
      ctx.font = '11px system-ui, sans-serif';
      ctx.fillStyle = 'rgba(36, 52, 60, 0.8)';
      ctx.textBaseline = 'middle';
      ctx.textAlign = 'center';
      ctx.fillText('Mono', cx, 11);
      ctx.textAlign = 'left';
      ctx.fillText('L', 6, cy);
      ctx.textAlign = 'right';
      ctx.fillText('R', width - 6, cy);
    }

    function renderStereoAnalysis(result, channels) {
      const entry = analysisPanels.stereo;
      if (!entry) return;
      if (result.silent) {
        if (entry.stereoWrap) entry.stereoWrap.hidden = true;
        entry.stereoPoints = null;
        renderAnalysisMessage(entry, result.tip);
        return;
      }
      if (entry.stereoWrap) entry.stereoWrap.hidden = false;
      entry.stereoPoints = channels ? stereoSnapshotPoints(channels) : null;
      entry.body.textContent = '';
      entry.body.appendChild(analysisElement('p', 'audio-analysis__description', `Width: ${result.description}`));
      if (result.mono) {
        entry.body.appendChild(analysisElement('p', 'audio-analysis__note', 'Channels: mono (single channel)'));
      } else {
        if (result.correlation !== null) {
          entry.body.appendChild(analysisElement('p', 'audio-analysis__note', `Left/right correlation: ${result.correlation.toFixed(2)}`));
        }
        if (result.leftPercent !== null) {
          entry.body.appendChild(analysisElement('p', 'audio-analysis__note', `Left ${result.leftPercent.toFixed(1)}%, right ${result.rightPercent.toFixed(1)}%`));
          const balance = analysisElement('div', 'audio-analysis__balance');
          balance.setAttribute('aria-hidden', 'true');
          const leftPart = analysisElement('span', 'audio-analysis__balance-left');
          leftPart.style.width = `${Math.min(Math.max(result.leftPercent, 0), 100)}%`;
          const rightPart = analysisElement('span', 'audio-analysis__balance-right');
          rightPart.style.width = `${Math.min(Math.max(result.rightPercent, 0), 100)}%`;
          balance.appendChild(leftPart);
          balance.appendChild(rightPart);
          entry.body.appendChild(balance);
        }
      }
      entry.body.appendChild(analysisElement(
        'p', result.outOfPhase ? 'audio-analysis__tip is-warning' : 'audio-analysis__tip', result.tip
      ));
      if (entry.stereoPoints && entry.stereoPoints.length) {
        drawStereo(entry);
        if (entry.stereoWrap && !entry.stereoResizeObserver && 'ResizeObserver' in window) {
          entry.stereoResizeObserver = new window.ResizeObserver(function() {
            drawStereo(entry);
          });
          entry.stereoResizeObserver.observe(entry.stereoWrap);
        }
      }
    }

    // Loudness over time (#116): the per-segment RMS strip above the
    // horizontal meters, so quiet and loud sections are visible at a
    // glance against the track timeline. Area fill is the shared
    // ramp's muted raspberry with a coral peak tick per segment
    // (#117); the playhead follows the pinned element on the same
    // timeupdate path as the waveform/spectrogram (see syncTimes).
    // Levels map -48dB (bottom) to 0dB (top), the meter scale below,
    // so the strip and the meters agree on where a level sits;
    // silent segments (null) sit on the floor.
    const LOUDNESS_TIMELINE_AXIS_BOTTOM = 18;
    const LOUDNESS_TIMELINE_AXIS_TOP = 6;
    const LOUDNESS_TIMELINE_AXIS_SIDE = 6;

    function loudnessDbFraction(db) {
      if (typeof db !== 'number' || !window.Number.isFinite(db)) return 0;
      const value = (db - LOUDNESS_METER_FLOOR_DB) / -LOUDNESS_METER_FLOOR_DB;
      return Math.min(1, Math.max(0, value));
    }

    function drawLoudnessTimeline(entry) {
      if (!entry || !entry.timelineCanvas || !entry.timelineSegments || !entry.timelineSegments.length) return;
      if (!entry.enabled) return;
      const sized = fitAnalysisCanvas(entry.timelineCanvas);
      if (!sized) return;
      const ctx = sized.ctx;
      const width = sized.width;
      const height = sized.height;
      const plotLeft = LOUDNESS_TIMELINE_AXIS_SIDE;
      const plotTop = LOUDNESS_TIMELINE_AXIS_TOP;
      const plotWidth = Math.max(1, width - plotLeft - LOUDNESS_TIMELINE_AXIS_SIDE);
      const plotHeight = Math.max(1, height - plotTop - LOUDNESS_TIMELINE_AXIS_BOTTOM);
      const plotRight = plotLeft + plotWidth;
      const plotBottom = plotTop + plotHeight;
      const duration = entry.timelineDuration || 0;
      const segments = entry.timelineSegments;
      ctx.fillStyle = SPECTROGRAM_BACKGROUND;
      ctx.fillRect(0, 0, width, height);
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, plotBottom, width, height - plotBottom);
      function yForDb(db) {
        return plotBottom - loudnessDbFraction(db) * plotHeight;
      }
      const slot = plotWidth / segments.length;
      // RMS area: one step per segment, filled to the plot floor.
      ctx.beginPath();
      segments.forEach(function(segment, index) {
        const x = plotLeft + index * slot;
        const y = yForDb(segment.rmsDb);
        if (index === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
        ctx.lineTo(x + slot, y);
      });
      ctx.lineTo(plotRight, plotBottom);
      ctx.lineTo(plotLeft, plotBottom);
      ctx.closePath();
      ctx.fillStyle = brandColor(0.45, 0.9);
      ctx.fill();
      // Peak ticks: a short coral stroke at each segment's peak, so
      // transients that RMS averaging hides still show on the strip.
      ctx.strokeStyle = brandColor(0.82);
      ctx.lineWidth = 2;
      segments.forEach(function(segment, index) {
        if (segment.peakDb === null || segment.peakDb === undefined) return;
        const x = plotLeft + index * slot + slot / 2;
        const y = yForDb(segment.peakDb);
        ctx.beginPath();
        ctx.moveTo(x, y - 2);
        ctx.lineTo(x, Math.min(y + 2, plotBottom));
        ctx.stroke();
      });
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.35)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(plotLeft, plotTop + 0.5);
      ctx.lineTo(plotRight, plotTop + 0.5);
      ctx.stroke();
      ctx.font = '11px system-ui, sans-serif';
      ctx.fillStyle = entry.timelineLabelColor || '#24343c';
      ctx.textBaseline = 'middle';
      ctx.textAlign = 'left';
      ctx.fillText(formatTime(0), plotLeft, plotBottom + LOUDNESS_TIMELINE_AXIS_BOTTOM / 2);
      ctx.textAlign = 'center';
      ctx.fillText(formatTime(duration / 2), plotLeft + plotWidth / 2, plotBottom + LOUDNESS_TIMELINE_AXIS_BOTTOM / 2);
      ctx.textAlign = 'right';
      ctx.fillText(formatTime(duration), plotRight, plotBottom + LOUDNESS_TIMELINE_AXIS_BOTTOM / 2);
      // Playhead: only this track's strip follows the pinned element;
      // another track's strip keeps progress at zero (see
      // drawSpectrogram for the same rule).
      let progress = 0;
      if (isCurrentSlug(slug) && audio && window.Number.isFinite(audio.duration) && audio.duration > 0) {
        progress = (audio.currentTime || 0) / audio.duration;
      }
      const playedX = plotLeft + progress * plotWidth;
      ctx.fillStyle = entry.timelinePlayheadColor || '#F82170';
      ctx.fillRect(Math.min(Math.max(playedX - 1, plotLeft), plotRight - 2), plotTop, 2, plotHeight);
    }

    // Loudness meter (#109): fill the static meter skeleton from
    // loudnessMeterFractions() -- RMS fill from the left, a peak
    // marker line, and the muted headroom segment from the peak to
    // 0dB -- and mirror the same figures onto the meter track's
    // aria-valuenow/valuetext, so the meter element itself (not just
    // the dl under it) announces the levels. The dl stays below as
    // the full numeric list.
    function renderLoudnessAnalysis(result, timelineSegments, timelineDuration) {
      const entry = analysisPanels.loudness;
      if (!entry) return;
      if (result.silent) {
        if (entry.meterWrap) entry.meterWrap.hidden = true;
        if (entry.timelineWrap) entry.timelineWrap.hidden = true;
        entry.timelineSegments = null;
        renderAnalysisMessage(entry, result.tip);
        return;
      }
      if (entry.meterWrap) entry.meterWrap.hidden = false;
      if (entry.timelineWrap) {
        entry.timelineWrap.hidden = !(timelineSegments && timelineSegments.length);
      }
      entry.timelineSegments = timelineSegments && timelineSegments.length ? timelineSegments : null;
      entry.timelineDuration = timelineDuration || 0;
      const timelineSource = entry.timelineWrap || entry.meterWrap;
      if (timelineSource) {
        const styles = window.getComputedStyle(timelineSource);
        entry.timelineLabelColor = styles.getPropertyValue('--color-text').trim() || '#24343c';
        entry.timelinePlayheadColor = styles.getPropertyValue('--color-primary-pink').trim() || '#F82170';
      }
      if (entry.timelineSegments) {
        drawLoudnessTimeline(entry);
        if (entry.timelineWrap && !entry.timelineResizeObserver && 'ResizeObserver' in window) {
          entry.timelineResizeObserver = new window.ResizeObserver(function() {
            drawLoudnessTimeline(entry);
          });
          entry.timelineResizeObserver.observe(entry.timelineWrap);
        }
      }
      const fractions = loudnessMeterFractions(result.peakDb, result.rmsDb);
      if (entry.meterFill) entry.meterFill.style.width = `${fractions.rmsFraction * 100}%`;
      if (entry.meterPeak) entry.meterPeak.style.left = `${fractions.peakFraction * 100}%`;
      if (entry.meterHeadroom) {
        entry.meterHeadroom.style.left = `${fractions.peakFraction * 100}%`;
        entry.meterHeadroom.style.width = `${fractions.headroomFraction * 100}%`;
      }
      if (entry.meterTrack) {
        entry.meterTrack.setAttribute('aria-valuenow', result.rmsDb.toFixed(1));
        entry.meterTrack.setAttribute(
          'aria-valuetext',
          `Average level ${result.rmsDb.toFixed(1)} dB, peak ${result.peakDb.toFixed(1)} dB, ${result.headroomDb.toFixed(1)} dB headroom`
        );
      }
      if (entry.meterPeakLabel) entry.meterPeakLabel.textContent = `Peak ${result.peakDb.toFixed(1)} dB`;
      if (entry.meterHeadroomLabel) entry.meterHeadroomLabel.textContent = `${result.headroomDb.toFixed(1)} dB headroom`;
      entry.body.textContent = '';
      const metrics = analysisElement('dl', 'audio-analysis__metrics');
      [
        ['Peak level', result.peakDb],
        ['Average level (RMS)', result.rmsDb],
        ['Crest (peak minus average)', result.crestDb],
        ['Headroom', result.headroomDb]
      ].forEach(function(row) {
        metrics.appendChild(analysisElement('dt', null, row[0]));
        metrics.appendChild(analysisElement('dd', 'audio-analysis__metric-value', `${row[1].toFixed(1)} dB`));
      });
      entry.body.appendChild(metrics);
      // The not-LUFS disclaimer is static markup in the panel (see
      // track_detail.html), so it survives this render untouched.
      entry.body.appendChild(analysisElement('p', 'audio-analysis__tip', result.tip));
    }

    function setAnalysisToggle(entry, on) {
      entry.toggle.setAttribute('aria-expanded', on ? 'true' : 'false');
    }

    function hideAnalysis(kind) {
      const entry = analysisPanels[kind];
      if (!entry) return;
      entry.enabled = false;
      entry.panel.hidden = true;
      setAnalysisToggle(entry, false);
    }

    async function enableAnalysis(kind) {
      const entry = analysisPanels[kind];
      if (!entry) return;
      const label = ANALYSIS_LABELS[kind];
      entry.enabled = true;
      setAnalysisToggle(entry, true);
      entry.panel.hidden = false;
      if (entry.rendered) return;
      const OfflineCtor = window.OfflineAudioContext || window.webkitOfflineAudioContext;
      if (!streamUrl || !window.fetch || !OfflineCtor) {
        hideAnalysis(kind);
        announce(announcer, `${label} is not available for ${title} in this browser`);
        return;
      }
      renderAnalysisMessage(entry, `Loading ${label.toLowerCase()}...`);
      try {
        ensureWaveform();
        const decoded = await loadDecodedAudio(streamUrl, true);
        if (!entry.enabled) return; // toggled off while decoding
        if (!decoded.buffer) {
          hideAnalysis(kind);
          announce(announcer, `${label} is not available for ${title}`);
          return;
        }
        const channels = channelsFromBuffer(decoded.buffer);
        if (kind === 'eq') {
          renderEqAnalysis(
            analyseEQ(channels, decoded.buffer.sampleRate),
            analyseSpectrumBars(channels, decoded.buffer.sampleRate)
          );
        } else if (kind === 'stereo') {
          renderStereoAnalysis(analyseStereo(channels), channels);
        } else {
          renderLoudnessAnalysis(
            analyseLoudness(channels),
            loudnessTimeline(decoded.buffer),
            decoded.buffer.duration || 0
          );
        }
        entry.rendered = true;
        announce(announcer, `${label} on for ${title}`);
      } catch {
        // Decode/analysis failure hides this panel only (see the
        // header): playback never depended on this path.
        if (!entry.enabled) return;
        hideAnalysis(kind);
        announce(announcer, `${label} is not available for ${title}`);
      }
    }

    ['eq', 'stereo', 'loudness'].forEach(function(kind) {
      const entry = analysisPanels[kind];
      if (!entry) return;
      entry.toggle.addEventListener('click', function() {
        if (entry.enabled) {
          hideAnalysis(kind);
          announce(announcer, `${ANALYSIS_LABELS[kind]} off for ${title}`);
        } else {
          enableAnalysis(kind);
        }
      });
    });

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
      // The loudness timeline shares this timeupdate path (#116):
      // its playhead moves with the pinned element, and the guard
      // inside drawLoudnessTimeline keeps an unrendered/hidden
      // panel from drawing.
      if (analysisPanels.loudness) drawLoudnessTimeline(analysisPanels.loudness);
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
  // element again. The analysis tools (#76) build on the decoded
  // buffer in loadDecodedAudio() instead, which by construction
  // cannot disturb playback, and their pure helpers are exposed
  // below as ModmixxPlayerAnalysis so synthetic signals can be fed
  // through them outside the browser. No in-repo caller used the
  // old hook.
  window.ModmixxPlayer = {
    bindPlayers: bindPlayers,
    init: function(container) { rebindPage(container || document); },
    getActiveAudio: function() { return (currentTrack && audio && !audio.paused) ? audio : null; },
    getCurrentTrack: function() { return currentTrack; }
  };

  // Pure analysis helpers (#76), exposed for reuse/tests outside
  // the DOM: they take channel Float32Arrays (see analyseEQ etc.
  // above), so a Node script with minimal DOM stubs can drive them
  // with synthetic signals. The browser path feeds them via
  // channelsFromBuffer(decoded.buffer).
  window.ModmixxPlayerAnalysis = {
    analyseEQ: analyseEQ,
    analyseStereo: analyseStereo,
    analyseLoudness: analyseLoudness,
    analyseSpectrumBars: analyseSpectrumBars,
    stereoSnapshotPoints: stereoSnapshotPoints,
    loudnessMeterFractions: loudnessMeterFractions,
    loudnessTimeline: loudnessTimeline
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
