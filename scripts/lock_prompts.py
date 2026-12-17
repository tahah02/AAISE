import argparse
import importlib
import os
import py_compile
import shutil
import sys
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent
VAULT_DIR = ROOT_DIR / "src" / "application" / "prompt_engine"
VAULT_PY = VAULT_DIR / "vault.py"
VAULT_BAK = VAULT_DIR / "vault.py.bak"


def compile_vault(remove_source: bool = False) -> Path:
    """
    Compiles vault.py into an optimized .pyc bytecode file.
    If remove_source is True, backs up vault.py and places vault.pyc directly in the directory.
    """
    if not VAULT_PY.exists():
        if VAULT_BAK.exists():
            print(f"[INFO] vault.py not found, but backup {VAULT_BAK} exists. Restoring first...")
            shutil.copyfile(VAULT_BAK, VAULT_PY)
        else:
            raise FileNotFoundError(f"Source file {VAULT_PY} does not exist.")

    # Compile with optimize=2 (strips docstrings and assert statements)
    pyc_target = VAULT_DIR / "vault.pyc"
    py_compile.compile(
        file=str(VAULT_PY),
        cfile=str(pyc_target),
        doraise=True,
        optimize=2,
    )
    print(f"[SUCCESS] Compiled vault.py -> {pyc_target} (Optimization level 2)")

    if remove_source:
        shutil.copyfile(VAULT_PY, VAULT_BAK)
        VAULT_PY.unlink()
        print(f"[LOCKED] Original vault.py removed from plaintext source. Backup saved to {VAULT_BAK}")

    return pyc_target


def restore_vault() -> None:
    """Restores vault.py from vault.py.bak if locked."""
    if VAULT_BAK.exists():
        shutil.copyfile(VAULT_BAK, VAULT_PY)
        print(f"[RESTORED] Restored {VAULT_PY} from {VAULT_BAK}")
    else:
        print("[INFO] No backup file found to restore.")


def verify_locked_engine() -> bool:
    """Verifies that PromptEngineWrapper successfully loads prompts from vault."""
    sys.path.insert(0, str(ROOT_DIR))
    try:
        from src.application.prompt_engine.wrapper import prompt_wrapper
        from src.domain.enums import AgentType

        prompt = prompt_wrapper.get_system_prompt(AgentType.MAIN_CODING)
        assert len(prompt) > 50, "Prompt content too short"
        assert "Agent 3: Main Coding Agent" in prompt, "Verification failed"
        print("[VERIFIED] PromptEngineWrapper successfully loaded system prompts from compiled vault.")
        return True
    except Exception as e:
        print(f"[ERROR] Verification failed: {e}")
        return False


def main():
    parser = argparse.ArgumentParser(description="AAISE Prompt Engine Locking & Compilation Utility")
    parser.add_argument("--compile", action="store_true", help="Compile vault.py into vault.pyc")
    parser.add_argument("--lock", action="store_true", help="Compile and remove plaintext vault.py (creates vault.py.bak)")
    parser.add_argument("--restore", action="store_true", help="Restore plaintext vault.py from backup")
    parser.add_argument("--verify", action="store_true", help="Verify import and prompt retrieval")

    args = parser.parse_args()

    if args.restore:
        restore_vault()
    elif args.lock:
        compile_vault(remove_source=True)
        verify_locked_engine()
    elif args.compile:
        compile_vault(remove_source=False)
        verify_locked_engine()
    elif args.verify:
        verify_locked_engine()
    else:
        # Default action: compile and verify without removing source
        compile_vault(remove_source=False)
        verify_locked_engine()


if __name__ == "__main__":
    main()
