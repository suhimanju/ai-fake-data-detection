"""Folder picker: list the folders (and optionally files) of the computer that runs the app. Administrators only."""
from fastapi import APIRouter, Depends, HTTPException, Query, status

from aivd import fsbrowse

from .. import security

router = APIRouter(prefix="/fs", tags=["Folder picker"])


@router.get("/browse", summary="List the folders at a path on the computer that runs the app (empty path = drives and shortcuts)")
def browse(path: str = "", files: bool = Query(False, description="also list files (to pick a ZIP or a file)"),
           marker: str | None = Query(None, max_length=100, description="flag folders that contain this file, e.g. config.json"),
           user=Depends(security.require_any("datasets.import", "models.manage"))):
    """Names only: file contents are never read and nothing is changed. Works for Windows, macOS and Linux paths."""
    try:
        return fsbrowse.browse(path, files, marker)
    except (FileNotFoundError, NotADirectoryError, PermissionError) as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
