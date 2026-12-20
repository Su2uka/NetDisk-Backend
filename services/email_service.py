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
        if not settings.RESEND_API_KEY:
            return False
        html_content = f"""
        <div style="margin:0; padding:32px 16px; background:#f5f7fb; font-family:Arial, 'Microsoft YaHei', sans-serif; color:#1f2937;">
            <div style="max-width:480px; margin:0 auto; background:#ffffff; border-radius:12px; padding:32px; box-shadow:0 8px 24px rgba(15, 23, 42, 0.06);">
                <h2 style="margin:0 0 16px; font-size:22px; font-weight:600; color:#111827;">
                    网盘注册验证
                </h2>

                <p style="margin:0 0 20px; font-size:15px; line-height:1.7; color:#4b5563;">
                    您正在注册网盘账号，请使用以下验证码完成验证：
                </p>

                <div style="margin:24px 0; padding:18px 24px; background:#f0f6ff; border-radius:10px; text-align:center;">
                    <span style="font-size:32px; font-weight:700; letter-spacing:4px; color:#2563eb;">
                        {code}
                    </span>
                </div>

                <p style="margin:0; font-size:14px; line-height:1.7; color:#6b7280;">
                    验证码 5 分钟内有效。若非本人操作，请忽略此邮件。
                </p>
            </div>
        </div>
        """

        params: resend.Emails.SendParams = {
            "from": settings.EMAIL_FROM,
            "to": [to_email],
            "subject": "【AeroDrive】请查收您的注册验证码",
            "html": html_content,
        }

        try:
            await asyncio.to_thread(resend.Emails.send, params)
            return True
        except Exception:
            return False


email_service = EmailService()
