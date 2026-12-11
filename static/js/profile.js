/**
 * Profile page audio management
 *
 * This used to pause every other <audio> on the page to keep one track
 * playing at a time. That logic now lives in player.js (loaded before
 * this file), which the feed and track detail pages use too, so the
 * profile players get custom controls and the same single-track rule
 * instead of keeping a second, plainer copy of it here.
 *
 * All this file does now is (re)bind the players, in case player.js ever
 * stops auto-binding on DOMContentLoaded. bindPlayers() skips players
 * that are already bound, so calling it twice is harmless.
 */
document.addEventListener('DOMContentLoaded', function() {
    window.ModmixxPlayer?.bindPlayers(document);
});

// Reflect a toggle response in the button that was pressed, so the
// count and state change without a reload. Same feed-style button as
// in feed.js: liked state is the text-danger / liked classes.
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

// Like buttons are plain POST forms, so they work without JS. With
// JS on, intercept the submit and let the server toggle, like the
// feed and detail pages do. FormData carries the CSRF token, as in
// the follow form handler on this page.
document.addEventListener('submit', function(e) {
    const form = e.target;
    if (!form.classList || !form.classList.contains('like-form')) return;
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
            console.error('Error:', error);
        });
});
