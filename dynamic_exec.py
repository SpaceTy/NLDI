import asyncio
import builtins
import types
from typing import Any, Dict, Optional
import logging

import discord
import re
import datetime
import math
import itertools
import collections
import time
import os
from pathlib import Path
import json


# Allow-list of safe stdlib modules that generated code may import
_ALLOWED_IMPORTS: Dict[str, Any] = {
    "re": re,
    "asyncio": asyncio,
    "datetime": datetime,
    "math": math,
    "itertools": itertools,
    "collections": collections,
    "time": time,
    "json": json,
    # Provide a very restricted 'os' stub to tolerate harmless imports without exposing system calls
    "os": types.SimpleNamespace(
        sep=os.sep,
        path=types.SimpleNamespace(
            sep=os.sep,
            join=os.path.join,
            basename=os.path.basename,
            dirname=os.path.dirname,
            splitext=os.path.splitext,
        ),
    ),
}


def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):  # noqa: ANN001, D401
    # Disallow relative imports and anything outside the allowlist
    if level != 0:
        raise ImportError("Relative imports are not allowed")
    root = name.split(".")[0]
    if root in _ALLOWED_IMPORTS:
        return _ALLOWED_IMPORTS[root]
    raise ImportError(f"Import of '{name}' is not allowed")


_OUTPUT_DIR = (Path(os.getcwd()) / "output").resolve()
try:
    _OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
except Exception:
    pass

# Setup error logging for dynamic execution
_ERROR_LOG_DIR = (Path(os.getcwd()) / "logs").resolve()
try:
    _ERROR_LOG_DIR.mkdir(parents=True, exist_ok=True)
except Exception:
    pass

def _setup_error_logger(log_id: str) -> logging.Logger:
    """Setup a logger for a specific dynamic execution session."""
    logger = logging.getLogger(f"dynamic_exec_{log_id}")
    logger.setLevel(logging.ERROR)
    
    # Remove existing handlers to avoid duplicates
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
    
    # Create file handler
    log_file = _ERROR_LOG_DIR / f"{log_id}_errors.log"
    handler = logging.FileHandler(log_file, mode='w', encoding='utf-8')
    handler.setLevel(logging.ERROR)
    
    # Create formatter
    formatter = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    handler.setFormatter(formatter)
    
    logger.addHandler(handler)
    return logger


def _safe_open(path: str | os.PathLike[str], mode: str = "r", buffering: int = -1, encoding: str | None = None, errors: str | None = None, newline: str | None = None, closefd: bool = True, opener=None):  # noqa: ANN001, D401, PLR0913
    # Restrict to OUTPUT_DIR and disallow read/write outside; block update modes with '+' to keep things simple
    if "+" in mode:
        raise PermissionError("Read/write update modes are not allowed")
    target_path = Path(path)
    if not target_path.is_absolute():
        target_path = _OUTPUT_DIR / target_path
    target_path = target_path.resolve()
    try:
        # Python 3.11+: ensure target is within OUTPUT_DIR
        if not target_path.is_relative_to(_OUTPUT_DIR):  # type: ignore[attr-defined]
            raise PermissionError("Access outside OUTPUT_DIR is not allowed")
    except AttributeError:
        # Fallback for older versions (not expected here)
        if str(target_path).startswith(str(_OUTPUT_DIR)) is False:
            raise PermissionError("Access outside OUTPUT_DIR is not allowed")

    # Ensure parent exists for write/append/exclusive
    if any(flag in mode for flag in ("w", "a", "x")):
        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass

    # Default to utf-8 for text modes
    if "b" not in mode and encoding is None:
        encoding = "utf-8"
    return builtins.open(target_path, mode, buffering=buffering, encoding=encoding, errors=errors, newline=newline, closefd=closefd, opener=opener)


class _WriteJsonResult:
    def __init__(self, path: Path):
        self._path = str(path)

    def __str__(self) -> str:
        return self._path

    def __repr__(self) -> str:  # noqa: D401
        return f"_WriteJsonResult(path={self._path!r})"

    def __await__(self):  # noqa: D401
        async def _return():
            return self._path

        return _return().__await__()


def write_json(filename: str, data: Any, *, indent: int = 2, ensure_ascii: bool = False) -> _WriteJsonResult:  # noqa: D401
    """Write JSON file under OUTPUT_DIR and return an awaitable result with the path.

    Can be used either synchronously: path = str(write_json(...))
    or with await: path = await write_json(...)
    """
    resolved = (Path(filename) if Path(filename).is_absolute() else (_OUTPUT_DIR / filename)).resolve()
    with _safe_open(resolved, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=indent, ensure_ascii=ensure_ascii)
        fh.flush()
    return _WriteJsonResult(resolved)


def _allowed_builtins() -> Dict[str, Any]:
    safe_names = {
        "abs": builtins.abs,
        "min": builtins.min,
        "max": builtins.max,
        "sum": builtins.sum,
        "len": builtins.len,
        "range": builtins.range,
        "enumerate": builtins.enumerate,
        "any": builtins.any,
        "all": builtins.all,
        "isinstance": builtins.isinstance,
        "hasattr": builtins.hasattr,
        "getattr": builtins.getattr,
        "setattr": builtins.setattr,
        "list": builtins.list,
        "dict": builtins.dict,
        "set": builtins.set,
        "tuple": builtins.tuple,
        "str": builtins.str,
        "int": builtins.int,
        "float": builtins.float,
        "bool": builtins.bool,
        "print": builtins.print,
        "open": _safe_open,
        "__import__": _safe_import,
        # Exception classes for error handling
        "Exception": builtins.Exception,
        "ValueError": builtins.ValueError,
        "TypeError": builtins.TypeError,
        "RuntimeError": builtins.RuntimeError,
        "AssertionError": builtins.AssertionError,
    }
    return safe_names


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc)


def to_utc_aware(value):
    if value is None:
        return None
    tz = getattr(value, "tzinfo", None)
    if tz is None:
        return value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc)


def _sandbox_globals() -> Dict[str, Any]:
    g: Dict[str, Any] = {
        "__builtins__": _allowed_builtins(),
        "discord": discord,
        "asyncio": asyncio,
        "re": re,
        "datetime": datetime,
        "math": math,
        "itertools": itertools,
        "collections": collections,
        "time": time,
        "OUTPUT_DIR": str(_OUTPUT_DIR),
        # helpers
        "utc_now": utc_now,
        "to_utc_aware": to_utc_aware,
        "write_json": write_json,
        "MAX_MESSAGE_CHARS": 1900,
        # Error logging helper for generated code
        "log_error": lambda msg: None,  # Will be replaced with actual logger in run_snippet
    }
    return g


def _extract_run_callable(namespace: Dict[str, Any]):
    func = namespace.get("run")
    if func is None or not isinstance(func, types.FunctionType):
        raise ValueError("Generated code must define function 'run(interaction, bot)'")
    if not asyncio.iscoroutinefunction(func):
        raise ValueError("'run' must be declared with 'async def run(interaction, bot):'")
    return func


async def run_snippet(code: str, interaction: discord.Interaction, bot: discord.Client | discord.AutoShardedClient, timeout: int = 25, log_id: Optional[str] = None) -> str:
    # Generate log ID if not provided
    if log_id is None:
        log_id = f"{int(datetime.datetime.now().timestamp() * 1000)}"
    
    # Setup error logger for this execution
    error_logger = _setup_error_logger(log_id)
    
    g = _sandbox_globals()
    l: Dict[str, Any] = {}
    
    # Add logger to the sandbox globals so generated code can use it
    g["_error_logger"] = error_logger
    g["log_error"] = error_logger.error
    
    try:
        compiled = compile(code, filename="<generated>", mode="exec")
    except SyntaxError as exc:
        error_msg = f"❌ Syntax error in generated code: {exc}"
        error_logger.error(f"Syntax error: {exc}")
        return error_msg
    except Exception as exc:
        error_msg = f"❌ Code compilation error: {exc}"
        error_logger.error(f"Compilation error: {exc}")
        return error_msg
    
    try:
        exec(compiled, g, l)
    except ImportError as exc:
        allowed = ", ".join(sorted(_ALLOWED_IMPORTS.keys()))
        error_msg = (
            f"❌ Import error: {exc}. Allowed imports: {allowed}. "
            "Avoid imports unless necessary."
        )
        error_logger.error(f"Import error: {exc}")
        return error_msg
    except Exception as exc:
        error_msg = f"❌ Code execution error during setup: {exc}"
        error_logger.error(f"Setup execution error: {exc}")
        return error_msg
        
    run = _extract_run_callable(l)

    async def _runner():
        return await run(interaction, bot)

    try:
        result = await asyncio.wait_for(_runner(), timeout=timeout)
        if result is None:
            return "Done."
        return str(result)
    except asyncio.TimeoutError:
        error_msg = "❌ Execution timed out."
        error_logger.error("Execution timed out")
        return error_msg
    except TypeError as exc:
        msg = str(exc)
        if "offset-naive" in msg and "offset-aware" in msg:
            error_msg = (
                "❌ Datetime timezone mismatch: compare UTC-aware datetimes. "
                "Use utc_now() and to_utc_aware(dt) to normalize before comparing."
            )
            error_logger.error(f"Timezone error: {exc}")
            return error_msg
        error_msg = f"❌ Execution error: {exc}"
        error_logger.error(f"Type error: {exc}")
        return error_msg
    except discord.Forbidden as exc:
        # Missing Access / insufficient permissions
        error_msg = (
            "❌ Missing Access: The bot lacks permission to perform this action in this channel/guild. "
            f"Details: {exc.status} {exc.text if hasattr(exc, 'text') else exc}. "
            "Check role hierarchy and permissions such as View Channel, Read Message History, Manage Messages, Add Reactions, Manage Roles, Kick Members, Ban Members as applicable."
        )
        error_logger.error(f"Discord permission error: {exc.status} {exc.text if hasattr(exc, 'text') else exc}")
        return error_msg
    except discord.HTTPException as exc:  # other HTTP errors
        error_msg = f"❌ Discord API error: {exc.status} {exc.text if hasattr(exc, 'text') else exc}"
        error_logger.error(f"Discord HTTP error: {exc.status} {exc.text if hasattr(exc, 'text') else exc}")
        return error_msg
    except Exception as exc:  # noqa: BLE001
        error_msg = f"❌ Execution error: {exc}"
        error_logger.error(f"Unexpected execution error: {exc}", exc_info=True)
        return error_msg
