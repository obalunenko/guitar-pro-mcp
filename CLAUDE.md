# Claude Code

@AGENTS.md

Use the shared guide above for setup, code ownership, data handling and verification. If the client does not resolve imports, open [AGENTS.md](AGENTS.md) directly.

For the v0.3.0 compatibility task, read [docs/v0.3.0-native-handoff.md](docs/v0.3.0-native-handoff.md) before changing code. Check the current branch and PR first. Reproduce each remaining failure and add a regression test before fixing it. Keep the MIDI and comparison changes independently reviewable.

Run commands from the repository root. Use the checkout's Python interpreter and local sources. If a registered Guitar Pro MCP is available, confirm its revision before using it as evidence. If the desktop app is unavailable, report the native check as pending and provide the exact reproduction steps.

Answer Oleg in Russian. Keep repository documentation and commit messages in English.
