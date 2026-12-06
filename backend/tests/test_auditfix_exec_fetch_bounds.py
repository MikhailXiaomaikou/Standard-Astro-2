"""Audit-fix regressions for bounded fetches and prompt transport.

X7  arXiv table extraction streams its downloads under a size cap and
    removes the gzip layer of an e-print under its own cap, so neither an
    oversized response nor a decompression bomb is ever buffered whole;
X8  the Kimi CLI bridge can keep the prompt out of argv (opt-in stdin).
"""

from __future__ import annotations

import asyncio
import gzip
import io
import tarfile
import tracemalloc
import zlib

import httpx
import pytest

from app.api import arxiv

MIB = 1 << 20

LATEX_TABLE = r"""
\begin{table}
\caption{Line fluxes}
\label{tab:lines}
\begin{tabular}{lcc}
\hline
Source & Redshift & Flux \\
\hline
A1 & 2.10 & 3.4 \\
B2 & 3.25 & 1.2 \\
\hline
\end{tabular}
\end{table}
"""


def _gzip_of_repeated(byte: bytes, expanded_size: int) -> bytes:
    """gzip stream that expands to `expanded_size`, built without holding it."""
    compressor = zlib.compressobj(9, zlib.DEFLATED, 31)
    chunk = byte * MIB
    out = bytearray()
    for _ in range(expanded_size // MIB):
        out += compressor.compress(chunk)
    out += compressor.flush()
    return bytes(out)


class _Zeros(io.RawIOBase):
    """File-like source of `size` zero bytes for tarfile.addfile."""

    def __init__(self, size: int) -> None:
        self._left = size

    def readable(self) -> bool:
        return True

    def read(self, n: int = -1) -> bytes:
        take = self._left if n is None or n < 0 else min(n, self._left)
        self._left -= take
        return b"\0" * take


def _tar_gz(members: dict[str, bytes], *, padding_member_size: int = 0) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, payload in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
        if padding_member_size:
            info = tarfile.TarInfo("figures/huge.dat")
            info.size = padding_member_size
            archive.addfile(info, _Zeros(padding_member_size))
    return buffer.getvalue()


# ---------------------------------------------------------------- X7: decompression


def test_gzip_bomb_is_refused_without_being_expanded(monkeypatch):
    monkeypatch.setattr(arxiv, "_MAX_EXPANDED_SOURCE_BYTES", 2 * MIB, raising=False)
    bomb = _gzip_of_repeated(b"A", 64 * MIB)
    assert len(bomb) < 200_000

    tracemalloc.start()
    try:
        with pytest.raises(ValueError, match="decompressed"):
            arxiv._source_texts_from_eprint(bomb)
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    # The 64 MiB expansion never existed; only limit + 1 bytes were produced.
    assert peak < 16 * MIB, f"peak traced allocation {peak} bytes"


def test_tar_bomb_inside_gzip_is_refused(monkeypatch):
    monkeypatch.setattr(arxiv, "_MAX_EXPANDED_SOURCE_BYTES", 2 * MIB, raising=False)
    bomb = _tar_gz({"paper.tex": LATEX_TABLE.encode()}, padding_member_size=16 * MIB)
    assert len(bomb) < 200_000

    with pytest.raises(ValueError, match="decompressed"):
        arxiv._source_texts_from_eprint(bomb)


def test_default_expansion_ceiling_is_finite_and_above_the_download_cap():
    assert arxiv._MAX_SOURCE_BYTES < arxiv._MAX_EXPANDED_SOURCE_BYTES <= 128 * MIB


def test_oversized_compressed_source_is_refused_not_truncated(monkeypatch):
    monkeypatch.setattr(arxiv, "_MAX_SOURCE_BYTES", 1000)

    with pytest.raises(ValueError, match="compressed"):
        arxiv._source_texts_from_eprint(b"\\documentclass{article}" + b" " * 1000)


def test_ordinary_eprint_shapes_are_still_read():
    tex = LATEX_TABLE.encode()

    from_tar_gz = arxiv._source_texts_from_eprint(
        _tar_gz({"main.tex": tex, "notes.txt": b"plain notes", "fig1.png": b"\x89PNG"})
    )
    assert from_tar_gz == [LATEX_TABLE, "plain notes"]

    plain_tar = io.BytesIO()
    with tarfile.open(fileobj=plain_tar, mode="w") as archive:
        info = tarfile.TarInfo("main.tex")
        info.size = len(tex)
        archive.addfile(info, io.BytesIO(tex))
    assert arxiv._source_texts_from_eprint(plain_tar.getvalue()) == [LATEX_TABLE]

    assert arxiv._source_texts_from_eprint(gzip.compress(tex)) == [LATEX_TABLE]
    assert arxiv._source_texts_from_eprint(tex) == [LATEX_TABLE]
    assert len(arxiv._parse_latex_tables(from_tar_gz[0])) == 1


def test_corrupt_gzip_falls_back_to_raw_text_without_raising():
    truncated = gzip.compress(LATEX_TABLE.encode() * 50)[:-20]

    texts = arxiv._source_texts_from_eprint(truncated)

    assert isinstance(texts, list) and len(texts) == 1


# ---------------------------------------------------------------- X7: downloads


class _Upstream:
    """Mock arXiv hosts; counts how many body bytes each response gave up."""

    def __init__(self, routes: dict[str, object]) -> None:
        self.routes = routes
        self.pulled: dict[str, int] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        route = self.routes.get(host)
        if route is None:
            return httpx.Response(404)
        if isinstance(route, bytes):
            return httpx.Response(200, content=route)
        total_chunks, chunk = route

        async def body():
            for _ in range(total_chunks):
                self.pulled[host] = self.pulled.get(host, 0) + len(chunk)
                yield chunk

        return httpx.Response(200, content=body())

    def install(self, monkeypatch) -> None:
        real_client = httpx.AsyncClient
        transport = httpx.MockTransport(self.handler)

        def client_factory(*args, **kwargs):
            kwargs["transport"] = transport
            return real_client(*args, **kwargs)

        monkeypatch.setattr(arxiv.httpx, "AsyncClient", client_factory)


def test_bounded_get_abandons_an_oversized_stream():
    upstream = _Upstream({"arxiv.org": (40, b"x" * MIB)})

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(upstream.handler)
        ) as client:
            return await arxiv._get_bounded(
                client, "https://arxiv.org/e-print/2301.00001", 3 * MIB
            )

    with pytest.raises(arxiv._ResponseTooLarge, match="arxiv.org"):
        asyncio.run(run())

    assert upstream.pulled["arxiv.org"] <= 4 * MIB


def test_bounded_get_returns_small_bodies_and_non_200_status():
    upstream = _Upstream({"arxiv.org": b"caf\xc3\xa9"})

    async def run(url):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(upstream.handler)
        ) as client:
            return await arxiv._get_bounded(client, url, MIB)

    status, body, encoding = asyncio.run(run("https://arxiv.org/abs/2301.00001"))
    assert (status, arxiv._decode_body(body, encoding)) == (200, "café")
    assert asyncio.run(run("https://ar5iv.labs.arxiv.org/html/2301.00001"))[0] == 404
    assert arxiv._decode_body(b"ok", "no-such-codec") == "ok"


def test_table_extraction_stops_reading_an_oversized_eprint(monkeypatch):
    # 40 MiB on offer from every host; each download cap must cut in.
    monkeypatch.setattr(arxiv, "_MAX_HTML_BYTES", 2 * MIB, raising=False)
    upstream = _Upstream(
        {
            "arxiv.org": (40, b"x" * MIB),
            "ar5iv.labs.arxiv.org": (40, b"<p>" + b"y" * (MIB - 3)),
            "export.arxiv.org": (40, b"z" * MIB),
        }
    )
    upstream.install(monkeypatch)

    payload = asyncio.run(arxiv.extract_arxiv_tables_payload("2301.00001"))

    assert payload["tables"] == []
    assert payload["supports_measurement_claims"] is False
    assert arxiv._MAX_SOURCE_BYTES == 8_000_000
    assert upstream.pulled["arxiv.org"] <= 9 * MIB
    assert upstream.pulled["ar5iv.labs.arxiv.org"] <= 3 * MIB
    assert upstream.pulled["export.arxiv.org"] <= 3 * MIB


def test_table_extraction_still_reads_a_normal_eprint(monkeypatch):
    upstream = _Upstream({"arxiv.org": _tar_gz({"main.tex": LATEX_TABLE.encode()})})
    upstream.install(monkeypatch)

    payload = asyncio.run(arxiv.extract_arxiv_tables_payload("2301.00001"))

    assert payload["raw_table_count"] == 1
    table = payload["tables"][0]
    assert table["columns"] == ["Source", "Redshift", "Flux"]
    assert table["rows"][0][:3] == ["A1", "2.10", "3.4"]
    assert payload["bibcode"] == "arXiv:2301.00001"


# ---------------------------------------------------------------- X8


def _kimi_harness(monkeypatch):
    captured: dict = {}

    class FakeProc:
        returncode = 0

        async def communicate(self, input=None):
            captured["stdin_payload"] = input
            return (b'{"role":"assistant","content":"{\\"content\\":\\"done\\"}"}\n', b"")

    async def fake_create_subprocess_exec(*cmd, **kwargs):
        captured["cmd"] = list(cmd)
        captured["kwargs"] = kwargs
        return FakeProc()

    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setenv("KIMI_CLI_ENABLED", "1")
    monkeypatch.setenv("KIMI_CLI_COMMAND", "kimi")
    monkeypatch.setattr(
        "app.ai.inference_router.shutil.which", lambda name: "/usr/bin/kimi"
    )
    monkeypatch.setattr(
        "app.ai.inference_router.asyncio.create_subprocess_exec",
        fake_create_subprocess_exec,
    )
    return captured


async def _kimi_complete(text: str) -> dict:
    from app.ai.inference_router import LocalBackend
    from app.ai.model_profiles import resolve_model_profile

    return await LocalBackend().complete(
        [{"role": "user", "content": text}],
        system="You are local.",
        model_profile=resolve_model_profile("local", "local:kimi-cli"),
    )


@pytest.mark.asyncio
async def test_kimi_bridge_can_keep_the_prompt_out_of_argv(monkeypatch):
    captured = _kimi_harness(monkeypatch)
    monkeypatch.setenv("KIMI_CLI_PROMPT_VIA_STDIN", "1")
    private_text = "unpublished-target-list-for-proposal-7731"

    result = await _kimi_complete(private_text)

    assert result["content"] == "done"
    cmd = captured["cmd"]
    assert "--prompt" not in cmd
    assert not any(private_text in str(part) for part in cmd)
    assert not any("JSON bridge" in str(part) for part in cmd)
    assert captured["kwargs"]["stdin"] == asyncio.subprocess.PIPE
    delivered = captured["stdin_payload"].decode("utf-8")
    assert private_text in delivered
    assert "Do not invoke Kimi Code built-in tools" in delivered
    assert cmd[cmd.index("--output-format") + 1] == "stream-json"
    assert "--auto" not in cmd and "--yolo" not in cmd


@pytest.mark.asyncio
async def test_kimi_stdin_transport_is_not_bound_by_the_argv_size_cap(monkeypatch):
    captured = _kimi_harness(monkeypatch)
    monkeypatch.setenv("KIMI_CLI_PROMPT_VIA_STDIN", "1")

    await _kimi_complete("x" * 130_000)

    assert len(captured["stdin_payload"]) > 130_000


@pytest.mark.asyncio
async def test_kimi_bridge_default_transport_is_unchanged(monkeypatch):
    from app.ai.inference_router import InferenceError

    captured = _kimi_harness(monkeypatch)
    monkeypatch.delenv("KIMI_CLI_PROMPT_VIA_STDIN", raising=False)

    await _kimi_complete("hello")

    cmd = captured["cmd"]
    assert "hello" in cmd[cmd.index("--prompt") + 1]
    assert captured["kwargs"]["stdin"] == asyncio.subprocess.DEVNULL
    assert captured["stdin_payload"] is None
    with pytest.raises(InferenceError, match="argv safety limit"):
        await _kimi_complete("x" * 130_000)
