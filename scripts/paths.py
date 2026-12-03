from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def rootPath(*parts: str) -> str:
    """Absolute path to a file or folder inside the Korus folder, e.g. rootPath('scripts', 'items', 'data', 'affixes.json')"""
    return ROOT.joinpath(*parts).as_posix()

def rootDir(*parts: str) -> str:
    """Same as rootPath, but with a trailing slash, for the folder constants that get joined by f-string (f"{PATH}{name}")"""
    return rootPath(*parts) + "/"
