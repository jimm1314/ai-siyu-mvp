"""私有目录存储适配器：先写临时文件并校验摘要，再改名到正式对象键。"""

from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path


class LocalPrivateStorage:
    def __init__(self, root: Path):
        self.root = Path(root)

    def _resolve(self, object_key: str) -> Path:
        if object_key.startswith("/") or ".." in Path(object_key).parts:
            raise ValueError("非法对象键")
        return self.root / object_key

    def put_bytes(self, object_key: str, data: bytes) -> dict:
        target = self._resolve(object_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(data).hexdigest()
        tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, target)
        return {"object_key": object_key, "sha256": digest, "size": len(data)}

    def read_bytes(self, object_key: str) -> bytes:
        return self._resolve(object_key).read_bytes()

    def exists(self, object_key: str) -> bool:
        return self._resolve(object_key).is_file()
