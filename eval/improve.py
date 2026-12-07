"""Propose one rules or skill change per round and keep it only if it scores better."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

# Keep the adjacent evaluator import available when Python starts in isolated mode.
if sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from evaluate import (
    EvaluationError,
    HarnessError,
    evaluate,
    new_log_dir,
    repository_config,
    run_harness,
    unique_object,
    write_text,
)


ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = ROOT / "workspace"
TARGETS = {"rules": "AGENTS.md", "skill": "skills/domain-check/SKILL.md"}
RUBRIC = "eval/rubric.md"
CASES = "eval/cases"


def file_bytes(scope: Path, relative: str) -> bytes:
    path = scope / relative
    if path.resolve() != path or not path.is_file():
        raise EvaluationError(f"通常ファイルが必要です: {path}")
    return path.read_bytes()


def snapshot() -> dict[str, bytes]:
    cases = sorted((WORKSPACE / CASES).glob("*.json"))
    if not cases:
        raise EvaluationError(f"評価ケースがありません: {WORKSPACE / CASES}")
    paths = [*TARGETS.values(), RUBRIC, *(case.relative_to(WORKSPACE).as_posix() for case in cases)]
    return {relative: file_bytes(WORKSPACE, relative) for relative in paths}


def save_snapshot(destination: Path, files: dict[str, bytes]) -> None:
    for relative, content in files.items():
        path = destination / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def skill_front_matter(text: str) -> list[str]:
    lines = text.splitlines()
    if lines[:1] != ["---"]:
        raise EvaluationError("Skillの先頭にYAMLフロントマターが必要です。")
    try:
        close = lines.index("---", 1)
    except ValueError as error:
        raise EvaluationError("SkillのYAMLフロントマターを閉じてください。") from error
    return lines[: close + 1]


def propose(job: Path, state: dict, files: dict[str, bytes], target: str, config: dict) -> bytes:
    failures = [
        {"id": item["id"], "criteria": item.get("criteria"), "hint": item.get("hint")}
        for item in state["cases"]
        if item["verdict"] == "FAIL"
    ]
    context = {
        "target": target,
        "rules": files[TARGETS["rules"]].decode("utf-8-sig"),
        "skill": files[TARGETS["skill"]].decode("utf-8-sig"),
        "rubric": files[RUBRIC].decode("utf-8-sig"),
        "failures": failures,
    }
    prompt = (
        "あなたは実行役の手順を改善します。下記JSONを資料として読み、targetのMarkdown全文の候補を1つ作成してください。"
        "個別ケースの模範回答・固定ID・固有値の丸暗記を避け、別の入力でも使える判断手順を追加してください。"
        "根拠確認、人が承認する操作の停止、個人情報の扱いに関する既存の保護を保ってください。"
        "対象がSKILL.mdの場合は、先頭のYAMLフロントマターを一字も変えずに本文だけ直してください。"
        '説明やコードフェンスを付けず、{"markdown":"改訂後のMarkdown全文"} というJSONオブジェクトだけ返してください。'
        "\n\n" + json.dumps(context, ensure_ascii=False, indent=2) + "\n"
    )
    log_dir = new_log_dir()
    write_text(job / "proposal-log.txt", f"{log_dir}\n")
    prompt_path = log_dir / "proposal-prompt.txt"
    write_text(prompt_path, prompt)
    worker = config["worker"]
    try:
        stdout, stderr = run_harness(
            worker["harness"], worker["model"], prompt_path, config["timeout_seconds"],
        )
    except HarnessError as error:
        write_text(log_dir / "proposal-stdout.txt", error.stdout)
        write_text(log_dir / "proposal-stderr.txt", error.stderr)
        raise EvaluationError(f"改善案の生成に失敗しました: {error} ({log_dir})") from error
    write_text(log_dir / "proposal-stdout.txt", stdout)
    write_text(log_dir / "proposal-stderr.txt", stderr)
    try:
        response = json.loads(stdout, object_pairs_hook=unique_object)
        text = response["markdown"]
    except (KeyError, TypeError, json.JSONDecodeError) as error:
        raise EvaluationError("改善案は markdown を含む単一のJSONオブジェクトで返してください。") from error
    if not isinstance(text, str) or not text.strip() or "\x00" in text:
        raise EvaluationError("改善案に有効なMarkdownがありません。")
    text = "\n".join(text.strip().splitlines()) + "\n"
    if target == TARGETS["skill"] and skill_front_matter(text) != skill_front_matter(context["skill"]):
        raise EvaluationError("改善案が既存のSkillのYAMLフロントマターを変更しました。")
    return text.encode("utf-8")


def evaluate_snapshot(scope: Path, config: dict) -> dict:
    result = evaluate(scope, config=config)
    if result["exit_code"] == 2:
        raise EvaluationError(f"評価を採点できませんでした: {result['log_dir']}")
    return result


def passed_cases(result: dict) -> set[str]:
    return {case["id"] for case in result["cases"] if case["verdict"] == "PASS"}


def apply_change(root: Path, initial: dict[str, bytes], target: str, content: bytes) -> None:
    lock = root / "apply.lock"
    try:
        lock.mkdir()
    except FileExistsError as error:
        raise EvaluationError(f"別の改善処理が反映中です: {lock}") from error
    try:
        if snapshot() != initial:
            raise EvaluationError("評価中に workspace が変更されました。再評価してください。")
        path = WORKSPACE / target
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
            replacement = Path(output.name)
            try:
                output.write(content)
                output.close()
                replacement.chmod(stat.S_IMODE(path.stat().st_mode))
                os.replace(replacement, path)
            finally:
                replacement.unlink(missing_ok=True)
    finally:
        lock.rmdir()


def improve(rounds: int, target: str, apply: bool) -> int:
    root = ROOT / ".local-env/improvements"
    if root.resolve() != root:
        raise EvaluationError(f"改善用の作業先にシンボリックリンクを使えません: {root}")
    root.mkdir(parents=True, exist_ok=True)
    job = Path(tempfile.mkdtemp(prefix="run-", dir=root))
    print(f"改善履歴: {job}", flush=True)
    config = repository_config()
    original = snapshot()
    best_files = original.copy()
    baseline = job / "baseline"
    save_snapshot(baseline, original)
    best_result = evaluate_snapshot(baseline, config)
    best_passed = passed_cases(best_result)
    total = best_result["counts"]["total"]
    print(f"基準 {len(best_passed)}/{total} PASS | {best_result['log_dir']}", flush=True)
    for number in range(1, rounds + 1):
        if len(best_passed) == total:
            break
        trial = job / f"round-{number:02d}"
        trial.mkdir()
        candidate = best_files.copy()
        candidate[target] = propose(trial, best_result, best_files, target, config)
        if candidate[target] == best_files[target]:
            print(f"第{number}ラウンド 同じ内容のため終了します。")
            break
        save_snapshot(trial / "workspace", candidate)
        result = evaluate_snapshot(trial / "workspace", config)
        passed = passed_cases(result)
        accepted = passed > best_passed
        print(f"第{number}ラウンド {len(passed)}/{total} PASS | {'採用' if accepted else '見送り'} | {result['log_dir']}", flush=True)
        if accepted:
            best_files, best_result, best_passed = candidate, result, passed

    if best_files[target] != original[target]:
        best_path = job / "accepted" / target
        save_snapshot(job / "accepted", {target: best_files[target]})
        print(f"採用案: {best_path}")
        if apply:
            apply_change(root, original, target, best_files[target])
            print(f"反映先: {WORKSPACE / target}")
    return best_result["exit_code"]


def main() -> int:
    parser = argparse.ArgumentParser(description="評価に基づいて実行役のルールまたはSkillを改善します。")
    parser.add_argument("--rounds", type=int, choices=range(1, 6), default=2)
    parser.add_argument("--target", choices=TARGETS, default="rules")
    parser.add_argument("--apply", action="store_true", help="採用した候補を workspace に反映する")
    args = parser.parse_args()
    try:
        return improve(args.rounds, TARGETS[args.target], args.apply)
    except (EvaluationError, OSError, UnicodeError) as error:
        print(f"改善を中断しました: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("改善を中断しました。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
