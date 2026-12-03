import json
from os import makedirs
from os.path import exists, dirname
from .paths import rootPath

SETTINGS_PATH = rootPath("settings", "settings.json")

def loadSettings() -> dict:
    if not exists(SETTINGS_PATH):
        return {}
    try:
        with open(SETTINGS_PATH, 'r') as f:
            return json.load(f)
    except Exception:
        return {}

def saveSettings(settings: dict):
    makedirs(dirname(SETTINGS_PATH), exist_ok=True)
    with open(SETTINGS_PATH, 'w') as f:
        json.dump(settings, f, indent=4)

def setLastUsedAccountId(accountId):
    settings = loadSettings()
    settings['lastUsedAccountId'] = accountId
    saveSettings(settings)

