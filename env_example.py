# env_example.py
# ===========================================
# MODMIXX ENVIRONMENT VARIABLES EXAMPLE
# ===========================================
# Copy this file to env.py and fill in your actual values
# Never commit the env.py file to version control
# Add env.py to your .gitignore file

import os

# Django Configuration
os.environ.setdefault("SECRET_KEY", "your-50-character-secret-key-here")
os.environ.setdefault("DEBUG", "True")  # Set to False for production
# Comma-separated bare hostnames, no scheme or trailing slash
os.environ.setdefault("ALLOWED_HOSTS", "localhost,127.0.0.1")
os.environ.setdefault("DATABASE_URL", "sqlite:///db.sqlite3")
# 1 is the Site a fresh database creates; only change this if
# you have created another site in django.contrib.sites.
os.environ.setdefault("SITE_ID", "1")

# AWS S3 Storage Configuration
os.environ.setdefault("AWS_ACCESS_KEY_ID", "your-aws-access-key-id")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "your-aws-secret-access-key")

# Email Configuration (Gmail SMTP)
os.environ.setdefault("EMAIL_HOST_USER", "your-email@gmail.com")
os.environ.setdefault("EMAIL_HOST_PASSWORD", "your-gmail-app-password")

# Google OAuth Configuration
os.environ.setdefault(
    "SOCIAL_AUTH_GOOGLE_OAUTH2_KEY", "your-google-oauth-client-id"
)
os.environ.setdefault(
    "SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET",
    "your-google-oauth-client-secret",
)

# OpenAI Moderations API (Content Moderation)
os.environ.setdefault("OPENAI_API_KEY", "your-openai-api-key")
# Optional; settings defaults this to omni-moderation-latest
os.environ.setdefault("OPENAI_MODERATION_MODEL", "omni-moderation-latest")

# AWS Rekognition Configuration
# Default fallback in settings
os.environ.setdefault("AWS_REGION", "eu-west-1")
os.environ.setdefault("IMAGE_MODERATION_ENABLED", "true")  # true/false
# Confidence threshold (0-100)
os.environ.setdefault("REKOG_MIN_CONFIDENCE", "80")
os.environ.setdefault("REKOGNITION_ACCESS_KEY", "your-rekognition-access-key")
os.environ.setdefault("REKOGNITION_SECRET", "your-rekognition-secret")

# reCAPTCHA Configuration
os.environ.setdefault("RECAPTCHA_PUBLIC_KEY", "your-recaptcha-public-key")
os.environ.setdefault("RECAPTCHA_PRIVATE_KEY", "your-recaptcha-private-key")
