from django.shortcuts import redirect, render
from django.core.mail import EmailMessage, send_mail
from django.conf import settings
from .forms import ContactForm
from .models import ContactMessage


# create your views here.
def contact(request):
    """
    Handle contact form submission and email processing.

    Processes GET requests by displaying the contact form and POST requests
    by validating, sending emails, and saving messages to database.

    GET Request:
        Renders contact form for user input

    POST Request:
        - Validates form data including honeypot spam detection
        - Sends notification email to site administrators
        - Saves message to ContactMessage model for tracking
        - Sends confirmation email to user
        - Redirects to the success page on completion

    Email Flow:
        1. Admin notification with user's message content
        2. User confirmation acknowledging receipt
        3. Graceful error handling if email service fails

    Args:
        request: HttpRequest object

    Returns:
        HttpResponse: Rendered contact form, or redirect to success

    Security Features:
        - Honeypot field spam detection
        - Email header validation
        - Form field sanitization
    """
    if request.method == "POST":
        form = ContactForm(request.POST)
        if form.is_valid():
            try:
                # Send as the site address: Gmail rejects mail claiming to
                # be from the visitor. Reply-to carries the visitor instead.
                # EmailMessage, not send_mail: only it takes reply_to.
                EmailMessage(
                    subject=(
                        f"Contact us: {form.cleaned_data['subject']}"
                    ),
                    body=(
                        f"Name: {form.cleaned_data['name']}\n"
                        f"Email: {form.cleaned_data['email']}\n"
                        f"Subject: {form.cleaned_data['subject']}\n\n"
                        f"{form.cleaned_data['message']}"
                    ),
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    to=[settings.DEFAULT_FROM_EMAIL],
                    reply_to=[form.cleaned_data["email"]],
                ).send(fail_silently=False)
            except Exception:
                form.add_error(
                    None,
                    "There was a problem sending your message. "
                    "Please try again later.",
                )
            else:
                # Save message, redirect to success, etc.
                ContactMessage.objects.create(
                    name=form.cleaned_data["name"],
                    email=form.cleaned_data["email"],
                    subject=form.cleaned_data["subject"],
                    message=form.cleaned_data["message"],
                )
                # Send confirmation email to user, from the site address
                send_mail(
                    subject="We've received your message",
                    message="Thank you for contacting modmixx! "
                    "The team will get back to you soon.",
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[form.cleaned_data["email"]],
                    fail_silently=True,
                )
                # Redirect so a refresh of the success page does not
                # resubmit the form.
                return redirect("contact_success")
    else:
        form = ContactForm()
    return render(request, "contact/contact.html", {"form": form})


def contact_success(request):
    """
    Display contact form submission success message.

    Simple view to confirm successful contact form submission.
    Accessed after successful form processing or direct URL.

    Args:
        request: HttpRequest object

    Returns:
        HttpResponse: Rendered success confirmation page
    """
    return render(request, "contact/contact_success.html")
