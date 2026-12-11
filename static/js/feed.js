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

// Pagination state is (re)read from the #track-feed element by init()
// below, not captured once at script load: PJAX navigation (#84)
// swaps <main> in place, so navigating away and back must reset this
// state from the new element rather than continuing a stale page count.
let hasNext = false;  // Are there more pages to load?
let page = 2;  // Next page number to fetch
let loading = false; // Prevent multiple API calls at once
let ioRef = null; // Reference to the IntersectionObserver (for cleanup)
let scrollFallbackBound = false; // window scroll fallback, registered once
let backToTopScrollBound = false; // back-to-top visibility, registered once

// Keep track of which tracks already added to prevent duplicates
// This fixes the bug where the same tracks appeared multiple times
let seenSlugs = new Set();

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
// Registered once for the document's lifetime (#84): this script now
// loads on every page, so the first handler to claim a form wins --
// dataset.ajaxHandled is set before the fetch and checked by the
// other like handlers (profile.js/comments.js), and the detail
// page's btn-danger-style button is left to comments.js, whose
// update swaps button styles instead of text colours.
function registerLikeHandlerOnce() {
  if (document.documentElement.dataset.feedLikeBound) return;
  document.documentElement.dataset.feedLikeBound = '1';
  document.addEventListener('submit', function(e) {
    const form = e.target;
    if (!form.classList || !form.classList.contains('like-form')) return;
    if (form.dataset.ajaxHandled) return;
    const button = form.querySelector('[data-like-toggle]');
    if (button && (button.classList.contains('btn-danger') || button.classList.contains('btn-outline-danger'))) return;
    form.dataset.ajaxHandled = '1';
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
      .catch(error => {
        delete form.dataset.ajaxHandled;
        console.error('Error:', error);
      });
  });
}
registerLikeHandlerOnce();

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
              <div class="audio-player" data-audio-player data-player-slug="${t.slug}" data-track-title="${escapeHtml(t.title)}" data-track-artist="${escapeHtml(t.profile.display_name)}" data-audio-src="${escapeHtml(t.audio_url)}" data-track-artwork="${escapeHtml(t.image_url || '')}" data-audio-stream-url="/tracks/api/${encodeURIComponent(t.slug)}/audio-stream/">
                <div class="audio-player__waveform" data-player-waveform hidden>
                  <canvas class="audio-player__waveform-canvas" data-player-waveform-canvas aria-hidden="true"></canvas>
                </div>
                <div class="audio-player__controls">
                  <button type="button" class="audio-player__toggle" data-player-toggle
                          aria-label="Play ${escapeHtml(t.title)} by ${escapeHtml(t.profile.display_name)}" aria-pressed="false">
                    <span aria-hidden="true"><i class="fa fa-play audio-player__icon--play"></i><i class="fa fa-pause audio-player__icon--pause"></i></span>
                    <span class="visually-hidden" data-player-toggle-label>Play</span>
                  </button>
                  <span class="visually-hidden" data-player-announcer aria-live="polite" aria-atomic="true"></span>
                </div>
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
// init(container) is idempotent per feed element: player.js calls it
// on DOMContentLoaded and again after every PJAX swap (#84). The
// dataset.feedBound guard stops a second init for the same DOM node
// from stacking observers; a swapped-in feed is a fresh node, so it
// initialises (and resets pagination state) normally. Document-level
// listeners that must survive swaps (scroll fallback, back-to-top
// visibility) are registered once and always act on the current
// #track-feed/#backToTop in the document.
function feedScope(container) {
  return container || document;
}

function findFeedEl(container) {
  const scope = feedScope(container);
  if (scope === document) return document.getElementById('track-feed');
  if (scope.id === 'track-feed') return scope;
  return scope.querySelector ? scope.querySelector('#track-feed') : null;
}

function init(container) {
  const feedEl = findFeedEl(container);
  if (!feedEl || feedEl.dataset.feedBound) return;
  feedEl.dataset.feedBound = '1';

  // Reset pagination from this element (see the state note at the top).
  hasNext = feedEl.dataset.hasNext === 'true';
  page = parseInt(feedEl.dataset.nextPage || '2', 10);
  loading = false;
  seenSlugs = new Set();

  // Find all tracks that were rendered by Django (server-side) and remember their slugs
  // This prevents adding duplicates of tracks that are already on the page
  feedEl.querySelectorAll('.card[data-track-slug]').forEach(el => {
    const slug = el.dataset.trackSlug;
    if (slug) seenSlugs.add(slug);
  });

  // Server-rendered tracks are bound by player.js; only dynamically
  // loaded cards need the call in loadMore() above. Binding here too
  // is harmless (bindPlayers skips bound roots) and covers PJAX swaps
  // where this init runs after player.js's own rebind.
  window.ModmixxPlayer?.bindPlayers(feedEl);

  if (ioRef) {
    ioRef.disconnect();
    ioRef = null;
  }

  // Set up infinite scroll (only if there are more pages to load)
  const sentinel = feedEl.parentNode ? feedEl.parentNode.querySelector('#feed-sentinel') : null;
  const sentinelEl = sentinel || document.getElementById('feed-sentinel');
  if (hasNext && 'IntersectionObserver' in window && sentinelEl) {
    // Load more when the sentinel comes into view
    ioRef = new IntersectionObserver(
      entries => entries.forEach(entry => { if (entry.isIntersecting) loadMore(); }),
      { rootMargin: '200px' }  // Start loading 200px before sentinel is visible
    );
    ioRef.observe(sentinelEl);
  } else if (hasNext && !scrollFallbackBound) {
    scrollFallbackBound = true;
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

  // Back to top visibility + behaviour. The scroll listener is
  // registered once and looks the button up live, because PJAX swaps
  // replace it; the click handler binds per button via data-bound.
  if (!backToTopScrollBound) {
    backToTopScrollBound = true;
    window.addEventListener('scroll', () => {
      const backToTop = document.getElementById('backToTop');
      if (!backToTop) return;
      backToTop.style.display = window.scrollY > 600 ? 'block' : 'none';
    });
  }
  const backToTop = document.getElementById('backToTop');
  if (backToTop && !backToTop.dataset.bound) {
    backToTop.dataset.bound = '1';
    backToTop.addEventListener('click', () => {
      window.scrollTo({ top: 0, behavior: 'smooth' });
    });
  }

  // Show upload modal if ?share=1 is in the URL (also after a PJAX
  // navigation to /?share=1, e.g. from the profile page).
  const params = new URLSearchParams(window.location.search);
  if (params.get('share') === '1') {
    const modal = document.getElementById('uploadModal');
    if (modal && window.bootstrap?.Modal) new bootstrap.Modal(modal).show();
  }
}

window.ModmixxFeed = { init: init };

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', () => init(document));
} else {
  init(document);
}

// Audio playback (including "only one track at a time") is handled by
// player.js, loaded before this file. The AudioManager that used to live
// here paused the previous track and rewound it; player.js just pauses.