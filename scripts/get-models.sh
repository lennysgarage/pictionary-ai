#!/usr/bin/env bash
# Downloads the image and scoring models (about 16 GB) into the Hugging Face cache.
set -euo pipefail
hf() { uvx --from huggingface_hub hf download "$@" --quiet; }
klein=black-forest-labs/FLUX.2-klein-4B

hf "$klein" --include "transformer/*" & a=$!
hf "$klein" --include "text_encoder/*" & b=$!
hf "$klein" --include "vae/*" --include "tokenizer/*" --include "scheduler/*" --include "model_index.json" & c=$!
hf black-forest-labs/FLUX.2-small-decoder --include "*.json" --include "*.safetensors" & d=$!
hf sentence-transformers/all-MiniLM-L6-v2 --include "*.json" --include "*.txt" --include "model.safetensors" & e=$!
for job in $a $b $c $d $e; do wait "$job"; done
echo "All models are downloaded."
