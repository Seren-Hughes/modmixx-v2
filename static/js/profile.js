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
