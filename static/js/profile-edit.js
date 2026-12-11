/* global connectGoogle */ // for eslint: function called when user clicks html "Connect Google" button
/* exported connectGoogle */ // for eslint: function used by external code
function connectGoogle() {
      // Same connect URL allauth builds in connections.html, so the popup goes straight to Google.
      const url = '/google/login/?process=connect';
      const popup = window.open(
        url, 
        'google_connect', 
        'width=500,height=600,scrollbars=yes,resizable=yes,toolbar=no,menubar=no,location=no,status=no'
      );
      
      // Monitor when popup closes and check if user is still logged in
      const checkClosed = setInterval(() => {
        if (popup.closed) {
          clearInterval(checkClosed);
          
          // Check if user is still logged in by making a simple request
          fetch('/profile/edit/', {
            method: 'HEAD',
            credentials: 'same-origin'
          })
          .then(response => {
            if (response.status === 302 || response.status === 401) {
              // User was logged out in popup, redirect to home
              window.location.href = '/';
            } else {
              // User is still logged in, refresh to show any changes
              window.location.reload();
            }
          })
          .catch(() => {
            // On error, assume logout and redirect to home
            window.location.href = '/';
          });
        }
      }, 1000);
    }

// No page bindings to (re)bind after a PJAX swap (#84): the edit
// form is a plain POST (full navigation) and the Google connect
// button calls the global connectGoogle() above, which base.html
// keeps loaded on every page. init() exists so player.js's rebind
// can call every page registry uniformly; double-loading this file
// (profile_edit.html's extra_js on top of base.html) only redefines
// the same function.
window.ModmixxProfileEdit = { init: function() {} };