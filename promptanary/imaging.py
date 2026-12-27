"""The image service: FLUX.2 [klein] 4B behind one small endpoint.

It runs as its own process so that running out of GPU memory can't take the game down.
Run with: uvicorn promptanary.imaging:app --port 8011
"""
import asyncio
import base64
import contextlib
import io
import logging
import os
import threading

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, Field

log = logging.getLogger("promptanary.imaging")

MODEL = "black-forest-labs/FLUX.2-klein-4B"
DECODER = "black-forest-labs/FLUX.2-small-decoder"
SIZE = int(os.environ.get("PROMPTANARY_IMAGE_SIZE", 1024))
STEPS = 4
COMPRESS = os.environ.get("PROMPTANARY_COMPRESS", "4bit")  # leaves about 2 GB of a 12 GB card free


def load_pipeline():
    import torch
    from diffusers import AutoencoderKLFlux2, Flux2KleinPipeline, Flux2Transformer2DModel
    from diffusers import BitsAndBytesConfig as DiffusersQuant
    from transformers import BitsAndBytesConfig, Qwen3ForCausalLM

    dtype = torch.bfloat16
    compression = {
        "none": None,
        "8bit": DiffusersQuant(load_in_8bit=True),
        "4bit": DiffusersQuant(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=dtype),
    }[COMPRESS]
    text_encoder = Qwen3ForCausalLM.from_pretrained(
        MODEL, subfolder="text_encoder", dtype=dtype, device_map={"": 0},
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=dtype),
    )
    transformer = Flux2Transformer2DModel.from_pretrained(
        MODEL, subfolder="transformer", torch_dtype=dtype, device_map={"": 0},
        quantization_config=compression,
    )
    vae = AutoencoderKLFlux2.from_pretrained(DECODER, torch_dtype=dtype).to("cuda")
    pipe = Flux2KleinPipeline.from_pretrained(MODEL, text_encoder=text_encoder, transformer=transformer, vae=vae, torch_dtype=dtype)
    pipe.set_progress_bar_config(disable=True)
    return pipe


class Artist:
    def __init__(self) -> None:
        self.pipe = None
        self.lock = threading.Lock()

    def load(self) -> None:
        self.pipe = load_pipeline()
        self.paint("a paper boat on a pond", 1)  # the first picture is slow, so get it out of the way

    def paint(self, prompt: str, seed: int, photo: bytes = b"") -> bytes:
        import torch
        from PIL import Image

        source = Image.open(io.BytesIO(photo)).convert("RGB") if photo else None
        width, height = source.size if source else (SIZE, SIZE)

        with self.lock, torch.inference_mode():
            image = self.pipe(
                image=source, prompt=prompt, height=height, width=width, num_inference_steps=STEPS, guidance_scale=1.0,
                generator=torch.Generator("cuda").manual_seed(seed),
            ).images[0]
        out = io.BytesIO()
        image.save(out, "WEBP", quality=90)
        return out.getvalue()


artist = Artist()


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    task = asyncio.create_task(asyncio.to_thread(artist.load))
    task.add_done_callback(lambda t: t.exception() and log.error("The model didn't load", exc_info=t.exception()))
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


class Job(BaseModel):
    prompt: str = Field(min_length=1, max_length=400)
    seed: int = 0
    photo: str = ""  # base64, when there's a photo to edit


@app.get("/health")
async def health() -> dict:
    return {"ready": artist.pipe is not None}


@app.post("/generate")
async def generate(job: Job) -> Response:
    if artist.pipe is None:
        raise HTTPException(503, "The model is still loading.")
    return Response(await asyncio.to_thread(artist.paint, job.prompt, job.seed, base64.b64decode(job.photo)), media_type="image/webp")
