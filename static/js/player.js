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

  The AudioContext/MediaElementSource pair is still created lazily by
  ensureAnalysis(), purely as the hook the spectrogram (#28) work will
  build on. It only runs for same-origin media, is cached per element,
  and any failure leaves direct element playback untouched: nothing in
  here sits between the element and the speakers.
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

  // Waveform peaks, cached by stream URL so each track is fetched and
  // decoded once per page however often it is (re-)rendered. The cache
  // holds the in-flight promise, so simultaneous players for one track
  // share a single fetch; failures are evicted so a later play retries.
  const peaksCache = new window.Map();
  const WAVEFORM_PEAKS = 120;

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
    Lazily build the Web Audio graph for an element, for analysis only.

    Returns { context, source }, or null when analysis is not available:
    cross-origin media (the S3 case above), no Web Audio support, or any
    error while creating the source. Null is the normal production path,
    so callers must treat it as "carry on without analysis", never as a
    playback failure. Once a source exists the element's output runs
    through the graph, which is why it is connected straight to the
    destination here -- leaving it unconnected would mute the track.
  */
  function ensureAnalysis(audio) {
    if (analysisDisabled || !audio) return null;
    try {
      const src = audio.currentSrc || audio.src || '';
      if (!src) return null;
      const url = new window.URL(src, window.location.href);
      // Cross-origin without CORS taints the source to silence, and our
      // media host sends no CORS headers (see header comment). Skip it;
      // if CORS is ever enabled on the bucket, this is the check to relax.
      if (url.origin !== window.location.origin) return null;

      const AudioContextCtor = window.AudioContext || window.webkitAudioContext;
      if (!AudioContextCtor) {
        analysisDisabled = true;
        return null;
      }
      if (!analysisContext) analysisContext = new AudioContextCtor();
      if (analysisContext.state === 'suspended') analysisContext.resume();

      let source = analysisSources.get(audio);
      if (!source) {
        source = analysisContext.createMediaElementSource(audio);
        source.connect(analysisContext.destination);
        analysisSources.set(audio, source);
      }
      return { context: analysisContext, source: source };
    } catch {
      // Creating a second MediaElementSource for an element, or a browser
      // without Web Audio, must not stop the track from playing.
      analysisDisabled = true;
      return null;
    }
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
    const streamUrl = root.dataset.audioStreamUrl || '';
    const title = root.dataset.trackTitle || 'track';
    let seeking = false;
    let waveformPeaks = null;
    let waveformStarted = false;
    let waveformDragging = false;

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

  // Internal hook for later analysis work (#28 spectrogram):
  // getAnalysisContext(audio) returns the shared { context, source }
  // pair from ensureAnalysis(), or null when Web Audio cannot be used
  // for that element (the normal case for our S3 media). Callers must
  // handle null by carrying on without analysis data. The waveform
  // (#27) does not use this graph: it fetches same-origin stream bytes
  // and decodes them itself (loadPeaks above), keeping element
  // playback, waveform peaks and MediaElementSource analysis
  // independent of each other.
  window.ModmixxPlayer = {
    bindPlayers: bindPlayers,
    init: bindPlayers,
    getAnalysisContext: ensureAnalysis,
    getActiveAudio: function() { return activeAudio; }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function() { bindPlayers(document); });
  } else {
    bindPlayers(document);
  }
})();
