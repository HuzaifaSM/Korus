from typing import List, Optional

class InputProvider:
    def text(self, prompt: str = "") -> str:
        raise NotImplementedError

    def confirm(self, prompt: str) -> bool:
        return self.text(prompt).strip().lower() == 'y'

    def pause(self, prompt: str = "\n[dim]Press Enter to continue...[/dim]") -> None:
        self.text(prompt)

class TerminalInput(InputProvider):
    def text(self, prompt: str = "") -> str:
        from scripts.styles import console # imported here, styles depends on this module
        return console.input(prompt)

class ScriptExhausted(Exception):
    pass

class ScriptedInput(InputProvider):
    def __init__(self, answers: Optional[List[str]] = None, default: Optional[str] = None):
        self.answers = list(answers or [])
        self.default = default # used once the queue is empty, None makes running dry an error
        self.prompts: List[str] = []

    def text(self, prompt: str = "") -> str:
        self.prompts.append(prompt)
        if self.answers:
            return self.answers.pop(0)
        if self.default is not None:
            return self.default
        raise ScriptExhausted(f"no scripted answer left for prompt: {prompt!r}")

_provider: InputProvider = TerminalInput()

def getInput() -> InputProvider:
    return _provider

def setInput(provider: InputProvider) -> None:
    global _provider
    _provider = provider

def ask(prompt: str = "") -> str:
    return _provider.text(prompt)
