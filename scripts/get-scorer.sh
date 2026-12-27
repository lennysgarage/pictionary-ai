#!/usr/bin/env bash
# Downloads the scoring model into a folder. model.onnx is the full one (90 MB), and
# model_qint8_arm64.onnx is a compressed one for the Raspberry Pi (23 MB).
#   ./scripts/get-scorer.sh models/scorer model.onnx
set -euo pipefail
folder="$1" model="$2"
from=https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41
get() { [ -f "$folder/$2" ] || { curl -fsSL --retry 3 -o "$folder/$2.part" "$from/$1" && mv "$folder/$2.part" "$folder/$2"; }; }
mkdir -p "$folder"
get "onnx/$model" model.onnx
get tokenizer.json tokenizer.json
