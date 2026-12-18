import mimetypes
import os

from django.core.exceptions import ValidationError


SIGNATURE_CHECKS = {
    '.pdf': lambda data: data.startswith(b'%PDF-'),
    '.doc': lambda data: data.startswith(b'\xd0\xcf\x11\xe0'),
    '.xls': lambda data: data.startswith(b'\xd0\xcf\x11\xe0'),
    '.docx': lambda data: data.startswith(b'PK'),
    '.xlsx': lambda data: data.startswith(b'PK'),
    '.jpg': lambda data: data.startswith(b'\xff\xd8\xff'),
    '.jpeg': lambda data: data.startswith(b'\xff\xd8\xff'),
    '.png': lambda data: data.startswith(b'\x89PNG\r\n\x1a\n'),
    '.txt': lambda data: True,
}


def validate_uploaded_file(
    uploaded_file,
    *,
    allowed_extensions,
    allowed_mime_types=None,
    max_size,
    size_message,
    extension_message,
    mime_message='Недопустимый MIME-тип файла.',
    signature_message='Содержимое файла не соответствует его формату.',
):
    """Проверяет размер, расширение, MIME-тип и сигнатуру загруженного файла."""
    if not uploaded_file:
        return
    size = getattr(uploaded_file, 'size', None)
    if size is None:
        try:
            size = uploaded_file.file.size
        except Exception:
            size = 0
    if size and size > max_size:
        raise ValidationError(size_message)

    name = (
        getattr(uploaded_file, 'original_name', '')
        or getattr(uploaded_file, 'name', '')
        or ''
    )
    extension = os.path.splitext(name)[1].lower()
    if extension not in allowed_extensions:
        raise ValidationError(extension_message)

    guessed_mime = mimetypes.guess_type(name)[0]
    browser_mime = getattr(uploaded_file, 'content_type', '') or ''
    mime_type = guessed_mime or browser_mime
    if allowed_mime_types and mime_type not in allowed_mime_types:
        raise ValidationError(mime_message)

    signature = b''
    try:
        uploaded_file.open('rb')
        signature = uploaded_file.read(16)
        uploaded_file.seek(0)
    except Exception:
        raise ValidationError(signature_message)
    check = SIGNATURE_CHECKS.get(extension)
    if check is None or not signature or not check(signature):
        raise ValidationError(signature_message)
