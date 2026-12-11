/**
 * Profile page behaviours (#84: this script now loads on every page
 * via base.html, and player.js calls init(container) after PJAX swaps).
 *
 * - Players: bindPlayers() from player.js, which skips roots already
 *   bound, so calling init() repeatedly (or on non-profile pages) is
 *   harmless.
 * - Like and follow forms are plain POSTs intercepted via one
 *   document-level delegated submit listener each, registered once
 *   (dataset guards, so a PJAX re-init or a duplicate script load
 *   cannot double-post). The follow handler used to be an inline
 *   <script> in profile.html; it lives here now because swapped-in
 *   inline scripts never execute (#84).
 *
 * The like handler shares plain-style (text-danger) buttons with
 * feed.js: whichever registers first claims the form via
 * dataset.ajaxHandled, and both update identically. The detail
 * page's btn-danger-style button is left to comments.js.
 */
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
        button.setAttribute(
            'aria-label',
            data.liked ? button.dataset.unlikeLabel : button.dataset.likeLabel
        );
    }
}

function registerProfileHandlersOnce() {
    if (document.documentElement.dataset.profileBound) return;
    document.documentElement.dataset.profileBound = '1';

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
                'X-Requested-With': 'XMLHttpRequest'
            },
            body: new FormData(form)
        })
            .then(function(response) {
                if (!response.ok) throw new Error('Network error');
                return response.json();
            })
            .then(function(data) {
                updateLikeButton(form, data);
            })
            .catch(function(error) {
                delete form.dataset.ajaxHandled;
                console.error('Error:', error);
            });
    });

    // Follow form (moved from profile.html's inline script, #84):
    // a plain POST that works without JS; with JS on, intercept the
    // submit like the like toggle and let the server JSON update the
    // button and the counts.
    document.addEventListener('submit', function(e) {
        const form = e.target;
        if (!form.classList || !form.classList.contains('follow-form')) return;
        e.preventDefault();
        fetch(form.action, {
            method: 'POST',
            headers: {
                'X-Requested-With': 'XMLHttpRequest'
            },
            body: new FormData(form)
        })
            .then(function(response) {
                if (!response.ok) throw new Error('Network error');
                return response.json();
            })
            .then(function(data) {
                const button = form.querySelector('[data-follow-toggle]');
                if (button) {
                    button.textContent = data.following ? 'Unfollow' : 'Follow';
                    button.classList.toggle('btn-primary', !data.following);
                    button.classList.toggle('btn-outline-primary', data.following);
                    button.setAttribute('aria-pressed', String(data.following));
                }
                const counts = document.querySelector('[data-follow-counts]');
                if (counts) {
                    const followingCount = counts.dataset.followingCount || '0';
                    const label = data.followers_count === 1 ? 'follower' : 'followers';
                    counts.textContent = data.followers_count + ' ' + label + ' · ' + followingCount + ' following';
                }
            })
            .catch(function(error) {
                console.error('Error:', error);
            });
    });
}

function init(container) {
    registerProfileHandlersOnce();
    window.ModmixxPlayer?.bindPlayers(container || document);
}

window.ModmixxProfile = { init: init };

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function() { init(document); });
} else {
    init(document);
}
