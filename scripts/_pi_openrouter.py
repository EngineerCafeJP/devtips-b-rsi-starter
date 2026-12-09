"""Keep Pi's built-in OpenRouter evaluator separate from saved Pi credentials."""

from pathlib import Path


def use_explicit_openrouter_profile(provider: str, session: Path, env: dict) -> None:
    if provider.casefold() != "openrouter":
        return
    # Pi prefers its saved auth/model settings over process environment keys.
    # A clean profile also prevents an old base URL override from seeing the key.
    if not env.get("OPENROUTER_API_KEY", "").strip():
        raise ValueError("OpenRouter の評価には DEVTIPS_OPENROUTER_API_KEY を設定してください。")
    profile = session / "pi-agent"
    profile.mkdir(mode=0o700)
    env["PI_CODING_AGENT_DIR"] = str(profile)
