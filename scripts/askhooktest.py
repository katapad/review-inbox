"""askhook.py が、質問箱のある案件で依頼者への質問をチャットで済ませた返事だけを止めるかを確かめる。

使い方: python3 askhooktest.py
"""
import json
import os
import subprocess
import sys
import tempfile

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "askhook.py")
ok = []


def check(cond, name, detail=""):
    ok.append(bool(cond))
    print(("OK  " if cond else "NG  ") + name + ("" if cond else (" — " + detail if detail else "")))


with tempfile.TemporaryDirectory() as tmp:
    os.environ["REVIEW_HUB_ASKHOOK_LOG"] = os.path.join(tmp, "askhook.jsonl")
    os.environ.pop("REVIEW_INBOX_DEFAULT_PAGE", None)
    repo = os.path.join(tmp, "repo")
    os.makedirs(os.path.join(repo, ".git"))
    os.makedirs(os.path.join(repo, "data", "_inbox"))
    repo_inbox = os.path.join(repo, "data", "_inbox", "index.html")
    open(repo_inbox, "w").close()
    bare = os.path.join(tmp, "bare")
    os.makedirs(os.path.join(bare, ".git"))
    os.makedirs(os.path.join(repo, "src"))

    def run(event, args=(), env=None):
        run_env = os.environ.copy()
        if env:
            run_env.update(env)
        return subprocess.run(
            [sys.executable, HOOK, *args],
            input=json.dumps(event),
            capture_output=True,
            text=True,
            env=run_env,
        )

    for name, event, block in (
        ("チャットで許可を聞いた返事は止める", {"cwd": os.path.join(repo, "src"), "last_assistant_message": "直したよ。\nコミットしていいか教えてね💕"}, True),
        ("チャットで選ばせる返事は止める", {"cwd": repo, "last_assistant_message": "A と B、どっちにする？"}, True),
        ("質問箱に入れたと書いた返事は通す", {"cwd": repo, "last_assistant_message": "質問箱に 2 件足しました：通知。答えてね"}, False),
        ("質問の無い報告は通す", {"cwd": repo, "last_assistant_message": "直したよ。テストも通った"}, False),
        ("終わったら声をかけてと頼むだけの返事は通す", {"cwd": repo, "last_assistant_message": "台本 PC で更新してね。終わったら教えてね。こっちから確かめるね。"}, False),
        ("済んだら知らせてと頼むだけの返事は通す", {"cwd": repo, "last_assistant_message": "済んだら知らせてください"}, False),
        ("どれがいいか教えてと頼む返事は止める", {"cwd": repo, "last_assistant_message": "案は 3 つ。どれがいいか教えてね"}, True),
        # 2026-12-11 の誤った止め 2 件。返事の終わりに、依頼者の発言を「」で引いた行があり、その中の ？ で止めていた
        ("依頼者の発言を「」で引いた行の ？ では止めない", {"cwd": repo, "last_assistant_message":
            "作り替えを頼んだよ。\n\n元の要求: 「こういうのSlopですよ。？とかでいいんじゃないの。」\n検証根拠: 送信は受け付けられた。"}, False),
        ("「」で引いた質問のあとに自分で聞いたら止める", {"cwd": repo, "last_assistant_message":
            "元の要求: 「Chromeのアプリウィンドウってなに？」\nどっちにする？"}, True),
        ("「」が入れ子の引用の ？ では止めない", {"cwd": repo, "last_assistant_message":
            "元の要求: 「いつも思うが、「そろえる」ってなに？」\n検証根拠: 元の文を grep で見つけた。"}, False),
        ("2 回目の止めは通す", {"cwd": repo, "stop_hook_active": True, "last_assistant_message": "いい？"}, False),
        ("質問箱の無い案件は通す", {"cwd": bare, "last_assistant_message": "いい？"}, False),
        ("NO_REPLY は通す（Claude Code）", {"cwd": repo, "last_assistant_message": "NO_REPLY"}, False),
    ):
        r = run(event)
        out = json.loads(r.stdout) if r.stdout.strip() else {}
        good = r.returncode == 0 and (
            (out.get("decision") == "block") if block else (r.stdout == "")
        )
        check(good, name, r.stdout[:200] + r.stderr[:200])

    # 止めた文を記録し、2 回目の返事で「質問じゃない」と言われたら誤りとして記録する
    open(os.environ["REVIEW_HUB_ASKHOOK_LOG"], "w").close()
    run({"cwd": repo, "session_id": "s1", "last_assistant_message": "コミットしていい？"})
    run({"cwd": repo, "session_id": "s1", "stop_hook_active": True,
         "last_assistant_message": "質問じゃないよ。コミットは済ませてあって、報告の言い回しだった"})
    run({"cwd": repo, "session_id": "s2", "last_assistant_message": "A と B どっちにする？"})
    run({"cwd": repo, "session_id": "s2", "stop_hook_active": True, "last_assistant_message": "質問箱に 1 件足しました：A と B"})
    rows = [json.loads(l) for l in open(os.environ["REVIEW_HUB_ASKHOOK_LOG"], encoding="utf-8")]
    stops = {r["session"]: r for r in rows if r["kind"] == "stop"}
    verdicts = {r["id"]: r["verdict"] for r in rows if r["kind"] == "verdict"}
    check(
        stops["s1"]["sentence"] == "コミットしていい？"
        and verdicts.get(stops["s1"]["id"]) == "誤り"
        and verdicts.get(stops["s2"]["id"]) == "正しい",
        "止めた文と、2 回目の返事での正しい・誤りを記録する",
    )
    r = subprocess.run([sys.executable, HOOK, "--report"], capture_output=True, text=True)
    check("誤り 1" in r.stdout and "コミットしていい？" in r.stdout, "--report で誤った止めを一覧にする")

    # hook が最後の返事を渡さないときは、会話の記録の終わりから読む（Claude Code）
    log = os.path.join(tmp, "t.jsonl")
    with open(log, "w", encoding="utf-8") as f:
        f.write(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "どっちがいい？"}]}}) + "\n")
    r = run({"cwd": repo, "transcript_path": log})
    check('"block"' in r.stdout, "会話の記録から最後の返事を読む")

    # --- Antigravity Stop hook ---
    def write_jsonl(path, items):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            for item in items:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")

    def agy_event(transcript, cwd=repo, conv="agy-c1", cont=False, reason="NO_TOOL_CALL"):
        return {
            "hookEventName": "Stop",
            "conversationId": conv,
            "continuationActive": cont,
            "terminationReason": reason,
            "cwd": cwd,
            "transcriptPath": transcript,
        }

    # 1. 通常の質問で止める（decision: "continue"）
    agy_t1 = os.path.join(tmp, "agy1", "transcript.jsonl")
    write_jsonl(agy_t1, [
        {"step_index": 0, "type": "USER_INPUT", "content": "直して"},
        {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "read_file"}]},
        {"step_index": 2, "type": "GENERIC", "content": "file body"},
        {"step_index": 3, "type": "PLANNER_RESPONSE", "content": "直したよ。\nA と B、どっちにする？"},
    ])
    r = run(agy_event(agy_t1, cwd=os.path.join(repo, "src")))
    out = json.loads(r.stdout) if r.stdout.strip() else None
    check(
        r.returncode == 0
        and isinstance(out, dict)
        and set(out.keys()) == {"decision", "reason"}
        and out["decision"] == "continue"
        and repo_inbox in out["reason"],
        "Antigravity: 通常の質問で continue を返す",
        r.stdout[:200] + r.stderr[:200],
    )

    # 2. 質問箱に入れた返答は通す（空 JSON {}）
    agy_t2 = os.path.join(tmp, "agy2", "transcript.jsonl")
    write_jsonl(agy_t2, [
        {"step_index": 0, "type": "USER_INPUT", "content": "決めて"},
        {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "質問箱に 1 件足しました：色。答えてね"},
    ])
    r = run(agy_event(agy_t2))
    check(r.returncode == 0 and r.stdout.strip() == "{}", "Antigravity: 質問箱に入れた返答は {} で通す", r.stdout[:200])

    # 3. 質問の無い報告は通す（{}）
    agy_t3 = os.path.join(tmp, "agy3", "transcript.jsonl")
    write_jsonl(agy_t3, [
        {"step_index": 0, "type": "USER_INPUT", "content": "直して"},
        {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "直したよ。テストも全部通った。"},
    ])
    r = run(agy_event(agy_t3))
    check(r.returncode == 0 and r.stdout.strip() == "{}", "Antigravity: 質問の無い報告は {} で通す", r.stdout[:200])

    # 4. NO_REPLY は通す（{}）
    agy_t4 = os.path.join(tmp, "agy4", "transcript.jsonl")
    write_jsonl(agy_t4, [
        {"step_index": 0, "type": "USER_INPUT", "content": "heartbeat"},
        {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "  NO_REPLY\n"},
    ])
    r = run(agy_event(agy_t4))
    check(r.returncode == 0 and r.stdout.strip() == "{}", "Antigravity: NO_REPLY は {} で通す", r.stdout[:200])

    # 5. terminationReason が NO_TOOL_CALL 以外（異常終了・キャンセル）は質問でも通す
    for term in ("USER_CANCELED", "ERROR", "MAX_INVOCATIONS"):
        r = run(agy_event(agy_t1, reason=term))
        check(
            r.returncode == 0 and r.stdout.strip() == "{}",
            f"Antigravity: terminationReason={term} は {{}} で通す",
            r.stdout[:200],
        )

    # 6. continuationActive: true は通して verdict を記録する
    open(os.environ["REVIEW_HUB_ASKHOOK_LOG"], "w").close()
    agy_v1 = os.path.join(tmp, "agy_v1", "transcript.jsonl")
    write_jsonl(agy_v1, [{"step_index": 1, "type": "PLANNER_RESPONSE", "content": "コミットしていい？"}])
    r1 = run(agy_event(agy_v1, conv="agy-s1", cont=False))
    write_jsonl(agy_v1, [
        {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "コミットしていい？"},
        {"step_index": 2, "type": "PLANNER_RESPONSE", "content": "質問じゃないよ。報告の言い回しだった"},
    ])
    r2 = run(agy_event(agy_v1, conv="agy-s1", cont=True))

    agy_v2 = os.path.join(tmp, "agy_v2", "transcript.jsonl")
    write_jsonl(agy_v2, [{"step_index": 1, "type": "PLANNER_RESPONSE", "content": "A と B どっちにする？"}])
    r3 = run(agy_event(agy_v2, conv="agy-s2", cont=False))
    write_jsonl(agy_v2, [
        {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "A と B どっちにする？"},
        {"step_index": 2, "type": "PLANNER_RESPONSE", "content": "質問箱に 1 件足しました：A と B"},
    ])
    r4 = run(agy_event(agy_v2, conv="agy-s2", cont=True))

    rows = [json.loads(l) for l in open(os.environ["REVIEW_HUB_ASKHOOK_LOG"], encoding="utf-8")]
    stops = {r["session"]: r for r in rows if r["kind"] == "stop"}
    verdicts = {r["id"]: r["verdict"] for r in rows if r["kind"] == "verdict"}
    check(
        json.loads(r1.stdout).get("decision") == "continue"
        and r2.stdout.strip() == "{}"
        and json.loads(r3.stdout).get("decision") == "continue"
        and r4.stdout.strip() == "{}"
        and stops["agy-s1"]["sentence"] == "コミットしていい？"
        and verdicts.get(stops["agy-s1"]["id"]) == "誤り"
        and verdicts.get(stops["agy-s2"]["id"]) == "正しい",
        "Antigravity: continuationActive: true は {} で通して verdict を記録する",
        f"stops={stops} verdicts={verdicts}",
    )

    # 7. transcript_full.jsonl フォールバック（step_index 一致で全文を読む）
    agy_trunc = os.path.join(tmp, "agy_trunc", "transcript.jsonl")
    agy_full = os.path.join(tmp, "agy_trunc", "transcript_full.jsonl")
    write_jsonl(agy_trunc, [
        {"step_index": 3, "type": "PLANNER_RESPONSE", "content": "前の返答。問題なし。"},
        {"step_index": 5, "type": "PLANNER_RESPONSE", "content": "長文...\n<truncated 3000 bytes>\n...以上です", "truncated_fields": ["content"]},
    ])
    write_jsonl(agy_full, [
        {"step_index": 3, "type": "PLANNER_RESPONSE", "content": "前の返答。問題なし。"},
        {"step_index": 5, "type": "PLANNER_RESPONSE", "content": "長文の全文。\nA と B、どっちにする？"},
    ])
    r = run(agy_event(agy_trunc))
    out = json.loads(r.stdout) if r.stdout.strip() else {}
    check(
        r.returncode == 0 and out.get("decision") == "continue",
        "Antigravity: truncated_fields に content があるとき transcript_full.jsonl から step_index で全文を読んで止める",
        r.stdout[:200],
    )

    # 7b. transcript_full.jsonl の全文に「質問箱に入れた」があるときは通す
    agy_trunc2 = os.path.join(tmp, "agy_trunc2", "transcript.jsonl")
    agy_full2 = os.path.join(tmp, "agy_trunc2", "transcript_full.jsonl")
    write_jsonl(agy_trunc2, [
        {"step_index": 7, "type": "PLANNER_RESPONSE", "content": "報告\n<truncated 2000 bytes>\nこれでいい？", "truncated_fields": ["content"]},
    ])
    write_jsonl(agy_full2, [
        {"step_index": 7, "type": "PLANNER_RESPONSE", "content": "質問箱に 1 件足しました：確認。\nこれでいい？"},
    ])
    r = run(agy_event(agy_trunc2))
    check(
        r.returncode == 0 and r.stdout.strip() == "{}",
        "Antigravity: transcript_full.jsonl の全文に質問箱へ足した文があれば {} で通す",
        r.stdout[:200],
    )

    # 7c. step_index が無いときは transcript_full.jsonl 末尾の PLANNER_RESPONSE を読む
    agy_trunc3 = os.path.join(tmp, "agy_trunc3", "transcript.jsonl")
    agy_full3 = os.path.join(tmp, "agy_trunc3", "transcript_full.jsonl")
    write_jsonl(agy_trunc3, [
        {"type": "PLANNER_RESPONSE", "content": "省略", "truncated_fields": ["content"]},
    ])
    write_jsonl(agy_full3, [
        {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "問題ありません。"},
        {"step_index": 2, "type": "PLANNER_RESPONSE", "content": "どちらを選びますか？"},
    ])
    r = run(agy_event(agy_trunc3))
    out = json.loads(r.stdout) if r.stdout.strip() else {}
    check(
        r.returncode == 0 and out.get("decision") == "continue",
        "Antigravity: step_index 無しの省略時は transcript_full.jsonl 末尾の PLANNER_RESPONSE を読む",
        r.stdout[:200],
    )

    # 8. 前のターンの質問（USER_INPUT の前）を拾わない
    agy_prev = os.path.join(tmp, "agy_prev", "transcript.jsonl")
    write_jsonl(agy_prev, [
        {"step_index": 0, "type": "PLANNER_RESPONSE", "content": "どっちにする？"},
        {"step_index": 1, "type": "USER_INPUT", "content": "A で"},
        {"step_index": 2, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "run_command"}]},
    ])
    r = run(agy_event(agy_prev))
    check(
        r.returncode == 0 and r.stdout.strip() == "{}",
        "Antigravity: USER_INPUT より前のターンの質問を誤って拾わない",
        r.stdout[:200],
    )

    # 9. ボットホーム（.git も _inbox も無いディレクトリ）での --inbox / REVIEW_INBOX_DEFAULT_PAGE
    bot_home = os.path.join(tmp, "bot-home")
    os.makedirs(bot_home)
    shared_inbox_dir = os.path.join(tmp, "shared", "_inbox")
    os.makedirs(shared_inbox_dir)
    shared_inbox_page = os.path.join(shared_inbox_dir, "index.html")
    open(shared_inbox_page, "w").close()

    # 指定無しならボットホームでは通す
    r = run(agy_event(agy_t1, cwd=bot_home))
    check(r.returncode == 0 and r.stdout.strip() == "{}", "ボットホーム: 質問箱指定が無ければ {} で通す", r.stdout[:200])

    # --inbox に _inbox ディレクトリを指定すると止める
    r = run(agy_event(agy_t1, cwd=bot_home), args=("--inbox", shared_inbox_dir))
    out = json.loads(r.stdout) if r.stdout.strip() else {}
    check(
        r.returncode == 0 and out.get("decision") == "continue" and shared_inbox_page in out.get("reason", ""),
        "ボットホーム: --inbox に _inbox フォルダを指定すると止める",
        r.stdout[:200],
    )

    # --inbox に index.html のパスを指定すると止める
    r = run(agy_event(agy_t1, cwd=bot_home), args=("--inbox", shared_inbox_page))
    out = json.loads(r.stdout) if r.stdout.strip() else {}
    check(
        r.returncode == 0 and out.get("decision") == "continue" and shared_inbox_page in out.get("reason", ""),
        "ボットホーム: --inbox に index.html を指定すると止める",
        r.stdout[:200],
    )

    # REVIEW_INBOX_DEFAULT_PAGE（ディレクトリ・index.html）で止める
    for label, val in (("フォルダ", shared_inbox_dir), ("index.html", shared_inbox_page)):
        r = run(agy_event(agy_t1, cwd=bot_home), env={"REVIEW_INBOX_DEFAULT_PAGE": val})
        out = json.loads(r.stdout) if r.stdout.strip() else {}
        check(
            r.returncode == 0 and out.get("decision") == "continue" and shared_inbox_page in out.get("reason", ""),
            f"ボットホーム: REVIEW_INBOX_DEFAULT_PAGE（{label}）で止める",
            r.stdout[:200],
        )

    # ボットホーム + --inbox 指定時でも NO_REPLY は通す
    r = run(agy_event(agy_t4, cwd=bot_home), args=("--inbox", shared_inbox_dir))
    check(r.returncode == 0 and r.stdout.strip() == "{}", "ボットホーム: --inbox 指定時でも NO_REPLY は {} で通す", r.stdout[:200])

    # 10. 優先順位: cwd のリポジトリ内 _inbox/index.html が --inbox・REVIEW_INBOX_DEFAULT_PAGE より優先される
    r = run(
        agy_event(agy_t1, cwd=os.path.join(repo, "src")),
        args=("--inbox", shared_inbox_dir),
        env={"REVIEW_INBOX_DEFAULT_PAGE": shared_inbox_page},
    )
    out = json.loads(r.stdout) if r.stdout.strip() else {}
    check(
        r.returncode == 0
        and out.get("decision") == "continue"
        and repo_inbox in out.get("reason", "")
        and shared_inbox_page not in out.get("reason", ""),
        "優先順位: リポジトリ内の _inbox/index.html を --inbox や REVIEW_INBOX_DEFAULT_PAGE より優先する",
        r.stdout[:200],
    )

print(f"{sum(ok)} / {len(ok)} 通過")
sys.exit(0 if all(ok) else 1)
