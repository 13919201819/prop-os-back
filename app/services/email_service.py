import asyncio
import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Dict, Any
import httpx
from app.core.config import settings

logger = logging.getLogger("propos.email")

# Storage for active OTP codes in-memory (email -> { code, expires_at })
OTP_STORE: Dict[str, Dict[str, Any]] = {}


def _send_smtp_sync(to_email: str, subject: str, html_content: str) -> Dict[str, Any]:
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"{settings.BREVO_FROM_NAME} <{settings.BREVO_FROM_EMAIL}>"
    msg["To"] = to_email
    msg.attach(MIMEText(html_content, "html", "utf-8"))

    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=8) as server:
        if settings.SMTP_USE_TLS:
            server.starttls()
        server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        server.sendmail(settings.BREVO_FROM_EMAIL, [to_email], msg.as_string())

    return {"sent": True, "provider": "smtp", "status_code": 200, "error": None, "message_id": "smtp-ok"}


async def send_brevo_otp_email(
    to_email: str,
    otp_code: str,
    user_name: str = "",
    is_password_reset: bool = False
) -> Dict[str, Any]:
    """
    Dispatches a real-time transactional email containing the 6-digit OTP code
    via the Brevo (Sendinblue) API (with optional SMTP fallback).
    Returns structured delivery status so callers never silently mask failures.
    """
    url = "https://api.brevo.com/v3/smtp/email"
    headers = {
        "accept": "application/json",
        "api-key": settings.BREVO_API_KEY,
        "content-type": "application/json"
    }

    recipient_name = user_name or to_email.split("@")[0]

    if is_password_reset:
        subject_title = f"[{otp_code}] Your PropOS Password Reset Code"
        email_header_title = "PropOS Password Reset"
        message_body = "We received a request to reset your password for your <strong>PropOS</strong> account. Please use the 6-digit verification code below to reset your password:"
    else:
        subject_title = f"[{otp_code}] Your PropOS Account Verification Code"
        email_header_title = "PropOS Account Verification"
        message_body = "Thank you for registering with <strong>PropOS</strong>. To complete your account signup and access your workspace dashboard, please use the 6-digit verification code below:"

    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
      <meta charset="utf-8">
      <title>{email_header_title}</title>
      <style>
        body {{ font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background-color: #0f172a; color: #f8fafc; margin: 0; padding: 0; }}
        .container {{ max-width: 580px; margin: 40px auto; background: #1e293b; border-radius: 16px; padding: 36px; border: 1px solid #334155; box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.5); }}
        .header {{ text-align: center; padding-bottom: 24px; border-bottom: 1px solid #334155; }}
        .logo {{ font-size: 28px; font-weight: 800; color: #38bdf8; letter-spacing: -0.5px; }}
        .subtitle {{ font-size: 14px; color: #94a3b8; margin-top: 4px; }}
        .content {{ padding: 32px 0; text-align: center; }}
        .greeting {{ font-size: 18px; color: #cbd5e1; margin-bottom: 16px; text-align: left; }}
        .message {{ font-size: 15px; color: #94a3b8; line-height: 1.6; text-align: left; margin-bottom: 28px; }}
        .otp-box {{ background: #0f172a; border: 2px dashed #0284c7; border-radius: 12px; padding: 20px; display: inline-block; margin: 10px 0 24px; width: 80%; }}
        .otp-code {{ font-size: 38px; font-weight: 800; letter-spacing: 10px; color: #38bdf8; font-family: monospace; }}
        .warning {{ font-size: 13px; color: #f59e0b; margin-top: 16px; background: rgba(245, 158, 11, 0.1); padding: 10px 14px; border-radius: 8px; text-align: left; }}
        .footer {{ border-top: 1px solid #334155; padding-top: 20px; text-align: center; font-size: 12px; color: #64748b; margin-top: 28px; }}
      </style>
    </head>
    <body>
      <div class="container">
        <div class="header">
          <div class="logo">🏙️ PropOS</div>
          <div class="subtitle">Real Estate AI Sales & SaaS Automation Platform</div>
        </div>
        <div class="content">
          <div class="greeting">Hello {recipient_name},</div>
          <div class="message">
            {message_body}
          </div>
          <div class="otp-box">
            <div class="otp-code">{otp_code}</div>
          </div>
          <div class="warning">
            ⚠️ This code is valid for <strong>5 minutes</strong>. For security reasons, please do not share this code with anyone.
          </div>
        </div>
        <div class="footer">
          Sent automatically by <strong>{settings.BREVO_FROM_NAME}</strong> &bull; <a href="{settings.FRONTEND_URL}" style="color: #38bdf8; text-decoration: none;">{settings.APP_DOMAIN}</a><br>
          If you did not request this verification code, please ignore this email.
        </div>
      </div>
    </body>
    </html>
    """

    payload = {
        "sender": {
            "name": settings.BREVO_FROM_NAME,
            "email": settings.BREVO_FROM_EMAIL
        },
        "to": [
            {
                "email": to_email,
                "name": recipient_name
            }
        ],
        "subject": subject_title,
        "htmlContent": html_content
    }

    brevo_error = None
    brevo_status = None

    if settings.BREVO_API_KEY:
        try:
            logger.info(f"Dispatching Brevo OTP email to: {to_email} (From: {settings.BREVO_FROM_EMAIL})")
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.post(url, headers=headers, json=payload)
                brevo_status = response.status_code

                if response.status_code in (200, 201, 202):
                    msg_id = response.json().get("messageId", "OK")
                    logger.info(f"Brevo OTP email delivered to {to_email}. MessageID: {msg_id}")
                    return {
                        "sent": True,
                        "provider": "brevo",
                        "status_code": response.status_code,
                        "error": None,
                        "message_id": msg_id
                    }

                try:
                    brevo_error = response.json().get("message") or response.text
                except Exception:
                    brevo_error = response.text
                logger.error(f"Brevo API error ({response.status_code}): {response.text}")
        except Exception as e:
            brevo_error = str(e)
            logger.error(f"Failed to dispatch Brevo OTP email to {to_email}: {brevo_error}", exc_info=True)
    else:
        brevo_error = "BREVO_API_KEY is not configured."

    # Optional SMTP fallback if configured
    if settings.SMTP_HOST and settings.SMTP_USER and settings.SMTP_PASSWORD:
        try:
            return await asyncio.to_thread(_send_smtp_sync, to_email, subject_title, html_content)
        except Exception as smtp_err:
            logger.error(f"SMTP fallback error for {to_email}: {smtp_err}", exc_info=True)
            brevo_error = f"Brevo: {brevo_error}; SMTP: {smtp_err}"

    return {
        "sent": False,
        "provider": "brevo",
        "status_code": brevo_status,
        "error": brevo_error or "Email delivery failed",
        "message_id": None
    }


async def send_trial_expiry_email(
    to_email: str,
    user_name: str,
    tenant_name: str,
    phase: str,
    days_remaining: int = 0,
) -> Dict[str, Any]:
    """
    Dispatch a real transactional trial warning / revocation email via Brevo or SMTP.
    """
    clean_email = (to_email or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        return {"sent": False, "error": "Invalid recipient email"}

    recipient_name = user_name or clean_email.split("@")[0]
    if phase == "revoked":
        subject_title = f"[Action Required] {tenant_name} Trial & Grace Period Expired — Account Revoked"
        headline = "Your PropOS Free Trial & Export Window Have Ended"
        body_copy = (
            f"Your 30-day free trial and 7-day data download window for <strong>{tenant_name}</strong> have expired. "
            "Workspace access and account login with this email have been suspended until you activate a paid plan."
        )
    elif phase == "grace_export":
        subject_title = f"[Urgent] {tenant_name} Free Trial Ended — {max(1, days_remaining)} Days Left to Download Data"
        headline = f"Trial Ended — {max(1, days_remaining)} Day(s) Remaining to Export Data"
        body_copy = (
            f"Your 30-day free trial for <strong>{tenant_name}</strong> has expired. All workspace operations are now paused. "
            f"You have <strong>{max(1, days_remaining)} day(s)</strong> remaining to download/export your CRM leads, quotes, bookings, and project data before your account is revoked. "
            "Activate a paid plan anytime to restore full access immediately."
        )
    else:
        subject_title = f"[Reminder] {tenant_name} Free Trial Expiring in {max(1, days_remaining)} Day(s)"
        headline = f"Only {max(1, days_remaining)} Day(s) Left in Your 30-Day Free Trial"
        body_copy = (
            f"Your 30-day free trial for <strong>{tenant_name}</strong> is expiring soon. "
            "Activate a subscription plan before the trial ends to avoid interruption—after expiration you will only have a 7-day data export window before access is revoked."
        )

    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="utf-8"><title>{subject_title}</title></head>
    <body style="font-family: Arial, sans-serif; background:#0b1120; color:#f8fafc; padding:32px;">
      <div style="max-width:560px; margin:0 auto; background:#111827; border:1px solid #334155; border-radius:16px; padding:28px;">
        <h2 style="color:#38bdf8; margin-top:0;">{headline}</h2>
        <p style="color:#cbd5e1; font-size:14px;">Hello {recipient_name},</p>
        <p style="color:#94a3b8; font-size:14px; line-height:1.6;">{body_copy}</p>
        <div style="margin-top:20px; padding:12px 16px; border-radius:10px; background:#1e293b; color:#fbbf24; font-size:13px;">
          Sign in to PropOS and click <strong>Activate Paid Plan</strong> to restore uninterrupted access.
        </div>
      </div>
    </body>
    </html>
    """

    payload = {
        "sender": {"name": settings.BREVO_FROM_NAME, "email": settings.BREVO_FROM_EMAIL},
        "to": [{"email": clean_email, "name": recipient_name}],
        "subject": subject_title,
        "htmlContent": html_content,
    }
    if settings.BREVO_API_KEY:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.post(
                    "https://api.brevo.com/v3/smtp/email",
                    headers={"accept": "application/json", "api-key": settings.BREVO_API_KEY, "content-type": "application/json"},
                    json=payload,
                )
                if resp.status_code in (200, 201, 202):
                    return {"sent": True, "provider": "brevo", "status_code": resp.status_code}
        except Exception as err:
            logger.warning(f"Trial email dispatch notice for {clean_email}: {err}")

    if settings.SMTP_HOST and settings.SMTP_USER and settings.SMTP_PASSWORD:
        try:
            return await asyncio.to_thread(_send_smtp_sync, clean_email, subject_title, html_content)
        except Exception as smtp_err:
            logger.warning(f"Trial SMTP dispatch notice: {smtp_err}")

    return {"sent": False, "error": "Email provider unavailable or unconfigured"}
