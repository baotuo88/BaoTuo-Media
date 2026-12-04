import base64
import os
import re
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class AIError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(code)
        self.code, self.message, self.status = code, message, status


def cipher(variable='APP_SECRET_KEY') -> AESGCM:
    value = os.getenv(variable, '')
    if not re.fullmatch('[0-9a-fA-F]{64}', value):
        raise AIError('master_key_missing', '服务端缺少有效的 32 字节加密主密钥。', 503)
    return AESGCM(bytes.fromhex(value))


def seal(provider_id: UUID, key: str, variable='APP_SECRET_KEY') -> str:
    nonce = os.urandom(12)
    blob = cipher(variable).encrypt(nonce, key.encode(), b'baotuo/provider/v1/' + provider_id.bytes)
    return 'v1.' + base64.urlsafe_b64encode(nonce + blob).decode()


def unseal(provider_id: UUID, value: str | None, variable='APP_SECRET_KEY') -> str:
    if not value:
        raise AIError('key_missing', '供应商尚未配置 API Key。', 409)
    aes = cipher(variable)
    try:
        if not value.startswith('v1.'):
            raise ValueError
        blob = base64.b64decode(value[3:], altchars=b'-_', validate=True)
        return aes.decrypt(blob[:12], blob[12:], b'baotuo/provider/v1/' + provider_id.bytes).decode()
    except (ValueError, InvalidTag):
        raise AIError('key_decryption_failed', '无法解密凭据，请恢复匹配的主密钥或更换 API Key。', 409) from None
