"""
Google Drive Transport Abstraction for AIOS Pattern A Cloud Sync
Supports:
- `gdrive-cli`: Uses local `gdrive` CLI (Antigravity managed OAuth session)
- `api`: Uses Google Drive API v3 via Service Account JSON or OAuth2 Refresh Token (GitHub Actions)
"""
import base64
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from typing import Dict, List, Optional


def _parse_service_account_info(raw: str) -> Dict:
    s = (raw or "").strip()
    if s.startswith("{"):
        return json.loads(s)
    return json.loads(base64.b64decode(s).decode("utf-8"))


def is_storage_quota_error(exc: Exception) -> bool:
    msg = str(exc)
    return (
        "storageQuotaExceeded" in msg
        or "Service Accounts do not have storage quota" in msg
    )


class GDriveCLITransport:
    """Invokes bare `gdrive` CLI using --json output for deterministic parsing."""

    def __init__(self, cli_bin: str = "gdrive"):
        self.cli_bin = cli_bin
        self.is_service_account = False

    def _run_raw(self, args: List[str], retries: int = 3, with_json: bool = True) -> str:
        cmd = [self.cli_bin] + args + (["--json"] if with_json else [])
        last_err = ""
        for attempt in range(retries + 1):
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if proc.returncode == 0:
                return proc.stdout.strip()
            last_err = proc.stderr.strip() or proc.stdout.strip()
            if ("RATE_LIMIT_EXCEEDED" in last_err or "rateLimitExceeded" in last_err) and attempt < retries:
                time.sleep(2.0 * (2 ** attempt))
                continue
            break
        raise RuntimeError(f"gdrive failed ({' '.join(args)}): {last_err}")

    def _run_json(self, args: List[str], retries: int = 3):
        out = self._run_raw(args, retries=retries, with_json=True)
        if not out:
            return None
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            return out

    def _extract_id(self, res, fallback_name: str, parent_id: Optional[str] = None, folder_only: bool = False) -> str:
        if isinstance(res, dict) and res.get("id"):
            return res["id"]
        if isinstance(res, str):
            m = re.search(r"([A-Za-z0-9_-]{20,})", res)
            if m:
                return m.group(1)
        found = self.find_child(fallback_name, parent_id=parent_id, folder_only=folder_only)
        if found:
            return found
        raise RuntimeError(f"Could not determine Drive file ID for {fallback_name}: {res}")

    def find_child(self, name: str, parent_id: Optional[str] = None, folder_only: bool = False) -> Optional[str]:
        args = ["readonly", "search", "--name-exact", name, "--max", "10"]
        if parent_id:
            args.extend(["--parent-id", parent_id])
        if folder_only:
            args.extend(["--type", "folder"])
        data = self._run_json(args)
        items = data if isinstance(data, list) else (data.get("files") or data.get("items") or []) if isinstance(data, dict) else []
        for it in items:
            if it.get("name") == name:
                return it.get("id")
        return None

    def ensure_folder(self, name: str, parent_id: Optional[str] = None) -> str:
        existing = self.find_child(name, parent_id=parent_id, folder_only=True)
        if existing:
            return existing
        args = ["mutate", "mkdir", name]
        if parent_id:
            args.extend(["--parent", parent_id])
        res = self._run_json(args)
        return self._extract_id(res, name, parent_id=parent_id, folder_only=True)

    def upsert_file(
        self,
        local_path: Path,
        parent_id: str,
        remote_name: str,
        mime_type: Optional[str] = None,
        allow_create: bool = True,
    ) -> Optional[str]:
        src = Path(local_path)
        tmp_dir = None
        upload_path = src
        if src.name != remote_name:
            tmp_dir = tempfile.mkdtemp(prefix="aios_gdrive_")
            upload_path = Path(tmp_dir) / remote_name
            shutil.copy2(src, upload_path)

        try:
            existing_id = self.find_child(remote_name, parent_id=parent_id, folder_only=False)
            if existing_id:
                args = ["mutate", "update", existing_id, str(upload_path)]
                if mime_type:
                    args.extend(["--mime-type", mime_type])
                self._run_json(args)
                return existing_id
            if not allow_create:
                return None

            args = ["mutate", "upload", str(upload_path), "--parent", parent_id]
            if mime_type:
                args.extend(["--mime-type", mime_type])
            res = self._run_json(args)
            return self._extract_id(res, remote_name, parent_id=parent_id, folder_only=False)
        finally:
            if tmp_dir:
                shutil.rmtree(tmp_dir, ignore_errors=True)

    def download_file(self, file_id: str, out_path: Path) -> Path:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [self.cli_bin, "readonly", "download", file_id, "--out", str(out_path)]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"gdrive download failed: {proc.stderr.strip() or proc.stdout.strip()}")
        return out_path

    def get_url(self, file_id: str) -> str:
        proc = subprocess.run([self.cli_bin, "readonly", "url", file_id], capture_output=True, text=True, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip().splitlines()[-1].strip()
        return f"https://drive.google.com/open?id={file_id}"


class GoogleDriveAPITransport:
    """Headless Google Drive API v3 transport for GitHub Actions."""

    def __init__(self):
        from google.oauth2 import service_account
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        scopes = ["https://www.googleapis.com/auth/drive"]
        sa_raw = os.getenv("GDRIVE_SERVICE_ACCOUNT_JSON", "").strip()
        client_id = os.getenv("GDRIVE_CLIENT_ID", "").strip()
        client_secret = os.getenv("GDRIVE_CLIENT_SECRET", "").strip()
        refresh_token = os.getenv("GDRIVE_REFRESH_TOKEN", "").strip()

        if sa_raw:
            creds = service_account.Credentials.from_service_account_info(
                _parse_service_account_info(sa_raw),
                scopes=scopes,
            )
        elif client_id and client_secret and refresh_token:
            creds = Credentials(
                token=None,
                refresh_token=refresh_token,
                token_uri="https://oauth2.googleapis.com/token",
                client_id=client_id,
                client_secret=client_secret,
                scopes=scopes,
            )
        else:
            raise RuntimeError(
                "Missing Drive credentials: set GDRIVE_SERVICE_ACCOUNT_JSON "
                "or (GDRIVE_CLIENT_ID + GDRIVE_CLIENT_SECRET + GDRIVE_REFRESH_TOKEN)."
            )
        self.is_service_account = bool(sa_raw)
        self.service = build("drive", "v3", credentials=creds, cache_discovery=False)

    def find_child(self, name: str, parent_id: Optional[str] = None, folder_only: bool = False) -> Optional[str]:
        escaped = name.replace("'", "\\'")
        q_parts = [f"name = '{escaped}'", "trashed = false"]
        if parent_id:
            q_parts.append(f"'{parent_id}' in parents")
        if folder_only:
            q_parts.append("mimeType = 'application/vnd.google-apps.folder'")
        res = (
            self.service.files()
            .list(q=" and ".join(q_parts), fields="files(id, name)", pageSize=5, supportsAllDrives=True, includeItemsFromAllDrives=True)
            .execute()
        )
        files = res.get("files", [])
        return files[0]["id"] if files else None

    def ensure_folder(self, name: str, parent_id: Optional[str] = None) -> str:
        existing = self.find_child(name, parent_id=parent_id, folder_only=True)
        if existing:
            return existing
        meta = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
        if parent_id:
            meta["parents"] = [parent_id]
        created = self.service.files().create(body=meta, fields="id", supportsAllDrives=True).execute()
        return created["id"]

    def upsert_file(
        self,
        local_path: Path,
        parent_id: str,
        remote_name: str,
        mime_type: Optional[str] = None,
        allow_create: bool = True,
    ) -> Optional[str]:
        from googleapiclient.http import MediaFileUpload

        mtype = mime_type or mimetypes.guess_type(remote_name)[0] or "application/octet-stream"
        media = MediaFileUpload(str(local_path), mimetype=mtype, resumable=True)
        existing_id = self.find_child(remote_name, parent_id=parent_id, folder_only=False)
        if existing_id:
            updated = (
                self.service.files()
                .update(fileId=existing_id, media_body=media, fields="id", supportsAllDrives=True)
                .execute()
            )
            return updated["id"]
        if not allow_create:
            return None
        meta = {"name": remote_name, "parents": [parent_id]}
        created = (
            self.service.files()
            .create(body=meta, media_body=media, fields="id", supportsAllDrives=True)
            .execute()
        )
        return created["id"]

    def download_file(self, file_id: str, out_path: Path) -> Path:
        from googleapiclient.http import MediaIoBaseDownload

        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        request = self.service.files().get_media(fileId=file_id, supportsAllDrives=True)
        with open(out_path, "wb") as fh:
            downloader = MediaIoBaseDownload(fh, request)
            done = False
            while not done:
                _, done = downloader.next_chunk()
        return out_path

    def get_url(self, file_id: str) -> str:
        res = self.service.files().get(fileId=file_id, fields="webViewLink", supportsAllDrives=True).execute()
        return res.get("webViewLink") or f"https://drive.google.com/open?id={file_id}"


def create_transport(transport: str = "api"):
    if transport == "gdrive-cli":
        return GDriveCLITransport()
    return GoogleDriveAPITransport()


def ensure_aios_folder_tree(
    transport,
    root_folder_id: Optional[str] = None,
    root_name: str = "AIOS_Briefings",
) -> Dict[str, str]:
    root_id = (root_folder_id or "").strip() or transport.ensure_folder(root_name)
    archive_id = transport.ensure_folder("archive", parent_id=root_id)
    charts_id = transport.ensure_folder("charts", parent_id=root_id)
    state_id = transport.ensure_folder("state", parent_id=root_id)
    return {
        "root": root_id,
        "archive": archive_id,
        "charts": charts_id,
        "state": state_id,
    }
