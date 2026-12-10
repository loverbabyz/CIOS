"""Serve the base's text-only local adapter inside a network-denied subprocess."""
import hashlib
import json
from pathlib import Path
import sys

resources, library = map(Path, sys.argv[1:3])
sys.path.insert(0, str(resources / "engine"))
from cios import offline_models as models

bundled = resources / "inference" / models.FILENAME
if len(sys.argv) == 3:
    catalog = [{"digest": models.DIGEST, "name": models.MODEL}] if bundled.is_file() else []
    print(json.dumps(catalog + models.catalog(library)))
else:
    digest = sys.argv[3]
    if digest == models.DIGEST:
        model = bundled
    elif models.entry(library, digest):
        model = library / digest / "model.gguf"
    else:
        sys.exit("所选模型已不可用")
    with model.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            sys.exit("模型文件摘要已变化")
    from llama_cpp import Llama
    llm = Llama(model_path=str(model), n_ctx=8192, n_gpu_layers=0, verbose=False)
    messages = json.load(sys.stdin)
    reply = llm.create_chat_completion(messages=messages, max_tokens=512, temperature=0.2)
    print(json.dumps(reply["choices"][0]["message"]["content"], ensure_ascii=False))
