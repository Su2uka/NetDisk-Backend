"""兼容层：保留旧导入路径，内部转发到 api.v1.dependencies。"""

from api.v1.dependencies import oauth2_scheme

__all__ = ["oauth2_scheme"]
