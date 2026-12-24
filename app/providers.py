"""Provider profiles, role assignment, OpenAI-compatible clients and offline test doubles.

A profile is a server (base URL plus where its key comes from). A role (embed, generate,
judge, rerank) is assigned a profile and a model name. Model names live in configuration, never here.
"""
from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np
import yaml

APIS = ("openai", "ollama", "azure")  # how a server is spoken to; see OllamaGenerator and _azure_problem
ROLES = ("embed", "generate", "judge", "rerank")

# transport(url, headers, payload) -> parsed JSON response; injectable so tests stay offline.
Transport = Callable[[str, dict, dict | None], dict]


class ConfigError(Exception):
    """The configuration is missing something or is inconsistent."""


class ProviderError(Exception):
    """A provider call failed or the server is not reachable."""


def on_this_computer(url: str) -> bool:
    """Whether a server address certainly points at this computer. Anything unclear counts as no."""
    try:
        host = urllib.parse.urlsplit(url).hostname or ""
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:  # not a valid address, or a name that is not localhost
        return False


def is_hosted(client: object) -> bool:
    """Whether what this embedder or generator is given leaves the computer. One that does not say counts as hosted."""
    return getattr(client, "hosted", True) is not False


@dataclass(frozen=True)
class Profile:
    name: str
    base_url: str
    api_key_env: str | None = None
    api_key_fallback: str | None = None  # a non-secret placeholder, for servers that ignore the key
    api: str = "openai"  # one of APIS

    def api_key(self) -> str:
        if self.api_key_env:
            value = os.environ.get(self.api_key_env)
            if value:
                return value
        if self.api_key_fallback:
            return self.api_key_fallback
        raise ConfigError(
            f"provider '{self.name}' needs an API key: set the environment variable "
            f"{self.api_key_env or '(api_key_env is not configured)'}"
        )


@dataclass(frozen=True)
class RoleAssignment:
    role: str
    profile: Profile
    model: str
    document_prefix: str = ""  # embed role only: some models expect a task prefix on each text
    query_prefix: str = ""
    add_headings: bool = False  # embed role only: embed each chunk with its page title and headings in front
    min_score: float | None = None  # embed role: a best match below this is not relevant; depends on the model
    send_temperature: bool = True  # generate and judge roles: false for models that reject the setting
    reasoning_effort: str = ""  # generate and judge roles: sent only when set; "none" turns thinking off in Ollama

    @property
    def hosted(self) -> bool:
        """Decided by the server's address, not its name. Ollama runs models tagged "cloud" on its own servers, even
        when it is called on this computer. Azure is never local, even through an address on this computer."""
        return self.profile.api == "azure" or not on_this_computer(self.profile.base_url) or self.model.lower().endswith(("-cloud", ":cloud"))

    def describe(self) -> str:
        """One line for logs and eval rows: which provider and model served this role."""
        return f"role={self.role} provider={self.profile.name} model={self.model} base_url={self.profile.base_url}"


@dataclass(frozen=True)
class Config:
    providers: dict[str, Profile]
    roles: dict[str, RoleAssignment]
    chunk_size: int = 800
    chunk_overlap: int = 100
    store_path: str = "data/{corpus}/index.sqlite"
    store_url_env: str = ""  # the environment variable with a PostgreSQL address; the index is in SQLite when this is empty
    hybrid: bool = False  # merge a keyword search into the vector search
    rerank: int = 0  # how many search results the rerank model puts in a new order; 0 is off
    tracing: bool = True  # save a trace of each question; see app/trace.py
    keep_traces_days: int = 30
    raw: dict = field(default_factory=dict, compare=False)

    def role(self, name: str) -> RoleAssignment:
        if name not in self.roles:
            raise ConfigError(f"no provider assigned to role '{name}'")
        return self.roles[name]


def _optional_number(role: str, key: str, value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"role '{role}': {key} must be a number, not {value!r}")
    return float(value)


def _count(where: str, key: str, value: object) -> int:
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ConfigError(f"{where}: {key} must be a whole number, 0 or more, not {value!r}")
    return value


def _flag(where: str, key: str, value: object) -> bool:
    if value is None or isinstance(value, bool):
        return bool(value)
    raise ConfigError(f"{where}: {key} must be true or false, not {value!r}")


def _azure_problem(spec: dict) -> str | None:
    """What stops this profile from working with Azure OpenAI's v1 API, which needs no api-version."""
    address = urllib.parse.urlsplit(str(spec["base_url"]).rstrip("/"))
    if address.scheme != "https" or address.path != "/openai/v1" or address.query:
        return "base_url must look like https://YOUR-RESOURCE.openai.azure.com/openai/v1"
    if not spec.get("api_key_env") or spec.get("api_key_fallback"):
        return "the key must come from the environment: set api_key_env and no api_key_fallback"
    return None


def _tracing(section: dict) -> dict:
    """Both settings have a default, so a config.yaml from before tracing still works."""
    enabled, days = section.get("enabled"), section.get("keep_days")
    if _count("tracing", "keep_days", 1 if days is None else days) < 1:
        raise ConfigError("tracing: keep_days must be 1 or more; to stop tracing, set enabled to false")
    return {"tracing": True if enabled is None else _flag("tracing", "enabled", enabled),
            "keep_traces_days": 30 if days is None else days}


def parse_config(data: dict) -> Config:
    providers: dict[str, Profile] = {}
    for name, spec in (data.get("providers") or {}).items():
        if not spec or not spec.get("base_url"):
            raise ConfigError(f"provider '{name}' needs a base_url")
        api = spec.get("api") or "openai"
        if api not in APIS:
            raise ConfigError(f"provider '{name}': api must be one of {', '.join(APIS)}, not {api!r}")
        if api == "azure" and (problem := _azure_problem(spec)):
            raise ConfigError(f"provider '{name}': {problem}")
        providers[name] = Profile(
            name=name,
            base_url=str(spec["base_url"]).rstrip("/"),
            api_key_env=spec.get("api_key_env"),
            api_key_fallback=spec.get("api_key_fallback"),
            api=api,
        )
    roles: dict[str, RoleAssignment] = {}
    for role, spec in (data.get("roles") or {}).items():
        if role not in ROLES:
            raise ConfigError(f"unknown role '{role}' (expected one of {', '.join(ROLES)})")
        provider = (spec or {}).get("provider")
        model = (spec or {}).get("model")
        if provider not in providers:
            raise ConfigError(f"role '{role}' uses unknown provider '{provider}'")
        if not model:
            raise ConfigError(f"role '{role}' needs a model name")
        roles[role] = RoleAssignment(
            role,
            providers[provider],
            str(model),
            document_prefix=str(spec.get("document_prefix") or ""),
            query_prefix=str(spec.get("query_prefix") or ""),
            add_headings=_flag(f"role '{role}'", "add_headings", spec.get("add_headings")),
            min_score=_optional_number(role, "min_score", spec.get("min_score")),
            send_temperature=spec.get("send_temperature") is None or _flag(
                f"role '{role}'", "send_temperature", spec["send_temperature"]),
            reasoning_effort=str(spec.get("reasoning_effort") or ""),
        )
    chunking = data.get("chunking") or {}
    store = data.get("store") or {}
    search = data.get("search") or {}
    return Config(
        providers=providers,
        roles=roles,
        chunk_size=int(chunking.get("size", 800)),
        chunk_overlap=int(chunking.get("overlap", 100)),
        store_path=str(store.get("path", "data/{corpus}/index.sqlite")),
        store_url_env=str(store.get("postgres_url_env") or ""),
        hybrid=_flag("search", "hybrid", search.get("hybrid")),
        rerank=_count("search", "rerank", search.get("rerank")),
        **_tracing(data.get("tracing") or {}),
        raw=data,
    )


def load_config(path: str | Path = "config.yaml") -> Config:
    path = Path(path)
    if not path.exists():
        raise ConfigError(f"{path} not found: copy config.example.yaml to {path} and edit it")
    try:
        return parse_config(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path} is not valid YAML: {exc}") from exc


# ---------------------------------------------------------------- interfaces


class Embedder(Protocol):
    model_name: str
    hosted: bool  # texts leave this computer; see is_hosted
    index_name: str  # what the store records: the model plus anything else that changes document vectors
    add_headings: bool  # ingest puts the page title and headings in front of each chunk before embedding it

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        """Embed passages for the index: an (n, dim) float32 array, one row per text."""

    def embed_query(self, text: str) -> np.ndarray:
        """Embed one question for searching the index: a (dim,) float32 vector."""


@dataclass(frozen=True)
class Reply:
    text: str
    usage: dict | None = None  # token counts, if the server reported them


class Generator(Protocol):
    model_name: str
    hosted: bool  # messages leave this computer; see is_hosted

    def generate(self, messages: list[dict], temperature: float = 0.0) -> str:
        """Return the model's reply text for chat-style messages."""

    def reply(self, messages: list[dict], temperature: float = 0.0) -> Reply:
        """The same, with the token counts of this reply."""


class Reranker(Protocol):
    model_name: str
    candidates: int  # how many search results to score

    def score(self, question: str, texts: Sequence[str]) -> list[float]:
        """How well each text answers the question, in the order given. Only comparable within one question."""


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict | None  # None when the model did not write valid JSON


class ToolModel(Protocol):
    model_name: str

    def choose_tools(self, messages: list[dict], tools: list[dict], temperature: float = 0.0) -> list[ToolCall]:
        """Return the tools the model wants to use next, or an empty list when it is done."""


# ---------------------------------------------------------------- OpenAI-compatible client


def _urllib_transport(url: str, headers: dict, payload: dict | None, timeout: float = 120) -> dict:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method="GET" if payload is None else "POST")
    # A proxy set in the environment would carry text meant for a server on this computer to another one.
    handlers = [urllib.request.ProxyHandler({})] if on_this_computer(url) else []
    try:
        with urllib.request.build_opener(*handlers).open(request, timeout=timeout) as response:
            reply = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        raise ProviderError(f"{url} returned HTTP {exc.code}: {body}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ProviderError(f"cannot reach {url}: {exc}") from exc
    except (http.client.HTTPException, ValueError) as exc:  # cut off half way, or not JSON, such as a proxy's error page
        raise ProviderError(f"{url} sent a reply that cannot be read: {exc!r}") from exc
    if not isinstance(reply, dict):
        raise ProviderError(f"{url} sent a reply that cannot be read: expected a JSON object")
    return reply


class _OpenAICompat:
    def __init__(self, assignment: RoleAssignment, transport: Transport | None = None):
        self.assignment = assignment
        self.model_name = assignment.model
        self.hosted = assignment.hosted
        self._transport = transport or _urllib_transport

    def _headers(self) -> dict:
        key = self.assignment.profile.api_key()
        login = {"api-key": key} if self.assignment.profile.api == "azure" else {"Authorization": f"Bearer {key}"}
        return {**login, "Content-Type": "application/json"}

    def _call(self, path: str, payload: dict | None) -> dict:
        return self._transport(f"{self.assignment.profile.base_url}{path}", self._headers(), payload)


class OpenAIEmbedder(_OpenAICompat):
    def __init__(self, assignment: RoleAssignment, transport: Transport | None = None, batch_size: int = 64):
        super().__init__(assignment, transport)
        self.batch_size = batch_size
        prefix = assignment.document_prefix
        self.add_headings = assignment.add_headings
        self.index_name = f"{assignment.model} document_prefix={prefix!r}" if prefix else assignment.model
        if self.add_headings:
            self.index_name += " add_headings"

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        return self._embed([self.assignment.document_prefix + text for text in texts])

    def embed_query(self, text: str) -> np.ndarray:
        return self._embed([self.assignment.query_prefix + text])[0]

    def _embed(self, texts: Sequence[str]) -> np.ndarray:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = list(texts[start : start + self.batch_size])
            reply = self._call("/embeddings", {"model": self.model_name, "input": batch})
            items = sorted(reply.get("data") or [], key=lambda item: item.get("index", 0))
            if len(items) != len(batch):
                raise ProviderError(f"{self.assignment.describe()} returned {len(items)} embeddings for {len(batch)} inputs")
            vectors.extend(item.get("embedding") for item in items)
        if not vectors:
            return np.zeros((0, 0), dtype=np.float32)
        try:
            matrix: np.ndarray = np.asarray(vectors, dtype=np.float32)
        except (TypeError, ValueError):  # not numbers, or not all the same length
            matrix = np.zeros(0)
        if matrix.ndim != 2 or not matrix.shape[1] or not np.isfinite(matrix).all():
            raise ProviderError(f"{self.assignment.describe()} returned an embedding that is empty, broken or of another length")
        return matrix


class OpenAIGenerator(_OpenAICompat):
    def __init__(self, assignment: RoleAssignment, transport: Transport | None = None):
        super().__init__(assignment, transport)
        self._latest = threading.local()  # requests can overlap, and each must see its own counts

    @property
    def last_usage(self) -> dict | None:
        """Token counts the server reported for the latest reply to this thread."""
        return getattr(self._latest, "usage", None)

    @last_usage.setter
    def last_usage(self, usage: dict | None) -> None:
        self._latest.usage = usage

    def reply(self, messages: list[dict], temperature: float = 0.0) -> Reply:
        return Reply(self.generate(messages, temperature), self.last_usage)

    def generate(self, messages: list[dict], temperature: float = 0.0) -> str:
        message = self._chat({"messages": messages, "temperature": temperature})
        if not isinstance(message.get("content"), str):
            raise ProviderError(f"{self.assignment.describe()} returned an unexpected reply shape")
        return message["content"]

    def choose_tools(self, messages: list[dict], tools: list[dict], temperature: float = 0.0) -> list[ToolCall]:
        """The tools the model wants to use next, or none. Its own words are dropped: only its choices are used."""
        message = self._chat({"messages": messages, "tools": tools, "temperature": temperature})
        try:
            return [_tool_call(call) for call in message.get("tool_calls") or []]
        except (KeyError, TypeError, AttributeError) as exc:
            raise ProviderError(f"{self.assignment.describe()} returned an unexpected reply shape") from exc

    def _chat(self, payload: dict) -> dict:
        payload = {"model": self.model_name, **payload}
        if not self.assignment.send_temperature:
            del payload["temperature"]
        if self.assignment.reasoning_effort:
            payload["reasoning_effort"] = self.assignment.reasoning_effort
        self.last_usage = None  # a failed call must not leave the previous reply's counts behind
        reply = self._call("/chat/completions", payload)
        if reply.get("system_fingerprint") == "fp_ollama":
            raise ProviderError(f"{self.assignment.describe()} is Ollama, which drops the start of a long prompt on this address "
                                f"without saying so: add 'api: ollama' to the provider '{self.assignment.profile.name}' in config.yaml")
        self.last_usage = reply.get("usage")
        return self._message(reply)

    def _message(self, reply: dict) -> dict:
        try:
            if reply["choices"][0].get("finish_reason") == "length":
                raise ProviderError(f"{self.assignment.describe()} ran out of tokens before finishing its reply: "
                                    "use a larger context window, fewer chunks or, for a thinking model, reasoning_effort: none")
            if reply["choices"][0].get("finish_reason") == "content_filter":
                raise ProviderError(f"{self.assignment.describe()} stopped its reply: the provider's content filter blocked it")
            return dict(reply["choices"][0]["message"])
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError(f"{self.assignment.describe()} returned an unexpected reply shape") from exc


class OllamaGenerator(OpenAIGenerator):
    """Chats through Ollama's own API, which can refuse a prompt that does not fit in the context window.

    Its OpenAI-compatible address drops the start of the prompt instead, with no error. That is where the rules are.
    """

    def _chat(self, payload: dict) -> dict:
        body = {"model": self.model_name, "stream": False, "options": {"temperature": payload["temperature"]},
                "messages": self._translated(payload["messages"]),
                "truncate": False,  # an error when the prompt is too long
                "shift": False}  # stop when the reply fills the window, instead of dropping the start to make room
        if "tools" in payload:
            body["tools"] = payload["tools"]
        effort = self.assignment.reasoning_effort
        if effort:
            body["think"] = False if effort == "none" else effort
        self.last_usage = None
        try:
            reply = self._transport(f"{self.assignment.profile.base_url.removesuffix('/v1')}/api/chat", self._headers(), body)
        except ProviderError as exc:
            if "exceeds the available context size" not in str(exc):
                raise
            raise ProviderError(f"the prompt is too long for {self.model_name}: use fewer chunks, or give the model a larger "
                                f"context window in Ollama ({exc})") from exc
        read, wrote = reply.get("prompt_eval_count"), reply.get("eval_count")
        if read is not None and wrote is not None:
            self.last_usage = {"prompt_tokens": read, "completion_tokens": wrote, "total_tokens": read + wrote}
        return self._message({"choices": [{"message": reply.get("message"), "finish_reason": reply.get("done_reason")}]})

    def _translated(self, messages: list[dict]) -> list[dict]:
        try:
            return _ollama_messages(messages)
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderError(f"cannot send the earlier tool calls to {self.model_name}: a result has no matching call, or a "
                                "call's arguments are not JSON") from exc


def _ollama_messages(messages: list[dict]) -> list[dict]:
    """Ollama wants tool arguments as an object, where the OpenAI format has JSON text, and results labelled by tool name."""
    names, out = {}, []
    for message in messages:
        if message.get("tool_calls"):
            calls = []
            for call in message["tool_calls"]:
                function = call["function"]
                names[call["id"]] = function["name"]
                calls.append({**call, "function": {**function, "arguments": json.loads(function["arguments"])}})
            message = {**message, "tool_calls": calls}
        elif message["role"] == "tool":
            message = {**message, "tool_name": names[message["tool_call_id"]]}
        out.append(message)
    return out


class HTTPReranker(_OpenAICompat):
    """Calls POST /rerank, which llama-server offers when started with --rerank."""

    def __init__(self, assignment: RoleAssignment, candidates: int, transport: Transport | None = None):
        super().__init__(assignment, transport)
        self.candidates = candidates

    def score(self, question: str, texts: Sequence[str]) -> list[float]:
        if not texts:
            return []
        reply = self._call("/rerank", {"model": self.model_name, "query": question, "documents": list(texts)})
        try:
            scores = {item["index"]: float(item["relevance_score"]) for item in reply["results"]}
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderError(f"{self.assignment.describe()} returned an unexpected reply shape") from exc
        if scores.keys() != set(range(len(texts))):
            raise ProviderError(f"{self.assignment.describe()} returned {len(scores)} scores for {len(texts)} texts")
        return [scores[i] for i in range(len(texts))]


def _tool_call(call: dict) -> ToolCall:
    arguments = call["function"]["arguments"]
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments or "{}")
        except ValueError:
            arguments = None
    return ToolCall(str(call.get("id") or ""), str(call["function"]["name"]), arguments if isinstance(arguments, dict) else None)


def require_local(assignment: RoleAssignment) -> None:
    """Refuse a model that runs somewhere else, for work that involves personal details."""
    if assignment.hosted:
        raise ConfigError(f"{assignment.describe()}: this needs a model that runs on this computer, "
                          "because it handles personal details")


def check_role(assignment: RoleAssignment, probe: bool = False, transport: Transport | None = None) -> str:
    """Start-up check. Confirms the key is available; with probe=True also that the server answers.

    Returns the role description for logging. Raises ConfigError or ProviderError with a clear message.
    """
    assignment.profile.api_key()
    if probe:
        client = _OpenAICompat(assignment, transport)
        try:
            client._call("/models", None)
        except ProviderError as exc:
            raise ProviderError(f"{assignment.describe()}: server not reachable ({exc})") from exc
    return assignment.describe()


def build_embedder(config: Config, role: str = "embed", transport: Transport | None = None) -> Embedder:
    return OpenAIEmbedder(config.role(role), transport)


def build_generator(config: Config, role: str = "generate", transport: Transport | None = None) -> Generator:
    assignment = config.role(role)
    return (OllamaGenerator if assignment.profile.api == "ollama" else OpenAIGenerator)(assignment, transport)


def build_reranker(config: Config | None, transport: Transport | None = None) -> Reranker | None:
    """None when reranking is off. The model must be local: it reads every search result, whatever its source allows."""
    if config is None or not config.rerank:
        return None
    assignment = config.role("rerank")
    if assignment.hosted:
        raise ConfigError(f"{assignment.describe()}: the rerank model must run on this computer, because search results "
                          "can include text that may not be sent to a hosted model")
    return HTTPReranker(assignment, config.rerank, transport)


# ---------------------------------------------------------------- offline test doubles

_WORD = re.compile(r"[a-z0-9]+")


class HashEmbedder:
    """Deterministic bag-of-words embedder for tests. Texts sharing words get similar vectors.

    Not a real model: it only lets retrieval and store tests run with no model server.
    """

    add_headings = False
    hosted = False

    def __init__(self, dim: int = 256):
        self.dim = dim
        self.model_name = self.index_name = f"hash-embedder-{dim}"

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed_documents([text])[0]

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in _WORD.findall(text.lower()):
                digest = hashlib.blake2b(word.encode("utf-8"), digest_size=8).digest()
                number = int.from_bytes(digest, "big")
                out[row, number % self.dim] += 1.0 if (number >> 63) & 1 else -1.0
            norm = np.linalg.norm(out[row])
            if norm:
                out[row] /= norm
        return out


class FakeGenerator:
    """Returns scripted replies and records the messages it was given."""

    hosted = False

    def __init__(self, replies: Sequence[str] | Callable[[list[dict]], str] = ("ok",), model_name: str = "fake-model"):
        self.model_name = model_name
        self.calls: list[list[dict]] = []
        self._replies = replies
        self._index = 0

    def generate(self, messages: list[dict], temperature: float = 0.0) -> str:
        self.calls.append(messages)
        if callable(self._replies):
            return self._replies(messages)
        reply = self._replies[min(self._index, len(self._replies) - 1)]
        self._index += 1
        return reply

    def reply(self, messages: list[dict], temperature: float = 0.0) -> Reply:
        return Reply(self.generate(messages, temperature))


class FakeToolModel:
    """Makes scripted tool calls, given as (name, arguments) pairs per turn, and records what it was shown."""

    def __init__(self, *turns: Sequence[tuple[str, dict | None]] | Exception, model_name: str = "fake-model"):
        self.model_name = model_name
        self.calls: list[list[dict]] = []
        self._turns = list(turns)

    def choose_tools(self, messages: list[dict], tools: list[dict], temperature: float = 0.0) -> list[ToolCall]:
        self.calls.append([dict(message) for message in messages])
        turn = self._turns.pop(0) if self._turns else []
        if isinstance(turn, Exception):
            raise turn
        return [ToolCall(f"call-{len(self.calls)}-{i}", name, arguments) for i, (name, arguments) in enumerate(turn)]
