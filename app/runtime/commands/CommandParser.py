"""Tokenizer + argument parser for SlashCommands.

The tokenizer is quote-aware (``'...'`` / ``"..."`` group content, quotes
removed) and treats backslash as a literal character so Windows paths like
``C:\\Users\\me`` and Unix paths like ``/home/me`` both survive. It is
position-aware (each Token carries its start/end) so the registry can compute
exact replacement offsets for completion.

``matchCommand`` does longest-prefix command-path matching. ``parseArguments``
splits the tokens after the command path into ``--flag value`` / ``--flag=value``
/ positional.
"""

from __future__ import annotations

from agent.UserMessages import LocalizedText

from app.runtime.commands.CommandModels import ParsedCommand


class Token:
    __slots__ = ("text", "start", "end")

    def __init__(self, text: str, start: int, end: int) -> None:
        self.text = text
        self.start = start
        self.end = end

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return f"Token({self.text!r},{self.start},{self.end})"


def tokenize(text: str) -> list[Token]:
    """Tokenize with quote grouping and literal backslashes. Position-aware."""
    tokens: list[Token] = []
    cur: list[str] = []
    cur_start = 0
    has_token = False
    in_single = False
    in_double = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_single:
            if ch == "'":
                in_single = False
            else:
                cur.append(ch)
            i += 1
            continue
        if in_double:
            if ch == '"':
                in_double = False
            else:
                cur.append(ch)  # backslash literal inside double quotes
            i += 1
            continue
        if ch.isspace():
            if has_token:
                tokens.append(Token("".join(cur), cur_start, i))
                cur = []
                has_token = False
            i += 1
            continue
        if not has_token:
            cur_start = i
            has_token = True
        if ch == "'":
            in_single = True
        elif ch == '"':
            in_double = True
        else:
            cur.append(ch)  # backslash literal outside quotes
        i += 1
    if has_token:
        tokens.append(Token("".join(cur), cur_start, n))
    return tokens


def matchCommand(token_texts: list[str], commands: list) -> object | None:
    """Longest-prefix match: the command whose token-path is a prefix of the input."""
    best = None
    best_len = 0
    for cmd in commands:
        ct = cmd.tokens
        if len(ct) <= len(token_texts) and token_texts[: len(ct)] == ct:
            if len(ct) > best_len:
                best = cmd
                best_len = len(ct)
    return best


def isPrefixOfCommand(token_texts: list[str], commands: list) -> list:
    """Commands whose token-path STARTS WITH token_texts (token_texts is a prefix).

    Used to detect an incomplete command (e.g. ``/session``) and to offer
    subcommand completion.
    """
    out = []
    for cmd in commands:
        ct = cmd.tokens
        if len(token_texts) < len(ct) and ct[: len(token_texts)] == token_texts:
            out.append(cmd)
    return out


def parseArguments(command, tokens: list[str]) -> tuple[dict[str, str], list[str]]:
    """Parse post-command tokens into (args by param name, positional list).

    Raises ValueError on an unknown flag or a value-flag missing its value.
    """
    args: dict[str, str] = {}
    positional: list[str] = []
    flags = {p.flag: p for p in command.params if p.flag}
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.startswith("--"):
            if "=" in tok:
                flag, _, val = tok.partition("=")
                if flag not in flags:
                    raise ValueError(LocalizedText('command.unknownOption', f"Unknown option: {flag}", option=flag))
                args[flags[flag].name] = val
                i += 1
            else:
                if tok not in flags:
                    raise ValueError(LocalizedText('command.unknownOption', f"Unknown option: {tok}", option=tok))
                p = flags[tok]
                if i + 1 >= len(tokens):
                    raise ValueError(LocalizedText('command.optionValue', f"Option {tok} requires a value", option=tok))
                args[p.name] = tokens[i + 1]
                i += 2
        else:
            positional.append(tok)
            i += 1
    return args, positional


def buildParsed(command, token_texts: list[str]) -> ParsedCommand:
    """Match command path, parse remaining args, return ParsedCommand.

    Raises ValueError with a human message on unknown/incomplete command or bad args.
    """
    remaining = token_texts[len(command.tokens):]
    args, positional = parseArguments(command, remaining)
    return ParsedCommand(command=command, args=args, positional=positional, raw=" ".join(token_texts))
