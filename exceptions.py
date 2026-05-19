"""项目统一异常定义中心。"""

from fastapi import HTTPException, status


class FileServiceError(HTTPException):
    """文件业务异常基类。"""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(status_code=status_code, detail=detail)


class StorageCapacityExceededError(FileServiceError):
    """用户存储容量不足。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="存储容量不足",
        )


class ParentFolderNotFoundError(FileServiceError):
    """上传目标父目录不存在。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="父目录不存在",
        )


class PhysicalUploadFailedError(FileServiceError):
    """上传对象存储失败。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="文件上传到对象存储失败",
        )


class FileTransactionFailedError(FileServiceError):
    """文件元数据入库失败。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="文件入库失败",
        )


class FileNotFoundOrDeniedError(FileServiceError):
    """文件不存在，或当前用户无权访问该文件。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="文件不存在或无权限访问",
        )


class FileNotInTrashError(FileServiceError):
    """目标节点未进入回收站，禁止彻底删除。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="仅允许彻底删除回收站中的文件",
        )


class FolderDownloadNotSupportedError(FileServiceError):
    """仅支持单文件下载，文件夹需走独立解析流程。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该接口仅支持单文件下载，文件夹需单独解析",
        )


class DownloadUrlGenerateFailedError(FileServiceError):
    """下载直链生成失败（对象存储异常或参数异常）。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="下载链接生成失败",
        )


class FolderNotFoundOrDeniedError(FileServiceError):
    """文件夹不存在，或当前用户无权访问该文件夹。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="文件夹不存在或无权限访问",
        )

class FavoriteNotFoundError(FileServiceError):
    """鐩爣鏂囦欢鏈湪鏀惰棌涓€?"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="该文件不在收藏中",
        )


class ShareServiceError(HTTPException):
    """分享业务异常基类。"""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(status_code=status_code, detail=detail)


class ShareTargetFileNotFoundError(ShareServiceError):
    """创建分享时，目标文件不存在或无权限。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="分享目标不存在或无权限访问",
        )


class ShareUnavailableError(ShareServiceError):
    """分享不可用（不存在、过期、被取消）。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="分享已失效或被取消",
        )


class ShareExtractCodeInvalidError(ShareServiceError):
    """提取码错误。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="提取码错误",
        )


class ShareTokenInvalidError(ShareServiceError):
    """分享访问令牌非法或过期。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="分享凭证无效或已过期",
        )


class ShareAccessDeniedError(ShareServiceError):
    """分享目录越权访问。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="无权访问该分享目录",
        )


class ShareNotFoundError(ShareServiceError):
    """鍒嗕韩璁板綍涓嶅瓨鍦ㄣ€?"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="分享不存在",
        )


class ShareOperationDeniedError(ShareServiceError):
    """褰撳墠鐢ㄦ埛鏃犳潈鎿嶄綔璇ュ垎浜€?"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="无权操作该分享",
        )


class ShareTargetFolderNotFoundError(ShareServiceError):
    """转存目标目录不存在或无权限。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="目标目录不存在或无权限访问",
        )


class ShareSourceFileInvalidError(ShareServiceError):
    """转存源文件不在分享范围内或不存在。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="存在非法 source_file_ids，不在分享范围内",
        )


class AuthServiceError(HTTPException):
    """认证业务异常基类。"""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(status_code=status_code, detail=detail)


class EmailAlreadyRegisteredError(AuthServiceError):
    """邮箱已注册。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="该邮箱已注册",
        )


class RefreshTokenInvalidOrExpiredError(AuthServiceError):
    """刷新令牌无效或已过期。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="刷新令牌无效或已过期",
        )


class VerificationCodeSendFailedError(AuthServiceError):
    """验证码邮件发送失败。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="验证码邮件发送失败，请稍后重试",
        )


class VerificationCodeInvalidOrExpiredError(AuthServiceError):
    """验证码错误或已过期。"""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="验证码错误或已过期",
        )
