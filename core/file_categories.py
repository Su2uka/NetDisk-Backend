"""文件分类与扩展名映射。"""

CATEGORY_EXTENSIONS: dict[str, set[str]] = {
    "image": {"jpg", "jpeg", "png", "gif", "bmp", "svg", "webp", "psd", "tiff", "ico", "raw"},
    "document": {
        "pdf",
        "doc",
        "docx",
        "xls",
        "xlsx",
        "ppt",
        "pptx",
        "txt",
        "csv",
        "rtf",
        "odt",
        "pages",
        "numbers",
        "key",
        "dwg",
        "dxf",
    },
    "video": {"mp4", "avi", "mkv", "mov", "wmv", "flv", "webm", "m4v", "3gp"},
    "audio": {"mp3", "wav", "flac", "aac", "ogg", "wma", "m4a", "aiff"},
}

# 顶层「其他」表示未归类的文件。各分类内的「其他」仅包含未单独列出的格式。
ALL_KNOWN_EXTENSIONS = set().union(*CATEGORY_EXTENSIONS.values())
SECONDARY_EXTENSIONS = {
    "image": {"tiff", "ico", "raw"},
    "document": {"rtf", "odt"},
    "video": {"webm", "m4v", "3gp"},
    "audio": {"m4a", "aiff"},
}
