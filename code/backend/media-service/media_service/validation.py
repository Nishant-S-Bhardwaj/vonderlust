"""Allowed media types and file-signature checks."""

IMAGE_TYPES = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
}
VIDEO_TYPES = {
    "video/mp4": "mp4",
    "video/webm": "webm",
    "video/quicktime": "mov",
}
SNIFF_BYTES = 64


def kind_for(content_type):
    if content_type in IMAGE_TYPES:
        return "image"
    if content_type in VIDEO_TYPES:
        return "video"
    return None


def extension_for(content_type):
    return IMAGE_TYPES.get(content_type) or VIDEO_TYPES.get(content_type)


def sniff(head):
    """Return the detected content family from the first bytes of a file, or None."""
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[4:8] == b"ftyp":
        return "video/quicktime" if head[8:12] == b"qt  " else "video/mp4"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm"
    return None


# MP4 and MOV share the ISO-BMFF container; browsers label them inconsistently.
_COMPATIBLE = {
    "video/mp4": {"video/mp4", "video/quicktime"},
    "video/quicktime": {"video/mp4", "video/quicktime"},
}


def matches(declared, head):
    detected = sniff(head)
    if detected is None:
        return False, "unrecognised file format"
    if detected == declared or detected in _COMPATIBLE.get(declared, set()):
        return True, None
    return False, f"file content is {detected}, not {declared}"
