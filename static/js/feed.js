/* jshint esversion: 11, esnext: false */
/*
  Track Feed Infinite Scroll & Audio Management

  - Loads more tracks from /tracks/feed-api/?page=N as you scroll (IntersectionObserver or scroll fallback)
  - Only one audio track plays at a time (handled by player.js, loaded before this file)
  - Accessibility: screen reader announcements, "Back to top" button
  - First page is server-side rendered (SSR); JS loads from page 2 onward

  Backend API:
    /tracks/feed-api/?page=N (returns { tracks: [...], has_next: boolean })

  Template requirements:
    track-feed, loading, feed-sentinel, sr-announcer, backToTop

  References:
    - MDN IntersectionObserver: https://developer.mozilla.org/en-US/docs/Web/API/Intersection_Observer_API
    - Django Pagination: https://docs.djangoproject.com/en/stable/topics/pagination/
    - JsonResponse: https://docs.djangoproject.com/en/stable/ref/request-response/#jsonresponse-objects
    - escapeHtml adapted from: https://stackoverflow.com/a/6234804
*/

/**
 * Track Feed with Audio Management
 * 
 * Features:
 * - Infinite scroll pagination (5 tracks per page)
 * - Single-track audio playback via player.js (automatically pauses other tracks)
 * - Dynamic track loading with consistent behaviour
 * - Accessibility features (screen reader announcements, back to top)
 * 
 * API Integration:
 * - Fetches from /tracks/feed-api/?page=N
 * - Seamless integration between server-rendered and dynamic content
 */

// Playback state (which track is playing) lives in player.js now; this
// file has no audio state of its own.

// Get initial pagination info from the HTML template
const feedEl = document.getElementById('track-feed');
let hasNext = feedEl?.dataset.hasNext === 'true';  // Are there more pages to load?
let page = parseInt(feedEl?.dataset.nextPage || '2', 10);  // Next page number to fetch
let loading = false; // Prevent multiple API calls at once
let ioRef = null; // Reference to the IntersectionObserver (for cleanup)

// Keep track of which tracks already added to prevent duplicates
// This fixes the bug where the same tracks appeared multiple times
const seenSlugs = new Set();

// -------------------- Helper functions --------------------

/**
 * Escape HTML to prevent XSS attacks when showing user-generated content
 */
function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', '\'': '&#39;' }[c]));
}

// CSRF token for the like fetch, following comments.js: the form's
// own token first, then any token already on the page (the upload
// form has one), then the cookie. Cards built by this file carry a
// hidden input copied from the page, so the first source covers them.
function getCsrfToken(form) {
  const input = form.querySelector('[name=csrfmiddlewaretoken]');
  if (input && input.value) return input.value;
  const pageInput = document.querySelector('[name=csrfmiddlewaretoken]');
  if (pageInput) return pageInput.value;
  return getCookie('csrftoken');
}

// getCookie CSRF token helper adapted from Django docs: https://docs.djangoproject.com/en/5.2/howto/csrf/
function getCookie(name) {
  let cookieValue = null;
  if (document.cookie && document.cookie !== '') {
    document.cookie.split(';').forEach(function(cookie) {
      const [key, value] = cookie.trim().split('=');
      if (key === name) {
        cookieValue = decodeURIComponent(value);
      }
    });
  }
  return cookieValue;
}

// Reflect a toggle response in the button that was pressed, so the
// count and state change without a reload. The server JSON is the
// source of truth, in case the page state had drifted.
function updateLikeButton(form, data) {
  const button = form.querySelector('[data-like-toggle]');
  if (!button) return;
  const count = form.querySelector('[data-like-count]');
  if (count) count.textContent = data.like_count;
  const label = form.querySelector('[data-like-text]');
  if (label) label.textContent = data.liked ? 'Liked' : 'Like';
  button.classList.toggle('liked', data.liked);
  button.classList.toggle('text-danger', data.liked);
  button.classList.toggle('text-muted', !data.liked);
  button.setAttribute('aria-pressed', String(data.liked));
  if (button.dataset.likeLabel && button.dataset.unlikeLabel) {
    button.setAttribute('aria-label', data.liked ? button.dataset.unlikeLabel : button.dataset.likeLabel);
  }
}

// Like buttons are plain POST forms, so they work without JS. With
// JS on, intercept the submit (delegated, so cards loaded by
// infinite scroll are covered too) and let the server toggle.
document.addEventListener('submit', function(e) {
  const form = e.target;
  if (!form.classList || !form.classList.contains('like-form')) return;
  e.preventDefault();
  fetch(form.action, {
    method: 'POST',
    headers: {
      'X-CSRFToken': getCsrfToken(form),
      'X-Requested-With': 'XMLHttpRequest'
    },
    body: new URLSearchParams()
  })
    .then(response => {
      if (!response.ok) throw new Error('Network error');
      return response.json();
    })
    .then(data => updateLikeButton(form, data))
    .catch(error => console.error('Error:', error));
});

/**
 * Build the user avatar HTML (profile pic or initial badge)
 */
function buildAvatarHTML(profile) {
  if (profile.avatar) {
    return `<img src="${profile.avatar}" class="rounded-circle me-2" alt="${escapeHtml(profile.display_name)}" style="width:32px;height:32px;object-fit:cover">`;
  }
  // Fallback: show first letter of display name in a circle
  const initial = (profile.display_name || profile.username || '?').trim().charAt(0).toUpperCase();
  return `<div class="bg-secondary rounded-circle d-flex align-items-center justify-content-center me-2" style="width:32px;height:32px">
            <span class="text-white" style="font-size:14px;">${escapeHtml(initial)}</span>
          </div>`;
}

/**
 * Truncate text to a specific word count (mimics Django's truncatewords filter)
 */
function truncateWords(text, wordCount = 10) {
  if (!text) return '';
  const words = text.trim().split(/\s+/);
  if (words.length <= wordCount) return text;
  return words.slice(0, wordCount).join(' ') + '…';
}

/**
 * Build a complete track card HTML
 * This matches the Django template for consistency 
 */
function buildCard(t) {
  const avatar = buildAvatarHTML(t.profile);
  const image = t.image_url ? `<img src="${t.image_url}" class="track-artwork" alt="Cover art for ${escapeHtml(t.title)}">` : `<div class="track-artwork-placeholder"><i class="fas fa-music"></i></div>`;

  // t.comment_count (from API) not t.visible_comment_count!
  const commentCount = t.comment_count || 0;
  const commentText = (commentCount === 0) ? 'No comments yet' : (commentCount === 1) ? '1 comment' : `${commentCount} comments`;

  // Cached API responses from before audio_mime_type existed have no
  // type to offer, so fall back to mp3 there instead of an empty type.
  const audioMimeType = t.audio_mime_type || 'audio/mpeg';

  const feedbackBadge = t.feedback_wanted
    ? '<p class="mb-2"><span class="badge bg-primary">Feedback wanted</span></p>'
    : '';

  const likeUrl = t.like_url || `/tracks/${encodeURIComponent(t.slug)}/like/`;
  const likeCount = t.like_count || 0;
  const liked = !!t.liked_by_me;
  // Token for the generated like form's hidden input, copied from
  // the upload form already on the page. A cached API response or a
  // missing token just leaves the fetch header to fall back to.
  const pageCsrfToken = document.querySelector('[name=csrfmiddlewaretoken]')?.value || '';

  return `
    <div class="card mb-3" data-track-slug="${t.slug}">
      <div class="card-body">
        <div class="track-card-body">
          ${image}
          <div class="track-content">
            <div class="track-profile-info">
              <div class="track-profile-left">
                <a href="${t.profile.url}" class="text-decoration-none">
                  ${avatar}
                </a>
                <a href="${t.profile.url}" class="text-decoration-none track-profile-name">${escapeHtml(t.profile.display_name)}</a>
              </div>
              <div class="track-profile-timestamp">
                <small class="text-muted">${escapeHtml(t.created_ago)}</small>
              </div>
            </div>
            <h5 class="track-title">
              <a href="${t.detail_url}" class="text-decoration-none">${escapeHtml(t.title)}</a>
            </h5>
            ${feedbackBadge}
            <p class="track-description">
              ${t.description ? truncateWords(escapeHtml(t.description), 10) : ''}
            </p>
            <div class="track-audio-section">
              <!-- Same player markup as templates/tracks/feed.html; player.js
                   binds it once loadMore() hands over the container. -->
              <!-- The stream URL is the same-origin proxy path for this slug
                   (track_audio_stream in tracks/urls.py); the waveform
                   cannot fetch the S3 media URL directly -- no CORS. -->
              <div class="audio-player" data-audio-player data-track-slug="${t.slug}" data-track-title="${escapeHtml(t.title)}" data-audio-stream-url="/tracks/api/${encodeURIComponent(t.slug)}/audio-stream/">
                <audio preload="metadata" class="w-100" data-audio-element
                       data-track-slug="${t.slug}"
                       aria-label="Audio for ${escapeHtml(t.title)} by ${escapeHtml(t.profile.display_name)}">
                  <source src="${t.audio_url}" type="${audioMimeType}">
                  Your browser does not support the audio element.
                </audio>
                <div class="audio-player__waveform" data-player-waveform hidden>
                  <canvas class="audio-player__waveform-canvas" data-player-waveform-canvas aria-hidden="true"></canvas>
                </div>
                <div class="audio-player__spectrogram" id="spectrogram-${t.slug}" data-player-spectrogram hidden>
                  <canvas class="audio-player__spectrogram-canvas" data-player-spectrogram-canvas aria-hidden="true"></canvas>
                </div>
                <div class="audio-player__controls">
                  <button type="button" class="audio-player__toggle" data-player-toggle
                          aria-label="Play ${escapeHtml(t.title)} by ${escapeHtml(t.profile.display_name)}" aria-pressed="false">
                    <span aria-hidden="true"><i class="fa fa-play audio-player__icon--play"></i><i class="fa fa-pause audio-player__icon--pause"></i></span>
                    <span class="visually-hidden" data-player-toggle-label>Play</span>
                  </button>
                  <span class="audio-player__time" data-player-elapsed aria-hidden="true">0:00</span>
                  <input type="range" class="audio-player__seek" data-player-seek min="0" max="100" value="0" step="0.1"
                         aria-label="Seek through ${escapeHtml(t.title)}">
                  <span class="audio-player__time" data-player-remaining aria-hidden="true">-0:00</span>
                  <button type="button" class="audio-player__mute" data-player-mute
                          aria-label="Mute ${escapeHtml(t.title)}" aria-pressed="false">
                    <span aria-hidden="true"><i class="fa fa-volume-high audio-player__icon--sound"></i><i class="fa fa-volume-xmark audio-player__icon--muted"></i></span>
                    <span class="visually-hidden">Mute</span>
                  </button>
                  <input type="range" class="audio-player__volume" data-player-volume min="0" max="1" step="0.05" value="1"
                         aria-label="Volume for ${escapeHtml(t.title)}">
                  <button type="button" class="audio-player__rate" data-player-rate
                          aria-label="Playback speed for ${escapeHtml(t.title)}, currently 1x">1x</button>
                  <button type="button" class="audio-player__spectrogram-toggle" data-player-spectrogram-toggle
                          aria-label="Show spectrogram for ${escapeHtml(t.title)}" aria-pressed="false"
                          aria-controls="spectrogram-${t.slug}">
                    <span aria-hidden="true"><i class="fa fa-wave-square"></i></span>
                    <span class="audio-player__spectrogram-label">Spectrogram</span>
                  </button>
                  <span class="visually-hidden" data-player-announcer aria-live="polite" aria-atomic="true"></span>
                </div>
                <p class="audio-player__error" data-player-error role="alert" hidden></p>
              </div>
              <div class="mt-2 d-flex gap-3 align-items-center">
                <form method="post" action="${likeUrl}" class="like-form d-inline" data-like-form>
                  <input type="hidden" name="csrfmiddlewaretoken" value="${pageCsrfToken}">
                  <button type="submit" class="like-btn btn btn-link text-decoration-none p-0 ${liked ? 'liked text-danger' : 'text-muted'}" data-like-toggle aria-pressed="${liked ? 'true' : 'false'}" aria-label="${liked ? 'Unlike' : 'Like'} ${escapeHtml(t.title)}" data-like-label="Like ${escapeHtml(t.title)}" data-unlike-label="Unlike ${escapeHtml(t.title)}">
                    <i class="fa fa-heart" data-like-icon aria-hidden="true"></i><span data-like-count>${likeCount}</span> <span class="visually-hidden" data-like-text>${liked ? 'Liked' : 'Like'}</span>
                  </button>
                </form>
                <a href="${t.detail_url}#comments" class="text-decoration-none text-muted">
                  <i class="fa fa-comment me-1"></i>${commentText}
                </a>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>`;
}

// Player binding used to live here; player.js owns it now (it also binds
// the server-rendered first page). After appending cards, loadMore() calls
// window.ModmixxPlayer.bindPlayers(container) instead.

// -------------------- Infinite scroll logic --------------------

/**
 * Fetch the next page of tracks and add them to the feed
 * Announce new tracks to screen readers (sr-announcer)
 * Only adds tracks not seen before (prevents duplicates)
 */
async function loadMore() {
  // Don't load if already loading or no more pages
  if (loading || !hasNext) return;
  loading = true;

  const loadingEl = document.getElementById('loading');
  if (loadingEl) loadingEl.style.display = 'block';

  try {
    // Carry the feed's own filter onto later pages, or infinite scroll
    // would quietly drop back to every track once page one runs out.
    const params = new URLSearchParams(window.location.search);
    const feedbackParam = params.get('feedback_wanted') === '1' ? '&feedback_wanted=1' : '';
    const followingParam = params.get('following') === '1' ? '&following=1' : '';
    const res = await fetch(`/tracks/feed-api/?page=${page}${feedbackParam}${followingParam}`, { headers: { 'Accept': 'application/json' } });
    if (!res.ok) throw new Error('Network error');
    const data = await res.json();

    const container = document.getElementById('track-feed');
    if (!container) return;

    // Filter out tracks already shown (this was the key fix for duplicates!)
    const uniqueTracks = (data.tracks || []).filter(t => t?.slug && !seenSlugs.has(t.slug));
    
    // Add each new track to the page and remember
    uniqueTracks.forEach(t => {
      container.insertAdjacentHTML('beforeend', buildCard(t));
      seenSlugs.add(t.slug);  // Remember this track so it's not added again
    });

    // Bind the shared custom player to the new tracks (player.js is
    // loaded before this file, and bindPlayers skips bound players)
    window.ModmixxPlayer?.bindPlayers(container);

    // Update pagination state
    hasNext = !!data.has_next;
    page += 1;

    // Announce to screen readers
    const announcer = document.getElementById('sr-announcer');
    if (announcer) {
      if (uniqueTracks.length > 0) announcer.textContent = `Loaded ${uniqueTracks.length} more tracks`;
      if (!hasNext) announcer.textContent = `${uniqueTracks.length > 0 ? 'Loaded more tracks. ' : ''}End of feed.`;
    }

    // Show end message if no more tracks
    if (!hasNext) {
  const endMessage = document.createElement('div');
  endMessage.className = 'text-center py-5';
  endMessage.innerHTML = `
    <div class="mb-3">
      <i class="fas fa-music text-muted" style="font-size: 2rem;"></i>
    </div>
    <h5 class="text-muted mb-2">You've heard all the mixx!</h5>
    <p class="text-muted mb-3">That's every track in the feed for now.</p>
    <button onclick="window.scrollTo({top: 0, behavior: 'smooth'})" 
           class="btn btn-outline-primary btn-sm">
      <i class="fas fa-arrow-up me-2"></i>Back to the top
    </button>
  `;
  container.appendChild(endMessage);
}

    // Clean up: stop watching for scroll when done
    if (!hasNext && ioRef) {
      ioRef.disconnect();
      ioRef = null;
    }
  } catch (e) {
    console.error('Failed to load more tracks:', e);
    const announcer = document.getElementById('sr-announcer');
    if (announcer) announcer.textContent = 'Could not load more tracks. Please try again.';
  } finally {
    if (loadingEl) loadingEl.style.display = 'none';
    loading = false;
  }
}

// -------------------- Page initialization --------------------
document.addEventListener('DOMContentLoaded', () => {
  // Find all tracks that were rendered by Django (server-side) and remember their slugs
  // This prevents adding duplicates of tracks that are already on the page
  document.querySelectorAll('.card[data-track-slug]').forEach(el => {
    const slug = el.dataset.trackSlug;
    if (slug) seenSlugs.add(slug);
  });

  // Server-rendered tracks are bound by player.js on DOMContentLoaded;
  // only dynamically loaded cards need the call in loadMore() above.

  // Set up infinite scroll (only if there are more pages to load)
  const sentinel = document.getElementById('feed-sentinel');
  if (hasNext && 'IntersectionObserver' in window && sentinel) {
    // Load more when the sentinel comes into view 
    ioRef = new IntersectionObserver(
      entries => entries.forEach(entry => { if (entry.isIntersecting) loadMore(); }),
      { rootMargin: '200px' }  // Start loading 200px before sentinel is visible
    );
    ioRef.observe(sentinel);
  } else if (hasNext) {
    // Fallback for older browsers: load more when scrolled near bottom
    let scrollTimeout = null;
    window.addEventListener('scroll', () => {
      if (scrollTimeout) clearTimeout(scrollTimeout);
      scrollTimeout = setTimeout(() => {
        if ((window.innerHeight + window.scrollY) >= document.body.offsetHeight - 200) {
          loadMore();
        }
      }, 100);
    });
  }

  // Back to top visibility + behaviour
  const backToTop = document.getElementById('backToTop');
  window.addEventListener('scroll', () => {
    if (!backToTop) return;
    backToTop.style.display = window.scrollY > 600 ? 'block' : 'none';
  });
  backToTop?.addEventListener('click', () => {
    window.scrollTo({ top: 0, behavior: 'smooth' });
  });

  // Show upload modal if ?share=1 is in the URL
  const params = new URLSearchParams(window.location.search);
  if (params.get('share') === '1') {
    const modal = document.getElementById('uploadModal');
    if (modal && window.bootstrap?.Modal) new bootstrap.Modal(modal).show();
  }
});

// Audio playback (including "only one track at a time") is handled by
// player.js, loaded before this file. The AudioManager that used to live
// here paused the previous track and rewound it; player.js just pauses.