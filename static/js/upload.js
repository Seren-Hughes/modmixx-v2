/* global bootstrap, DataTransfer */ // for jshint: globals objects provided by browser/bootstrap
/**
 * Track Upload Modal Management
 * 
 * Features:
 * - Drag & drop file upload with previews
 * - Form validation and error handling
 * - Modal state preservation on validation errors
 * - File type validation and preview generation
 */

// init(container) is called on DOMContentLoaded and after every PJAX
// swap (#84; this script now loads on every page via base.html). It
// no-ops when the page has no upload modal, and the dataset guard
// stops a second init for the same modal node stacking listeners; a
// swapped-in modal is a fresh node and binds normally.
function init(container) {
    const scope = container || document;
    const uploadModal = scope === document
        ? document.getElementById('uploadModal')
        : (scope.id === 'uploadModal' ? scope
            : (scope.querySelector ? scope.querySelector('#uploadModal') : null));
    if (!uploadModal || uploadModal.dataset.uploadBound) return;
    uploadModal.dataset.uploadBound = '1';

    // Reopen the modal after a failed upload so the validation errors show.
    if (uploadModal && uploadModal.dataset.showModal === 'true') {
        new bootstrap.Modal(uploadModal).show();
    }

    // Function to reset preview areas
    function resetPreviews() {
        // Reset audio preview
        const audioUploadArea = document.getElementById('audioUploadArea');
        const audioPreview = document.getElementById('audioPreview');
        if (audioUploadArea && audioPreview) {
            audioUploadArea.style.display = 'block';
            audioPreview.style.display = 'none';
        }
        
        // Reset image preview
        const imageUploadArea = document.getElementById('imageUploadArea');
        const imagePreview = document.getElementById('imagePreview');
        if (imageUploadArea && imagePreview) {
            imageUploadArea.style.display = 'block';
            imagePreview.style.display = 'none';
        }
    }

    // Function to clear all validation states
    function clearAllValidationStates() {
        const uploadModal = document.getElementById('uploadModal');
        if (uploadModal) {
            // Remove all error classes
            const invalidFields = uploadModal.querySelectorAll('.is-invalid');
            invalidFields.forEach(field => field.classList.remove('is-invalid'));
            
            // Hide all error messages
            const errorFeedbacks = uploadModal.querySelectorAll('.invalid-feedback');
            errorFeedbacks.forEach(feedback => feedback.style.display = 'none');
            
            // Remove error alerts
            const errorAlerts = uploadModal.querySelectorAll('.alert-danger');
            errorAlerts.forEach(alert => alert.remove());
        }
    }

    // Also handle the X (close) button
    const closeBtn = uploadModal.querySelector('.btn-close');
    if (closeBtn) {
        closeBtn.addEventListener('click', function() {
            resetPreviews();
            clearAllValidationStates();
        });
    }

    // Handle modal hidden event (when modal is fully closed)
    if (uploadModal) {
        uploadModal.addEventListener('hidden.bs.modal', function() {
            // Reset everything when modal is completely hidden
            const form = uploadModal.querySelector('form');
            if (form) {
                form.reset();
            }

            resetPreviews();
            clearAllValidationStates();

            // Failed uploads render at the POST URL, so closing the error
            // modal goes to the clean feed instead of staying there.
            if (uploadModal.dataset.showModal === 'true') {
                window.location.href = '/';
            }
        });
    }

    // Functions to show previews with change/remove buttons
    function showAudioPreview(file) {
        document.getElementById('audioUploadArea').style.display = 'none';
        document.getElementById('audioPreview').style.display = 'block';
        document.getElementById('audioFileName').textContent = file.name;
    }
    
    function showImagePreview(file) {
        const reader = new FileReader();
        reader.onload = function(e) {
            document.getElementById('imageUploadArea').style.display = 'none';
            document.getElementById('imagePreview').style.display = 'block';
            document.getElementById('previewImg').src = e.target.result;
        };
        reader.readAsDataURL(file);
    }

    // Clear form errors when user starts making changes
    function clearFieldErrors(fieldName) {
        const field = document.querySelector(`[name="${fieldName}"]`);
        if (field) {
            field.classList.remove('is-invalid');
            const feedback = field.parentNode.querySelector('.invalid-feedback');
            if (feedback) {
                feedback.style.display = 'none';
            }
        }
    }

    // Change file buttons
    const changeAudioBtn = document.getElementById('changeAudioBtn');
    const changeImageBtn = document.getElementById('changeImageBtn');
    
    if (changeAudioBtn) {
        changeAudioBtn.addEventListener('click', function(e) {
            e.preventDefault();
            e.stopPropagation();
            
            // Reset to upload state
            document.getElementById('audioUploadArea').style.display = 'block';
            document.getElementById('audioPreview').style.display = 'none';
            // Clear the file input
            document.getElementById('audioFileInput').value = '';
            // Clear any validation errors
            clearFieldErrors('audio_file');
        });
    }
    
    if (changeImageBtn) {
        changeImageBtn.addEventListener('click', function(e) {
            e.preventDefault();
            e.stopPropagation();
            
            // Reset to upload state
            document.getElementById('imageUploadArea').style.display = 'block';
            document.getElementById('imagePreview').style.display = 'none';
            // Clear the file input
            document.getElementById('imageFileInput').value = '';
            // Clear any validation errors
            clearFieldErrors('track_image');
        });
    }

    // Get all file drop zones (scoped to this modal: the script is
    // global now, but only the feed's modal has drop zones)
    const dropZones = uploadModal.querySelectorAll('.upload-drop-zone');

    dropZones.forEach(dropZone => {
        const fileInput = dropZone.querySelector('input[type="file"]');
        
        if (!fileInput) return;
        
        // Single change event listener for each file input
        fileInput.addEventListener('change', function(e) {
            e.stopPropagation();
            
            const file = e.target.files[0];
            if (file) {
                // Clear any existing validation errors
                clearFieldErrors(fileInput.name);
                
                // Determine if it's audio or image
                if (fileInput.id === 'audioFileInput') {
                    showAudioPreview(file);
                } else if (fileInput.id === 'imageFileInput') {
                    showImagePreview(file);
                }
            }
        });
        
        // Prevent default drag behaviours
        ['dragenter', 'dragover', 'dragleave', 'drop'].forEach(eventName => {
            dropZone.addEventListener(eventName, (e) => {
                e.preventDefault();
                e.stopPropagation();
            }, false);
        });
        
        // Handle file drop
        dropZone.addEventListener('drop', (e) => {
            const files = e.dataTransfer.files;
            if (files.length > 0) {
                // Assign the file directly
                const dataTransfer = new DataTransfer();
                dataTransfer.items.add(files[0]);
                fileInput.files = dataTransfer.files;
                
                // Trigger change event 
                fileInput.dispatchEvent(new Event('change'));
            }
        });
        
        // Click to open file picker
        dropZone.addEventListener('click', (e) => {
            e.stopPropagation();
            // Only trigger if clicking the zone, not the input itself
            if (e.target !== fileInput) {
                fileInput.click();
            }
        });
    });

    // Clear validation errors when user types in text fields
    const titleInput = uploadModal.querySelector('[name="title"]');
    const descriptionInput = uploadModal.querySelector('[name="description"]');
    
    if (titleInput) {
        titleInput.addEventListener('input', function() {
            clearFieldErrors('title');
        });
    }
    
    if (descriptionInput) {
        descriptionInput.addEventListener('input', function() {
            clearFieldErrors('description');
        });
    }
}

window.ModmixxUpload = { init: init };

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function() { init(document); });
} else {
    init(document);
}