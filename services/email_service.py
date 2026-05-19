"""邮件发送服务。"""

import asyncio

import resend

from core.config import get_settings

settings = get_settings()
resend.api_key = settings.RESEND_API_KEY


class EmailService:
    """封装验证码邮件发送能力。"""

    async def send_verification_code(self, to_email: str, code: str) -> bool:
        """异步发送注册验证码邮件，失败返回 False。"""
        html_content = f"""
        <div style=\"font-family: Arial, sans-serif; padding: 20px;\">
            <h2>网盘注册验证</h2>
            <p>您的验证码是：<strong style=\"font-size: 24px; color: #007bff;\">{code}</strong></p>
            <p>该验证码在 5 分钟内有效。如果这不是您的操作，请忽略此邮件。</p>
        </div>
        """

        params: resend.Emails.SendParams = {
            "from": settings.EMAIL_FROM,
            "to": [to_email],
            "subject": "【轻云盘】请查收您的注册验证码",
            "html": html_content,
        }

        try:
            await asyncio.to_thread(resend.Emails.send, params)
            return True
        except Exception:
            return False


email_service = EmailService()
