import asyncio

from contracts import ErrorCode
from contracts.errors import DomainError

from .vendor.apig_sdk import signer


class V11Signer:
    def __init__(self, ak: str, sk: str, region: str, security_token: str | None = None) -> None:
        self.ak, self.sk, self.region = ak, sk, region
        self.security_token = security_token

    async def sign(self, url: str, headers: dict[str, str], body: str) -> dict[str, str]:
        return await asyncio.to_thread(self._sign, url, headers, body)

    def _sign(self, url: str, headers: dict[str, str], body: str) -> dict[str, str]:
        if not url or not self.ak or not self.sk:
            raise DomainError(ErrorCode.CONFIG, "缺少 URL 或华为云 AK/SK")
        sig = signer.Signer(algorithm="V11-HMAC-SHA256", region_id=self.region)
        sig.Key, sig.Secret = self.ak, self.sk
        if self.security_token:
            headers = {**headers, "X-Security-Token": self.security_token}
        request = signer.HttpRequest(
            "POST", url, {**headers, "X-Sdk-Content-Sha256": "UNSIGNED-PAYLOAD"}, body
        )
        sig.Sign(request)
        return request.headers
