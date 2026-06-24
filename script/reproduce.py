#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple


ANNOT_LINE_RE = re.compile(r"^\s*(?://\s*@|/\*\s*@)")
COMMENT_OR_BLANK_RE = re.compile(r"^\s*(?://.*|/\*.*|\*.*|\*/\s*|)$")
FOLD_LINE_RE = re.compile(r"\b(?:ghost\s+)?(?:defer\s+fold|fold|unfold)\b")
UNFOLDING_IN_RE = re.compile(r"\bunfolding\b")
INVARIANT_LINE_RE = re.compile(r"\binvariant\b")
IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True)
class FunctionInfo:
    relpath: str
    start_line: int
    end_line: int
    body_start_line: int
    name: str
    receiver: Optional[str]
    qualname: str


@dataclass(frozen=True)
class FunctionMetrics:
    function: FunctionInfo
    gobra_annotation_lines: int
    gobra_annotation_lines_excluding_contract: int
    fold_unfold_defer_lines: int
    loop_invariant_lines: int

    @property
    def has_gobra_annotations(self) -> bool:
        return self.gobra_annotation_lines > 0

    @property
    def has_fold_unfold(self) -> bool:
        return self.fold_unfold_defer_lines > 0

    @property
    def has_loop_invariant(self) -> bool:
        return self.loop_invariant_lines > 0


def normalize_annotation_text(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("*"):
        stripped = stripped[1:].lstrip()
    return " ".join(stripped.split())


def extract_gobra_annotations(source: str) -> Dict[int, List[str]]:
    """
    Return a mapping from 1-based line number to Gobra annotation snippets found on that line.
    Supports both:
      - //@ ...
      - /*@ ... */
    """
    annotations: Dict[int, List[str]] = {}
    i = 0
    n = len(source)
    line = 1

    def add_line_annotation(line_no: int, text: str) -> None:
        normalized = normalize_annotation_text(text)
        if not normalized:
            return
        annotations.setdefault(line_no, []).append(normalized)

    while i < n:
        ch = source[i]

        if ch == "\n":
            line += 1
            i += 1
            continue

        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            j = i + 2
            while j < n and source[j] in " \t":
                j += 1
            line_end = source.find("\n", j)
            if line_end == -1:
                line_end = n
            if j < n and source[j] == "@":
                add_line_annotation(line, source[j + 1 : line_end])
            i = line_end
            continue

        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            j = i + 2
            while j < n and source[j] in " \t\r\n":
                j += 1
            end = source.find("*/", j)
            if end == -1:
                end = n
                end_len = 0
            else:
                end_len = 2
            block_text = source[j:end] if j < n and source[j] == "@" else None
            block_start_line = line
            block_raw = source[i : end + end_len]
            line += block_raw.count("\n")
            i = end + end_len
            if block_text is not None:
                for offset, part in enumerate(block_text.splitlines() or [""]):
                    add_line_annotation(block_start_line + offset, part)
            continue

        if ch == '"':
            i += 1
            while i < n:
                if source[i] == "\\" and i + 1 < n:
                    i += 2
                elif source[i] == '"':
                    i += 1
                    break
                else:
                    if source[i] == "\n":
                        line += 1
                    i += 1
            continue

        if ch == "'":
            i += 1
            while i < n:
                if source[i] == "\\" and i + 1 < n:
                    i += 2
                elif source[i] == "'":
                    i += 1
                    break
                else:
                    if source[i] == "\n":
                        line += 1
                    i += 1
            continue

        if ch == "`":
            i += 1
            while i < n and source[i] != "`":
                if source[i] == "\n":
                    line += 1
                i += 1
            if i < n and source[i] == "`":
                i += 1
            continue

        i += 1

    return annotations


def cleaned_source_for_func_scan(source: str) -> str:
    """
    Replace comments and string literal contents with spaces while preserving newlines and
    character positions. This lets us scan for top-level `func` declarations reliably enough
    for the benchmark without needing a full Go parser.
    """
    chars = list(source)
    i = 0
    n = len(chars)
    while i < n:
        ch = chars[i]
        if ch == "/" and i + 1 < n and chars[i + 1] == "/":
            j = i
            while j < n and chars[j] != "\n":
                if chars[j] != "\n":
                    chars[j] = " "
                j += 1
            i = j
            continue
        if ch == "/" and i + 1 < n and chars[i + 1] == "*":
            j = i
            chars[j] = " "
            j += 1
            chars[j] = " "
            j += 1
            while j + 1 < n and not (chars[j] == "*" and chars[j + 1] == "/"):
                if chars[j] != "\n":
                    chars[j] = " "
                j += 1
            if j + 1 < n:
                chars[j] = " "
                chars[j + 1] = " "
                j += 2
            i = j
            continue
        if ch == '"':
            chars[i] = " "
            i += 1
            while i < n:
                if chars[i] == "\\" and i + 1 < n:
                    chars[i] = " "
                    chars[i + 1] = " "
                    i += 2
                elif chars[i] == '"':
                    chars[i] = " "
                    i += 1
                    break
                else:
                    if chars[i] != "\n":
                        chars[i] = " "
                    i += 1
            continue
        if ch == "'":
            chars[i] = " "
            i += 1
            while i < n:
                if chars[i] == "\\" and i + 1 < n:
                    chars[i] = " "
                    chars[i + 1] = " "
                    i += 2
                elif chars[i] == "'":
                    chars[i] = " "
                    i += 1
                    break
                else:
                    if chars[i] != "\n":
                        chars[i] = " "
                    i += 1
            continue
        if ch == "`":
            chars[i] = " "
            i += 1
            while i < n and chars[i] != "`":
                if chars[i] != "\n":
                    chars[i] = " "
                i += 1
            if i < n and chars[i] == "`":
                chars[i] = " "
                i += 1
            continue
        i += 1
    return "".join(chars)


def line_number_at(source: str, idx: int) -> int:
    return source.count("\n", 0, idx) + 1


def extract_receiver_and_name(signature: str) -> Tuple[Optional[str], str]:
    """
    Extract a stable display name from a function/method signature header.
    Returns (receiver_type, function_name).
    """
    sig = " ".join(signature.split())
    if not sig.startswith("func"):
        return None, "<unknown>"
    rest = sig[4:].lstrip()
    receiver = None
    if rest.startswith("("):
        depth = 0
        end = None
        for idx, ch in enumerate(rest):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    end = idx
                    break
        if end is not None:
            receiver_raw = rest[1:end].strip()
            receiver_tokens = receiver_raw.split()
            if receiver_tokens:
                recv_type = receiver_tokens[-1]
                recv_type = recv_type.lstrip("*")
                recv_type = recv_type.split(".")[-1]
                recv_type = recv_type.split("[", 1)[0]
                receiver = recv_type
            rest = rest[end + 1 :].lstrip()
    m = IDENT_RE.match(rest)
    if not m:
        return receiver, "<unknown>"
    return receiver, m.group(0)


def extract_functions(relpath: str, source: str) -> List[FunctionInfo]:
    cleaned = cleaned_source_for_func_scan(source)
    match_starts = [m.start() for m in re.finditer(r"(?m)^[ \t]*func\b", cleaned)]
    top_level_depth: Dict[int, int] = {}
    wanted = set(match_starts)
    brace_depth = 0
    for idx, ch in enumerate(cleaned):
        if idx in wanted:
            top_level_depth[idx] = brace_depth
        if ch == "{":
            brace_depth += 1
        elif ch == "}":
            brace_depth = max(0, brace_depth - 1)
    funcs: List[FunctionInfo] = []
    for match in re.finditer(r"(?m)^[ \t]*func\b", cleaned):
        start_idx = match.start()
        if top_level_depth.get(start_idx, 0) != 0:
            continue

        i = match.end()
        paren_depth = 0
        bracket_depth = 0
        sig_brace_depth = 0
        body_start_idx: Optional[int] = None
        while i < len(cleaned):
            ch = cleaned[i]
            if ch == "(":
                paren_depth += 1
            elif ch == ")":
                paren_depth = max(0, paren_depth - 1)
            elif ch == "[":
                bracket_depth += 1
            elif ch == "]":
                bracket_depth = max(0, bracket_depth - 1)
            elif ch == "{":
                if paren_depth == 0 and bracket_depth == 0 and sig_brace_depth == 0:
                    body_start_idx = i
                    break
                sig_brace_depth += 1
            elif ch == "}":
                if sig_brace_depth > 0:
                    sig_brace_depth -= 1
            i += 1
        if body_start_idx is None:
            continue

        brace_depth = 1
        j = body_start_idx + 1
        while j < len(cleaned) and brace_depth > 0:
            ch = cleaned[j]
            if ch == "{":
                brace_depth += 1
            elif ch == "}":
                brace_depth -= 1
            j += 1
        if brace_depth != 0:
            continue
        end_idx = j - 1

        signature = cleaned[start_idx:body_start_idx]
        receiver, name = extract_receiver_and_name(signature)
        qualname = f"{receiver}.{name}" if receiver else name
        funcs.append(
            FunctionInfo(
                relpath=relpath,
                start_line=line_number_at(source, start_idx),
                end_line=line_number_at(source, end_idx),
                body_start_line=line_number_at(source, body_start_idx),
                name=name,
                receiver=receiver,
                qualname=qualname,
            )
        )
    return funcs


def is_comment_or_blank(line: str) -> bool:
    return bool(COMMENT_OR_BLANK_RE.match(line))


def associated_contract_lines(
    lines: Sequence[str], func_start_line: int, annotations: Dict[int, List[str]]
) -> List[int]:
    """
    Return the contiguous annotation lines immediately preceding the function.
    This intentionally does NOT absorb arbitrary preceding comment blocks, because
    they may belong to ghost helper declarations or ordinary documentation rather
    than to the function-level contract.
    """
    result: List[int] = []
    idx = func_start_line - 2
    while idx >= 0:
        line_no = idx + 1
        if line_no not in annotations:
            break
        result.append(line_no)
        idx -= 1
    result.reverse()
    return result


def line_has_fold_unfold(annotation_texts: Iterable[str]) -> bool:
    for text in annotation_texts:
        normalized = " ".join(text.split())
        if UNFOLDING_IN_RE.search(normalized):
            continue
        if FOLD_LINE_RE.search(normalized):
            return True
    return False


def line_has_loop_invariant(annotation_texts: Iterable[str]) -> bool:
    return any(INVARIANT_LINE_RE.search(" ".join(text.split())) for text in annotation_texts)


def compute_function_metrics(relpath: str, source: str) -> List[FunctionMetrics]:
    lines = source.splitlines()
    annotations = extract_gobra_annotations(source)
    functions = extract_functions(relpath, source)
    metrics: List[FunctionMetrics] = []

    for fn in functions:
        contract_lines = set(associated_contract_lines(lines, fn.start_line, annotations))
        body_lines = set(range(fn.start_line, fn.end_line + 1))
        relevant_lines = set(body_lines)
        relevant_lines.update(contract_lines)

        gobra_lines = 0
        gobra_lines_excluding_contract = 0
        fold_lines = 0
        invariant_lines = 0
        for line_no in sorted(relevant_lines):
            texts = annotations.get(line_no)
            if not texts:
                continue
            gobra_lines += 1
            if line_no in body_lines:
                gobra_lines_excluding_contract += 1
            if line_has_fold_unfold(texts):
                fold_lines += 1
            if line_has_loop_invariant(texts):
                invariant_lines += 1

        metrics.append(
            FunctionMetrics(
                function=fn,
                gobra_annotation_lines=gobra_lines,
                gobra_annotation_lines_excluding_contract=gobra_lines_excluding_contract,
                fold_unfold_defer_lines=fold_lines,
                loop_invariant_lines=invariant_lines,
            )
        )
    return metrics


def function_label(fn: FunctionInfo) -> str:
    return f"{fn.relpath}:{fn.start_line}:{fn.qualname}"


def mean(values: Sequence[int]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def collect_metrics(root: Path) -> List[FunctionMetrics]:
    all_metrics: List[FunctionMetrics] = []
    for path in sorted(root.rglob("*.go")):
        relpath = path.relative_to(root.parent).as_posix()
        source = path.read_text(encoding="utf-8")
        all_metrics.extend(compute_function_metrics(relpath, source))
    return all_metrics


def build_report(root: Path) -> Dict[str, object]:
    metrics = collect_metrics(root)
    annotated = [m for m in metrics if m.has_gobra_annotations]
    with_fold = [m for m in annotated if m.has_fold_unfold]
    with_invariant = [m for m in annotated if m.has_loop_invariant]
    total_gobra_annotation_lines = sum(m.gobra_annotation_lines for m in annotated)
    total_gobra_annotation_lines_excluding_contract = sum(
        m.gobra_annotation_lines_excluding_contract for m in annotated
    )
    total_fold_unfold_defer_lines = sum(m.fold_unfold_defer_lines for m in annotated)
    total_loop_invariant_lines = sum(m.loop_invariant_lines for m in annotated)
    fold_share_percent = (
        (100.0 * total_fold_unfold_defer_lines / total_gobra_annotation_lines)
        if total_gobra_annotation_lines > 0
        else 0.0
    )
    fold_share_percent_excluding_contract = (
        (100.0 * total_fold_unfold_defer_lines / total_gobra_annotation_lines_excluding_contract)
        if total_gobra_annotation_lines_excluding_contract > 0
        else 0.0
    )

    report = {
        "root": str(root),
        "go_file_count": sum(1 for _ in root.rglob("*.go")),
        "function_count": len(metrics),
        "gobra_annotated_function_count": len(annotated),
        "functions_with_fold_unfold_count": len(with_fold),
        "functions_with_loop_invariant_count": len(with_invariant),
        "total_gobra_annotation_lines": total_gobra_annotation_lines,
        "total_gobra_annotation_lines_excluding_contract": total_gobra_annotation_lines_excluding_contract,
        "total_fold_unfold_defer_lines": total_fold_unfold_defer_lines,
        "total_loop_invariant_lines": total_loop_invariant_lines,
        "fold_unfold_defer_share_percent_of_gobra_annotation_lines": fold_share_percent,
        "fold_unfold_defer_share_percent_of_gobra_annotation_lines_excluding_contract": fold_share_percent_excluding_contract,
        "average_gobra_annotation_lines_per_annotated_function": mean(
            [m.gobra_annotation_lines for m in annotated]
        ),
        "average_fold_unfold_defer_lines_per_annotated_function": mean(
            [m.fold_unfold_defer_lines for m in annotated]
        ),
        "average_loop_invariant_lines_per_annotated_function": mean(
            [m.loop_invariant_lines for m in annotated]
        ),
        "gobra_annotated_functions": [function_label(m.function) for m in annotated],
        "functions_with_fold_unfold": [function_label(m.function) for m in with_fold],
        "functions_with_loop_invariant": [function_label(m.function) for m in with_invariant],
        "per_function_metrics": [
            {
                "function": function_label(m.function),
                "gobra_annotation_lines": m.gobra_annotation_lines,
                "fold_unfold_defer_lines": m.fold_unfold_defer_lines,
                "loop_invariant_lines": m.loop_invariant_lines,
            }
            for m in annotated
        ],
    }
    return report


def print_human_report(report: Dict[str, object]) -> None:
    print(f"Root: {report['root']}")
    print(f".go file count: {report['go_file_count']}")
    print(f"Function/method count: {report['function_count']}")
    print(f"Gobra-annotated functions/methods: {report['gobra_annotated_function_count']}")
    print(f"Total Gobra annotation lines: {report['total_gobra_annotation_lines']}")
    print(
        "Total Gobra annotation lines excluding function-level contract lines: "
        f"{report['total_gobra_annotation_lines_excluding_contract']}"
    )
    print(f"Total fold/unfold lines: {report['total_fold_unfold_defer_lines']}")
    print(f"Total loop invariant lines: {report['total_loop_invariant_lines']}")
    print(
        "Average Gobra annotation lines per annotated function: "
        f"{report['average_gobra_annotation_lines_per_annotated_function']:.3f}"
    )
    print(
        "Average fold/unfold lines per annotated function: "
        f"{report['average_fold_unfold_defer_lines_per_annotated_function']:.3f}"
    )
    print(
        "Average loop invariant lines per annotated function: "
        f"{report['average_loop_invariant_lines_per_annotated_function']:.3f}"
    )
    print(
        f"Functions with at least one fold/unfold: "
        f"{report['functions_with_fold_unfold_count']}"
    )
    print(
        f"Functions with at least one loop invariant: "
        f"{report['functions_with_loop_invariant_count']}"
    )
    print(
        "Share of fold/unfold lines among total Gobra annotation lines: "
        f"{report['fold_unfold_defer_share_percent_of_gobra_annotation_lines']:.3f}%"
    )
    print(
        "Share of fold/unfold lines among Gobra annotation lines "
        "excluding function-level contract lines: "
        f"{report['fold_unfold_defer_share_percent_of_gobra_annotation_lines_excluding_contract']:.3f}%"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Measure Gobra annotation features over VerifiedSCION .go files."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path("benchmark/verifiedscion"),
        help="Root directory containing VerifiedSCION .go files.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the report as JSON instead of human-readable text.",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional path to write the JSON report.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    root = args.root.resolve()
    if not root.exists():
        raise SystemExit(f"Root does not exist: {root}")
    report = build_report(root)
    if args.json:
        text = json.dumps(report, indent=2)
        print(text)
    else:
        print_human_report(report)
    if args.json_out is not None:
        args.json_out.write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
