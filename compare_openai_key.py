from __future__ import annotations
import os
from dotenv import load_dotenv


def read_env_file_key(path: str = ".env") -> str | None:
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.startswith("OPENAI_API_KEY="):
                return line.strip().split("=", 1)[1]
    return None


def main() -> int:
    # Load without override first
    load_dotenv()
    env_value = os.getenv("OPENAI_API_KEY")
    file_value = read_env_file_key()

    def desc(label: str, value: str | None) -> str:
        if not value:
            return f"{label}: MISSING"
        return f"{label}: len={len(value)}, startswith={value[:7]}..."

    print(desc(".env value", file_value))
    print(desc("process env", env_value))
    print("same value:", bool(env_value and file_value and env_value == file_value))

    # Try overriding from .env
    load_dotenv(override=True)
    env_value2 = os.getenv("OPENAI_API_KEY")
    print(desc("process env after override", env_value2))
    print("same as .env after override:", bool(env_value2 and file_value and env_value2 == file_value))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


