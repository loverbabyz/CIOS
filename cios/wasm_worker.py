"""Trusted adapter, also launched as a standalone, isolated Python subprocess."""
import base64
import json
import sys

import wasmtime as wasm


MAX_MODULE = 65536
MEMORY_BYTES = 131072
FUEL = 500000
TIMEOUT = 5
PROFILE = {"network": "deny", "inheritSecrets": False, "fuel": FUEL,
           "memoryBytes": MEMORY_BYTES, "timeoutSeconds": TIMEOUT}


def compile_module(binary):
    if len(binary) > MAX_MODULE or not binary.startswith(b"\0asm"):
        raise ValueError("Invalid module")
    config = wasm.Config()
    config.consume_fuel = True
    config.wasm_threads = False
    config.wasm_memory64 = False
    config.wasm_multi_memory = False
    engine = wasm.Engine(config)
    module = wasm.Module(engine, binary)
    exports = {item.name: item.type for item in module.exports}
    if module.imports or set(exports) != {"memory", "run"}:
        raise ValueError("Module must be import-free and export only memory and run")
    memory, run = exports["memory"], exports["run"]
    if (not isinstance(memory, wasm.MemoryType) or memory.is_shared or memory.is_64
            or memory.limits.min != 1 or memory.limits.max not in (1, 2)):
        raise ValueError("Expected a bounded 32-bit linear memory")
    if (not isinstance(run, wasm.FuncType) or run.params != [wasm.ValType.i32()]
            or run.results != [wasm.ValType.i32()]):
        raise ValueError("Expected run(i32) -> i32")
    return engine, module


def evaluate(binary, text):
    engine, module = compile_module(binary)
    store = wasm.Store(engine)
    store.set_limits(memory_size=MEMORY_BYTES, table_elements=0, instances=1, tables=0, memories=1)
    store.set_fuel(FUEL)
    instance = wasm.Instance(store, module, [])
    exports = instance.exports(store)
    payload = text.encode("utf-8")
    if len(payload) > 8000:
        raise ValueError("Input too long")
    if payload:
        exports["memory"].write(store, payload, 0)
    return exports["run"](store, len(payload))


if __name__ == "__main__":
    try:
        job = json.load(sys.stdin)
        result = {"value": evaluate(base64.b64decode(job["wasm"], validate=True), job["text"])}
    except wasm.Trap as exc:
        result = {"error": "FUEL_EXHAUSTED" if exc.trap_code == wasm.TrapCode.OUT_OF_FUEL else "TRAP"}
    except (wasm.WasmtimeError, ValueError, TypeError, KeyError, IndexError):
        result = {"error": "INVALID_MODULE"}
    print(json.dumps(result))
