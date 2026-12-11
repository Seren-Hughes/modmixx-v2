
// Contact form submission handling to prevent errors/double submits and show feedback.
// init(container) is called on DOMContentLoaded and after PJAX swaps
// (#84); the dataset guard keeps a second init -- or this script
// being loaded again by contact.html's extra_js on top of base.html's
// copy -- from stacking a second submit listener on the same form.
// Note player.js excludes /contact/ from PJAX anyway, because the
// reCAPTCHA widget script in form.media does not execute when a page
// is swapped in via innerHTML; init() here keeps the no-JS/PJAX-free
// full-load path correct regardless.
function init(container) {
  const scope = container || document;
  const form = scope === document
    ? document.getElementById('contact-form')
    : (scope.id === 'contact-form' ? scope : scope.querySelector('#contact-form'));
  if (!form || form.dataset.contactBound) return;
  form.dataset.contactBound = '1';

  const submitBtn = form.querySelector('#contact-submit-btn');
  if (!submitBtn) return;

  let locked = false;

  // Store the default text
  const defaultText = submitBtn.getAttribute('data-default-text') || 'Send';

  form.addEventListener('submit', function (event) {
    // Prevent accidental double-submit clicks
    if (locked) {
      event.preventDefault();
      return;
    }

    locked = true;
    submitBtn.disabled = true;
    submitBtn.setAttribute('aria-busy', 'true');
    submitBtn.textContent = 'Verifying...';

    // After a short delay, show sending state
    window.setTimeout(function () {
      if (submitBtn.disabled) {
        submitBtn.textContent = 'Sending...';
      }
    }, 700);
  });

  // Reset button state if form has errors (when page reloads with validation errors)
  if (form.querySelector('.errorlist') || form.querySelector('.is-invalid')) {
    locked = false;
    submitBtn.disabled = false;
    submitBtn.removeAttribute('aria-busy');
    submitBtn.textContent = defaultText;
  }
}

window.ModmixxContact = { init: init };

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', function () { init(document); });
} else {
  init(document);
}
