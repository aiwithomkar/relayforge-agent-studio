from __future__ import annotations

import hashlib
import json
import mimetypes
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_bundle(run_dir: Path, members: dict[str, bytes], source_digest: str) -> tuple[Path,dict[str,Any],str]:
    entries=[]
    for name,data in sorted(members.items()):
        entries.append({"path":name,"sha256":digest(data),"size_bytes":len(data),"mime_type":mimetypes.guess_type(name)[0] or "application/octet-stream"})
    manifest={"schemaVersion":1,"source_manifest_digest":source_digest,"entries":entries,"entry_count":len(entries)}
    manifest_bytes=(json.dumps(manifest,indent=2,sort_keys=True)+"\n").encode()
    out=BytesIO()
    with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as archive:
        for name,data in sorted(members.items()): archive.writestr(name,data)
        archive.writestr("bundle_manifest.json",manifest_bytes)
    payload=out.getvalue(); path=run_dir/"run_bundle.zip"; path.write_bytes(payload)
    manifest["manifest_sha256"]=digest(manifest_bytes)
    return path,manifest,digest(payload)

