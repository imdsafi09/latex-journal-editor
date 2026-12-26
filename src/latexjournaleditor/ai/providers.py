"""Optional language model providers.

Off by default. The rest of the application never imports this module unless the
user has chosen a provider. Keys are kept in the Windows Credential Manager.
"""

from __future__ import annotations

import ipaddress
import json
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlparse

from ..core.process import CancelToken
from ..core.settings import Settings

SERVICE = "LaTeXJournalEditor"
OLD_SERVICE = "GalleyStudio"  # the first name of the program
CLAUDE_MODELS = ["claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5", "claude-fable-5-2"]
OLLAMA = "http://localhost:11434/v1"
OnText = Callable[[str], None]


class AIError(RuntimeError):
    pass


def get_key(provider: str) -> str:
    try:
        import keyring

        return keyring.get_password(SERVICE, provider) or keyring.get_password(OLD_SERVICE, provider) or ""
    except Exception:  # no credential store on this system
        return ""


def set_key(provider: str, key: str) -> None:
    import keyring

    if key:
        keyring.set_password(SERVICE, provider, key)
    for s in (OLD_SERVICE,) if key else (SERVICE, OLD_SERVICE):
        if keyring.get_password(s, provider):
            keyring.delete_password(s, provider)


def is_local(url: str) -> bool:
    """True if requests to this address stay on this computer."""
    h = urlparse(url).hostname or ""
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


@dataclass
class Claude:
    model: str = CLAUDE_MODELS[0]
    key: str = ""
    name = "Claude (Anthropic)"
    remote = True

    @property
    def destination(self) -> str:
        return "api.anthropic.com"

    def ask(self, system: str, user: str, on_text: OnText = lambda s: None, token: CancelToken | None = None) -> str:
        try:
            import anthropic
        except ImportError:
            raise AIError("The Claude provider needs the anthropic package: pip install latex-journal-editor[ai]") from None
        try:
            # Without a stored key the SDK looks for its own sign-in or ANTHROPIC_API_KEY.
            client = anthropic.Anthropic(api_key=self.key) if self.key else anthropic.Anthropic()
            extra = {} if "haiku" in self.model else {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
            with client.beta.messages.stream(model=self.model, max_tokens=64000, system=system, messages=[{"role": "user", "content": user}],
                                             output_config={"effort": "medium"}, **extra) as stream:
                for event in stream:
                    if token and token.cancelled:
                        raise InterruptedError("cancelled")
                    if event.type == "content_block_delta" and event.delta.type == "text_delta":
                        on_text(event.delta.text)
                msg = stream.get_final_message()
        except anthropic.AuthenticationError:
            raise AIError("Claude did not accept the sign-in. Check the API key in the AI settings.") from None
        except anthropic.RateLimitError:
            raise AIError("The rate limit is reached. Try again later.") from None
        except anthropic.APIStatusError as e:
            raise AIError(f"Claude returned an error ({e.status_code}): {e.message}") from None
        except anthropic.APIConnectionError:
            raise AIError("Claude could not be reached. Check the internet connection.") from None
        except (anthropic.AnthropicError, TypeError) as e:  # no credentials at all
            raise AIError(f"Claude could not be used: {e}") from None
        if msg.stop_reason == "refusal":
            raise AIError("The model declined this request.")
        if msg.stop_reason == "max_tokens":
            raise AIError("The answer was cut off. Select a shorter passage.")
        return "".join(b.text for b in msg.content if b.type == "text")


@dataclass
class Compatible:
    """Any server with the chat completions interface: Ollama, LM Studio, llama.cpp, vLLM and others."""

    base_url: str = OLLAMA
    model: str = ""
    key: str = ""

    @property
    def remote(self) -> bool:
        return not is_local(self.base_url)

    @property
    def name(self) -> str:
        return f"Server at {self.destination}"

    @property
    def destination(self) -> str:
        return urlparse(self.base_url).netloc

    def _open(self, path: str, body: dict | None = None, timeout: float = 300):
        if self.remote and not self.base_url.startswith("https://"):
            raise AIError("A server on another computer must use https.")
        h = {"Content-Type": "application/json", "User-Agent": "LaTeXJournalEditor"}
        if self.key:
            h["Authorization"] = f"Bearer {self.key}"
        req = urllib.request.Request(self.base_url.rstrip("/") + path, json.dumps(body).encode() if body else None, h)
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            raise AIError(f"The server returned an error ({e.code}): {e.read(500).decode('utf-8', 'replace')}") from None
        except OSError as e:
            raise AIError(f"The server at {self.destination} does not answer: {e}") from None

    def models(self) -> list[str]:
        with self._open("/models", timeout=8) as r:
            return sorted(m["id"] for m in json.load(r).get("data", []))

    def ask(self, system: str, user: str, on_text: OnText = lambda s: None, token: CancelToken | None = None) -> str:
        if not self.model:
            raise AIError("Choose a model in the AI settings.")
        out, why = [], ""
        with self._open("/chat/completions", {"model": self.model, "stream": True, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}) as r:
            for line in r:
                if token and token.cancelled:
                    raise InterruptedError("cancelled")
                s = line.decode("utf-8", "replace").strip()
                if not s.startswith("data:") or s == "data: [DONE]":
                    continue
                try:
                    c = json.loads(s[5:])["choices"][0]
                except (ValueError, KeyError, IndexError):
                    continue
                t = (c.get("delta") or {}).get("content") or ""
                why = c.get("finish_reason") or why
                out.append(t)
                on_text(t)
        if why == "length":
            raise AIError("The answer was cut off. Select a shorter passage.")
        return "".join(out)


def from_settings(s: Settings) -> Claude | Compatible | None:
    p = s.get("ai.provider")
    if p == "claude":
        return Claude(s.get("ai.model") or CLAUDE_MODELS[0], get_key("claude"))
    if p == "compatible":
        return Compatible(s.get("ai.base_url") or OLLAMA, s.get("ai.model"), get_key("compatible"))
    return None
