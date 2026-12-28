#!/usr/bin/env python3
"""
Human-1 (JoshTalksAI/Human-1, Moshi 7B Hindi) q8 streaming loader + audio server.

Recreated 2026-12-28 for Colab T4 (15GB). The fp32 checkpoint is 30.8GB and
bf16 would be ~15.4GB, so every nn.Linear (337 of them: main transformer,
depformer weights-per-step linears, depformer_in, audio heads, text_linear)
is streamed one-by-one from the safetensors file and quantized to
bitsandbytes LLM.int8() (Linear8bitLt, threshold=6.0); embeddings / norms
stay bf16. Nothing is ever materialised whole on CPU or GPU.

Checkpoint key mapping handled here:
  - transformer.layers.i.self_attn.in_proj_weight  -> in_projs.0
  - transformer.layers.i.self_attn.out_proj.weight -> out_projs.0
  - depformer.layers.i.self_attn.in_proj_weight   stacked [8, 3072, 1024]
        -> in_projs.{0..7}   (same for out_proj.weight [8, 1024, 1024])
  - depformer gating / everything else: exact key, with a stacked-key
    fallback (drop the numeric step index, slice it).

Q8Linear is deliberately NOT an nn.Linear subclass: moshi's
ActivationGating.forward() checks isinstance(linear_in, nn.Linear) and then
calls F.linear on the raw (int8) weight, which would be wrong. As a plain
nn.Module wrapper it takes the generic gating path. The one place that
needs patching is StreamingMultiheadAttention._init_streaming_state, which
would otherwise size the KV cache with dtype=int8.

Usage (on the Colab VM):
  pip install moshi bitsandbytes websockets
  # weights in /content/weights: model.safetensors,
  #   tokenizer-e351c8d8-checkpoint125.safetensors, tokenizer_hindi.model
  NO_TORCH_COMPILE=1 NO_CUDA_GRAPH=1 python3 human1_loader.py \
      --weights /content/weights --mode both --seconds 16 \
      --out /content/human1_silence.wav --port 8765

WebSocket protocol (ws://host:8765/):
  client -> server : binary messages, PCM16 mono 24kHz (any chunk size;
                     buffered internally to 1920-sample / 80ms frames)
                     text "reset" resets the conversation state
  server -> client : text JSON {"type":"ready",...} on connect
                     binary messages, PCM16 mono 24kHz, 1920 samples each
                       (model speech frame, one per input frame after the
                        ~2-frame delay)
                     text JSON {"type":"text","piece":"..."} for Hindi
                       text-stream tokens as they are generated
  One conversation at a time (single GPU session); extra clients wait.
"""
import os

os.environ.setdefault("NO_TORCH_COMPILE", "1")
os.environ.setdefault("NO_CUDA_GRAPH", "1")

import argparse
import asyncio
import json
import re
import statistics
import time
import wave

import torch
from torch import nn

FRAME = 1920  # 24kHz / 12.5Hz
SR = 24000


# --------------------------------------------------------------------------
# q8 linear wrapper
# --------------------------------------------------------------------------
class Q8Linear(nn.Module):
    """bitsandbytes LLM.int8() linear, wrapped so isinstance(., nn.Linear)
    is False (see module docstring)."""

    def __init__(self, weight: torch.Tensor, bias: torch.Tensor | None = None):
        super().__init__()
        import bitsandbytes as bnb

        out_f, in_f = weight.shape
        self.in_features = in_f
        self.out_features = out_f
        q = bnb.nn.Linear8bitLt(
            in_f, out_f, bias=bias is not None,
            has_fp16_weights=False, threshold=6.0,
        )
        # .to('cuda') on Int8Params performs the int8 quantization.
        q.weight = bnb.nn.Int8Params(
            weight.to(torch.bfloat16), requires_grad=False
        ).to("cuda")
        if bias is not None:
            q.bias = nn.Parameter(
                bias.to("cuda", torch.bfloat16), requires_grad=False
            )
        self.q = q

    @property
    def weight(self):  # moshi code peeks at .weight.shape/.device
        return self.q.weight

    @property
    def bias(self):
        return self.q.bias

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.q(x.to(torch.bfloat16))


def _patch_moshi_for_q8():
    """KV-cache dtype must be bf16, not the int8 weight dtype."""
    from moshi.modules.transformer import (
        RingKVCache, StreamingMultiheadAttention, _MHAState,
    )

    if getattr(StreamingMultiheadAttention, "_q8_patched", False):
        return

    def _init_streaming_state(self, batch_size: int):
        in_proj = self.in_projs[0]
        device = torch.device("cuda")
        dtype = torch.bfloat16
        dim_per_head = self.embed_dim // self.num_heads
        if self.cross_attention:
            kv_cache = None
        else:
            if self.context is None:
                if self.weights_per_step:
                    capacity = self.weights_per_step
                else:
                    raise RuntimeError("no context for KV cache capacity")
            else:
                capacity = self.context
            kv_cache = RingKVCache(
                batch_size, self.num_heads // self.kv_repeat, dim_per_head,
                capacity, respect_exec_mask=not self.weights_per_step,
                device=device, dtype=dtype,
            )
        return _MHAState(
            batch_size, device, kv_cache,
            offset=torch.zeros(batch_size, device=device, dtype=torch.long),
            offset_cpu=0,
        )

    StreamingMultiheadAttention._init_streaming_state = _init_streaming_state
    StreamingMultiheadAttention._q8_patched = True


# --------------------------------------------------------------------------
# checkpoint key resolution
# --------------------------------------------------------------------------
def _candidates(name: str):
    """Yield (checkpoint_key, slice_index_or_None) candidates for a Linear."""
    yield f"{name}.weight", None
    m = re.match(r"^(.*\.self_attn)\.in_projs\.(\d+)$", name)
    if m:
        yield f"{m.group(1)}.in_proj_weight", int(m.group(2))
        yield f"{m.group(1)}.in_proj.weight", int(m.group(2))
    m = re.match(r"^(.*\.self_attn)\.out_projs\.(\d+)$", name)
    if m:
        yield f"{m.group(1)}.out_proj.weight", int(m.group(2))
    # stacked fallback: depformer...gating.3.linear_in -> gating.linear_in [3]
    m = re.match(r"^(.*)\.(\d+)\.(linear_in|linear_out)$", name)
    if m:
        yield f"{m.group(1)}.{m.group(3)}.weight", int(m.group(2))


def _resolve(name, mod, shapes):
    for key, idx in _candidates(name):
        if key not in shapes:
            continue
        shape = shapes[key]
        want = (mod.out_features, mod.in_features)
        if tuple(shape) == want:
            return key, None
        if len(shape) == 3 and tuple(shape[1:]) == want and idx is not None:
            assert idx < shape[0], (name, key, shape)
            return key, idx
    raise KeyError(f"no checkpoint tensor for linear {name} "
                   f"({mod.out_features}x{mod.in_features})")


def _set_module(model, name, new_mod):
    parent_name, _, attr = name.rpartition(".")
    parent = model.get_submodule(parent_name) if parent_name else model
    if attr.isdigit():  # nn.ModuleList entry
        parent[int(attr)] = new_mod
    else:
        setattr(parent, attr, new_mod)


# --------------------------------------------------------------------------
# loader
# --------------------------------------------------------------------------
def load_human1_q8(weights_dir: str, log=print):
    """Returns (lm_model, mimi, text_tokenizer). Model+Mimi on CUDA."""
    from safetensors import safe_open
    from moshi.models import loaders
    from moshi.models.lm import LMModel
    import sentencepiece

    _patch_moshi_for_q8()
    t0 = time.time()
    ckpt = os.path.join(weights_dir, "model.safetensors")
    mimi_path = os.path.join(
        weights_dir, "tokenizer-e351c8d8-checkpoint125.safetensors")
    tok_path = os.path.join(weights_dir, "tokenizer_hindi.model")

    # Meta model: no memory, just structure.
    model = LMModel(device="meta", dtype=torch.bfloat16, **loaders._lm_kwargs)
    linears = [(n, m) for n, m in model.named_modules()
               if isinstance(m, nn.Linear)]
    linear_names = {n for n, _ in linears}
    log(f"[load] {len(linears)} Linear layers to quantize to int8", flush=True)

    with safe_open(ckpt, framework="pt", device="cpu") as f:
        keys = list(f.keys())
        shapes = {k: tuple(f.get_slice(k).get_shape()) for k in keys}
        used = set()

        # 1) Linears, one by one: fp32 CPU tensor -> bf16 -> int8 on GPU.
        for i, (name, mod) in enumerate(linears):
            key, idx = _resolve(name, mod, shapes)
            used.add(key)
            w = f.get_tensor(key)
            if idx is not None:
                w = w[idx]
            bias = None
            bkey = f"{name}.bias"
            if mod.bias is not None and bkey in shapes:
                bias = f.get_tensor(bkey)
                used.add(bkey)
            _set_module(model, name, Q8Linear(w.contiguous(), bias))
            del w
            if (i + 1) % 50 == 0 or i == 0:
                log(f"[load] linear {i + 1}/{len(linears)} "
                    f"vram={torch.cuda.memory_allocated() / 1e9:.2f}GB "
                    f"t={time.time() - t0:.0f}s", flush=True)

        # 2) Everything else (embeddings, norm alphas): bf16 on GPU.
        n_rest = 0
        for pname, param in list(model.named_parameters()):
            if any(pname.startswith(n + ".") for n in linear_names):
                continue  # already replaced (Q8 params show under .q.)
            if ".q." in pname:
                continue
            if pname not in shapes:
                raise KeyError(f"missing non-linear param {pname}")
            used.add(pname)
            t = f.get_tensor(pname).to("cuda", torch.bfloat16)
            assert tuple(t.shape) == tuple(param.shape), (pname, t.shape)
            parent_name, _, attr = pname.rpartition(".")
            parent = model.get_submodule(parent_name)
            parent._parameters[attr] = nn.Parameter(t, requires_grad=False)
            n_rest += 1
        log(f"[load] {n_rest} non-linear params in bf16", flush=True)

        unused = [k for k in keys if k not in used]
        if unused:
            log(f"[load] WARNING unused checkpoint keys: {unused[:20]}",
                flush=True)

    # No meta tensors may remain.
    meta_left = [n for n, p in model.named_parameters()
                 if p.device.type == "meta"]
    assert not meta_left, f"meta params left: {meta_left[:10]}"
    model.eval()
    torch.cuda.synchronize()
    log(f"[load] LM done in {time.time() - t0:.0f}s "
        f"vram={torch.cuda.memory_allocated() / 1e9:.2f}GB "
        f"peak={torch.cuda.max_memory_allocated() / 1e9:.2f}GB", flush=True)

    mimi = loaders.get_mimi(mimi_path, device="cuda")
    mimi.set_num_codebooks(8)
    mimi.eval()
    tokenizer = sentencepiece.SentencePieceProcessor(tok_path)
    torch.cuda.synchronize()
    log(f"[load] +Mimi vram={torch.cuda.memory_allocated() / 1e9:.2f}GB "
        f"peak={torch.cuda.max_memory_allocated() / 1e9:.2f}GB", flush=True)
    return model, mimi, tokenizer


# --------------------------------------------------------------------------
# streaming session
# --------------------------------------------------------------------------
class Human1Session:
    """One full-duplex conversation. Feed 1920-sample 24kHz frames,
    get model speech frames back. Not thread-safe; one at a time."""

    def __init__(self, model, mimi, tokenizer, temp=0.8, temp_text=0.7):
        from moshi.models import LMGen

        self.mimi = mimi
        self.tokenizer = tokenizer
        self.lm_gen = LMGen(model, temp=temp, temp_text=temp_text)
        self.mimi.streaming_forever(1)
        self.lm_gen.streaming_forever(1)
        self.latencies_ms = []
        self.warmup()
        self.reset()

    @torch.no_grad()
    def _step_codes(self, codes):
        tokens = self.lm_gen.step(codes)
        if tokens is None:
            return None, None
        text_token = REDACTED 0, 0])
        piece = None
        if text_token not in (0, 3):  # PAD / existing padding id
            piece = self.tokenizer.id_to_piece(text_token).replace("▁", " ")
        pcm = self.mimi.decode(tokens[:, 1:])  # [1,1,1920] float
        return pcm[0, 0].float().cpu(), piece

    @torch.no_grad()
    def warmup(self, frames=4):
        chunk = torch.zeros(1, 1, FRAME, dtype=torch.float32, device="cuda")
        for _ in range(frames):
            codes = self.mimi.encode(chunk)
            for c in range(codes.shape[-1]):
                self._step_codes(codes[:, :, c:c + 1])
        torch.cuda.synchronize()

    def reset(self):
        self.mimi.reset_streaming()
        self.lm_gen.reset_streaming()
        self.latencies_ms = []

    @torch.no_grad()
    def step_pcm(self, frame_f32):
        """frame_f32: 1-D float tensor/array of 1920 samples in [-1,1].
        Returns (pcm_out_f32_cpu_or_None, text_piece_or_None)."""
        t0 = time.time()
        chunk = torch.as_tensor(frame_f32, dtype=torch.float32)
        chunk = chunk.view(1, 1, FRAME).to("cuda")
        codes = self.mimi.encode(chunk)
        out, piece = None, None
        for c in range(codes.shape[-1]):
            out, piece = self._step_codes(codes[:, :, c:c + 1])
        torch.cuda.synchronize()
        self.latencies_ms.append((time.time() - t0) * 1000)
        return out, piece


def save_wav(path, pcm_f32_list):
    import numpy as np

    audio = np.concatenate(pcm_f32_list) if pcm_f32_list else np.zeros(0)
    pcm16 = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm16.tobytes())
    return audio


def verify(session: Human1Session, seconds=16, out="/content/human1_silence.wav",
           log=print):
    """Feed silence; a healthy Human-1 starts speaking Hindi on its own."""
    import numpy as np

    session.reset()
    n_frames = int(seconds * SR / FRAME)
    silence = np.zeros(FRAME, dtype=np.float32)
    outs, pieces = [], []
    t0 = time.time()
    for i in range(n_frames):
        pcm, piece = session.step_pcm(silence)
        if pcm is not None:
            outs.append(pcm.numpy())
        if piece:
            pieces.append(piece)
    wall = time.time() - t0
    audio = save_wav(out, outs)
    lat = session.latencies_ms[5:] or session.latencies_ms
    stats = {
        "input": f"{seconds}s silence",
        "frames": n_frames,
        "out_seconds": round(len(audio) / SR, 2),
        "rms": round(float(np.sqrt((audio ** 2).mean())) if len(audio) else 0, 4),
        "peak": round(float(np.abs(audio).max()) if len(audio) else 0, 4),
        "text": "".join(pieces).strip(),
        "latency_ms_median": round(statistics.median(lat), 1),
        "latency_ms_mean": round(statistics.mean(lat), 1),
        "wall_s": round(wall, 1),
        "vram_gb": round(torch.cuda.memory_allocated() / 1e9, 2),
        "vram_peak_gb": round(torch.cuda.max_memory_allocated() / 1e9, 2),
        "wav": out,
    }
    log("[verify] " + json.dumps(stats, ensure_ascii=False), flush=True)
    return stats


# --------------------------------------------------------------------------
# websocket audio server
# --------------------------------------------------------------------------
async def serve(session: Human1Session, port=8765, log=print):
    import numpy as np
    import websockets

    lock = asyncio.Lock()

    async def handler(ws):
        async with lock:  # one conversation at a time
            session.reset()
            await ws.send(json.dumps({
                "type": "ready", "sample_rate": SR, "frame_samples": FRAME,
                "format": "pcm16le mono, binary in/out; JSON text out",
            }))
            log(f"[ws] client connected {ws.remote_address}", flush=True)
            buf = np.zeros(0, dtype=np.float32)
            try:
                async for msg in ws:
                    if isinstance(msg, str):
                        if msg.strip() == "reset":
                            session.reset()
                            buf = np.zeros(0, dtype=np.float32)
                            await ws.send(json.dumps({"type": "reset_ok"}))
                        continue
                    pcm16 = np.frombuffer(msg, dtype="<i2").astype(np.float32)
                    buf = np.concatenate([buf, pcm16 / 32768.0])
                    while len(buf) >= FRAME:
                        frame, buf = buf[:FRAME], buf[FRAME:]
                        out, piece = session.step_pcm(frame)
                        if piece:
                            await ws.send(json.dumps(
                                {"type": "text", "piece": piece},
                                ensure_ascii=False))
                        if out is not None:
                            pcm_out = (np.clip(out.numpy(), -1, 1)
                                       * 32767).astype("<i2")
                            await ws.send(pcm_out.tobytes())
            except Exception as e:  # client went away etc.
                log(f"[ws] connection ended: {e!r}", flush=True)
            log("[ws] client disconnected", flush=True)

    async with websockets.serve(handler, "SERVER_IP", port,
                                ping_interval=None, max_size=2 ** 22):
        log(f"[ws] serving on ws://SERVER_IP:{port}/", flush=True)
        await asyncio.Future()  # run forever


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", default="/content/weights")
    ap.add_argument("--mode", choices=["verify", "serve", "both"],
                    default="both")
    ap.add_argument("--seconds", type=float, default=16)
    ap.add_argument("--out", default="/content/human1_silence.wav")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--temp", type=float, default=0.8)
    ap.add_argument("--temp-text", type=float, default=0.7)
    args = ap.parse_args()

    model, mimi, tokenizer = load_human1_q8(args.weights)
    session = Human1Session(model, mimi, tokenizer,
                            temp=args.temp, temp_text=args.temp_text)
    print(f"[ready] vram={torch.cuda.memory_allocated() / 1e9:.2f}GB "
          f"peak={torch.cuda.max_memory_allocated() / 1e9:.2f}GB", flush=True)
    if args.mode in ("verify", "both"):
        verify(session, seconds=args.seconds, out=args.out)
    if args.mode in ("serve", "both"):
        session.reset()
        asyncio.run(serve(session, port=args.port))


if __name__ == "__main__":
    main()
