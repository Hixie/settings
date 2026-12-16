#!/usr/bin/env python3
"""Cases for antigravity-session, the ConversationService CLI and sidebar
group sorting helper."""

import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(os.path.dirname(HERE), "bin", "antigravity-session")
REPO_GROUPS = os.path.join(
    os.path.dirname(os.path.dirname(HERE)),
    "system-prompts",
    "gemini",
    "config",
    "session-groups.json",
)


class FakeServer(http.server.BaseHTTPRequestHandler):
    requests = []
    conversations = {}
    list_page_size = None
    omit_get_id = False
    create_tags = None

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        self.requests.append((self.path, self.headers.get("x-antigravity-csrf-token"), body))
        if self.path.endswith("/UpdateConversation"):
            cid = body["conversationId"]
            conv = dict(self.conversations.get(cid, {
                "id": cid,
                "metadata": {},
                "annotations": {},
                "state": {"runState": "RUN_STATE_RUNNING"},
            }))
            annotations = dict(conv.get("annotations") or {})
            annotations.update(body["annotations"])
            conv["annotations"] = annotations
            self.conversations[cid] = conv
            reply = conv
        elif self.path.endswith("/GetConversation"):
            cid = body["conversationId"]
            reply = dict(self.conversations[cid])
            if self.omit_get_id:
                reply.pop("id", None)
        elif self.path.endswith("/ListConversations"):
            items = list(self.conversations.values())
            if self.list_page_size:
                start = int(body.get("pageToken") or "0")
                end = start + self.list_page_size
                reply = {
                    "conversations": items[start:end],
                    "nextPageToken": str(end) if end < len(items) else "",
                }
            else:
                reply = {"conversations": items, "nextPageToken": ""}
        elif self.path.endswith("/CreateConversation"):
            annotations = {"title": body["title"]}
            if self.create_tags is not None:
                annotations["tags"] = list(self.create_tags)
            conv = {
                "id": "new-conv-id",
                "metadata": {"projectId": body.get("projectId", "")},
                "annotations": annotations,
                "state": {"runState": "RUN_STATE_RUNNING"},
            }
            self.conversations["new-conv-id"] = conv
            reply = {"conversation": conv}
        else:
            self.send_response(404)
            self.end_headers()
            return
        encoded = json.dumps(reply).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format, *args):
        pass


def run_cli(args, env):
    return subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, env=env)


def check(description, ok, detail=""):
    print("%s %s%s" % ("PASS" if ok else "FAIL", description, ": " + detail if detail else ""))
    return ok


def write_temp_json(payload):
    handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    with handle:
        if isinstance(payload, str):
            handle.write(payload)
        else:
            json.dump(payload, handle)
    return handle.name


def main():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeServer)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    base_env = {
        **os.environ,
        "ANTIGRAVITY_LS_ADDRESS": "%s:%d" % (host, port),
        "ANTIGRAVITY_CSRF_TOKEN": "tok-123",
        "ANTIGRAVITY_CONVERSATION_ID": "conv-abc",
        "ANTIGRAVITY_PROJECT_ID": "proj-xyz",
        "ANTIGRAVITY_SESSION_GROUPS": REPO_GROUPS,
    }
    passed = True
    try:
        # 1. get on ungrouped conversation keeps 3-column TSV and sends expected RPC
        FakeServer.conversations = {
            "conv-abc": {
                "id": "conv-abc",
                "metadata": {},
                "annotations": {"title": "old"},
                "state": {"runState": "RUN_STATE_IDLE"},
            }
        }
        FakeServer.requests.clear()
        res = run_cli(["get"], base_env)
        passed &= check(
            "get on ungrouped conversation prints 3-column TSV and sends expected RPC",
            res.returncode == 0
            and res.stdout.strip() == "conv-abc\tRUN_STATE_IDLE\told"
            and FakeServer.requests[-1] == (
                "/product.v1.ConversationService/GetConversation",
                "tok-123",
                {"conversationId": "conv-abc"},
            ),
            res.stderr.strip() or repr((res.stdout, FakeServer.requests[-1:])),
        )

        # 2. title auto-sorts using repo session-groups.json
        FakeServer.requests.clear()
        res = run_cli(["title", "W1: 🧱 Fix bug"], base_env)
        passed &= check(
            "title sets both title and matching active group",
            res.returncode == 0
            and res.stdout.strip() == "W1: 🧱 Fix bug"
            and FakeServer.requests[-1] == (
                "/product.v1.ConversationService/UpdateConversation",
                "tok-123",
                {
                    "conversationId": "conv-abc",
                    "annotations": {
                        "title": "W1: 🧱 Fix bug",
                        "conversationGroupId": "⚙️ 🧱 🔍 🏗️ 🚧 🔋 🪫 💫 🦚 🟠 👀",
                    },
                },
            ),
            res.stderr.strip() or repr(FakeServer.requests[-1:]),
        )

        # 3. get keeps 3-column TSV when grouped; get --json exposes conversationGroupId
        res = run_cli(["get"], base_env)
        passed &= check(
            "get preserves 3-column TSV output for grouped conversation",
            res.returncode == 0
            and res.stdout.strip() == "conv-abc\tRUN_STATE_IDLE\tW1: 🧱 Fix bug",
            res.stdout.strip(),
        )
        res = run_cli(["get", "--json"], base_env)
        get_data = json.loads(res.stdout) if res.returncode == 0 else {}
        passed &= check(
            "get --json includes annotations.conversationGroupId",
            res.returncode == 0
            and get_data.get("annotations", {}).get("conversationGroupId")
            == "⚙️ 🧱 🔍 🏗️ 🚧 🔋 🪫 💫 🦚 🟠 👀",
            res.stdout.strip(),
        )

        # 4. title already in target group omits conversationGroupId from UpdateConversation
        FakeServer.requests.clear()
        res = run_cli(["title", "W1: 🔍 Still active", "--json"], base_env)
        passed &= check(
            "title already in wanted group does not resend conversationGroupId",
            res.returncode == 0
            and json.loads(res.stdout)["annotations"]["title"] == "W1: 🔍 Still active"
            and FakeServer.requests[-1][2]["annotations"] == {"title": "W1: 🔍 Still active"},
            repr(FakeServer.requests[-1:]),
        )

        # 5. title with unmatched emoji skips GetConversation entirely
        FakeServer.requests.clear()
        res = run_cli(["title", "W1: 🍄 Unmapped state"], base_env)
        passed &= check(
            "title with unmapped state skips GetConversation RPC",
            res.returncode == 0
            and [r[0].rsplit("/", 1)[-1] for r in FakeServer.requests] == ["UpdateConversation"],
            repr(FakeServer.requests),
        )

        # 6. variation selectors, leading whitespace, extra spaces after colon, and emoji edge cases
        res = run_cli(["title", "  W1:   ⏸ Paused"], base_env)
        passed &= check(
            "leading whitespace, extra spaces after colon, and ⏸ match ⏸️",
            res.returncode == 0
            and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"] == "⏸️ ✈️",
            repr(FakeServer.conversations["conv-abc"]["annotations"]),
        )
        res = run_cli(["title", " 🏗 Minor fix"], base_env)
        passed &= check(
            "leading whitespace and 🏗 match 🏗️",
            res.returncode == 0
            and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"]
            == "⚙️ 🧱 🔍 🏗️ 🚧 🔋 🪫 💫 🦚 🟠 👀",
            repr(FakeServer.conversations["conv-abc"]["annotations"]),
        )
        res = run_cli(["title", "💬 Fix: 📡 colon in summary"], base_env)
        passed &= check(
            "leading state emoji wins over colon later in summary",
            res.returncode == 0
            and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"] == "💬 💭",
            repr(FakeServer.conversations["conv-abc"]["annotations"]),
        )
        FakeServer.requests.clear()
        res = run_cli(["title", "PR: fix 📡 flake"], base_env)
        passed &= check(
            "emoji later in summary does not trigger sorting",
            res.returncode == 0
            and [r[0].rsplit("/", 1)[-1] for r in FakeServer.requests] == ["UpdateConversation"]
            and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"] == "💬 💭",
            repr((FakeServer.requests, FakeServer.conversations["conv-abc"]["annotations"])),
        )
        res = run_cli(["title", "①: 📡 Non-emoji symbol prefix"], base_env)
        passed &= check(
            "enclosed alphanumeric ① is not mistaken for a leading emoji",
            res.returncode == 0
            and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"] == "📡",
            repr(FakeServer.conversations["conv-abc"]["annotations"]),
        )

        # 7. pinned conversation is left untouched
        FakeServer.conversations["conv-abc"]["annotations"]["pinned"] = True
        res = run_cli(["title", "W1: ✅ Ready"], base_env)
        passed &= check(
            "pinned conversation keeps its existing group",
            res.returncode == 0
            and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"] == "📡",
            repr(FakeServer.conversations["conv-abc"]["annotations"]),
        )
        FakeServer.conversations["conv-abc"]["annotations"]["pinned"] = False

        # 8. preserved Arc: group is left untouched
        FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"] = "Arc: Cryptography"
        res = run_cli(["title", "W1: ✅ Ready"], base_env)
        passed &= check(
            "Arc: group is preserved on title change",
            res.returncode == 0
            and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"]
            == "Arc: Cryptography",
            repr(FakeServer.conversations["conv-abc"]["annotations"]),
        )

        # 9. --no-sort skips group sorting
        FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"] = ""
        res = run_cli(["title", "--no-sort", "W1: ✅ Ready"], base_env)
        passed &= check(
            "--no-sort updates title without setting group",
            res.returncode == 0
            and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"] == "",
            repr(FakeServer.conversations["conv-abc"]["annotations"]),
        )

        # 10. group set (plain text and --json), --clear, and invalid empty/missing args
        res = run_cli(["group", "Arc: First"], base_env)
        passed &= check(
            "group sets conversationGroupId and prints it in plain text",
            res.returncode == 0
            and res.stdout.strip() == "Arc: First"
            and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"] == "Arc: First",
            res.stderr.strip() or res.stdout.strip(),
        )
        res = run_cli(["group", "Arc: Blocked upstream", "--json"], base_env)
        passed &= check(
            "group sets conversationGroupId directly and supports --json",
            res.returncode == 0
            and json.loads(res.stdout)["annotations"]["conversationGroupId"] == "Arc: Blocked upstream",
            res.stderr.strip() or res.stdout.strip(),
        )
        res = run_cli(["group", ""], base_env)
        passed &= check(
            "group rejects empty string without --clear",
            res.returncode != 0 and "non-empty" in res.stderr,
            res.stderr.strip(),
        )
        res = run_cli(["group", "Arc: X", "--clear"], base_env)
        passed &= check(
            "group rejects both group_id and --clear",
            res.returncode != 0,
            res.stderr.strip(),
        )
        res = run_cli(["group", "--clear"], base_env)
        passed &= check(
            "group --clear clears conversationGroupId",
            res.returncode == 0
            and res.stdout == "\n"
            and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"] == "",
            res.stderr.strip() or repr(res.stdout),
        )

        # 10b. archive and --unarchive (default ID, explicit ID + --json, and missing ID error)
        FakeServer.requests.clear()
        res = run_cli(["archive"], base_env)
        passed &= check(
            "archive sets annotations.archived=True on ANTIGRAVITY_CONVERSATION_ID",
            res.returncode == 0
            and res.stdout.strip() == "conv-abc\tarchived"
            and FakeServer.requests[-1] == (
                "/product.v1.ConversationService/UpdateConversation",
                "tok-123",
                {"conversationId": "conv-abc", "annotations": {"archived": True}},
            ),
            res.stderr.strip() or repr((res.stdout, FakeServer.requests[-1:])),
        )
        FakeServer.requests.clear()
        res = run_cli(["archive", "conv-abc", "--unarchive", "--json"], base_env)
        passed &= check(
            "archive --unarchive sets annotations.archived=False and supports --json",
            res.returncode == 0
            and json.loads(res.stdout)["annotations"]["archived"] is False
            and FakeServer.requests[-1][2] == {
                "conversationId": "conv-abc",
                "annotations": {"archived": False},
            },
            res.stderr.strip() or res.stdout.strip(),
        )
        no_cid_env = {k: v for k, v in base_env.items() if k != "ANTIGRAVITY_CONVERSATION_ID"}
        res = run_cli(["archive"], no_cid_env)
        passed &= check(
            "archive without ID or ANTIGRAVITY_CONVERSATION_ID fails",
            res.returncode != 0 and "no conversation ID" in res.stderr,
            res.stderr.strip(),
        )

        # 11. object-form groups, first-enabled wins, preserved group with emoji not indexed, ZWJ, flags, keycaps, skin tone
        custom_groups = write_temp_json({
            "preservePrefixes": ["Arc:"],
            "groups": [
                {"id": "disabled-id", "name": "🐤", "enabled": False},
                {"id": "uuid-arc-emoji", "name": "Arc: 🔥 Fire"},
                {"id": "uuid-eval-first", "name": "🐤 ✋ 🔴"},
                {"id": "uuid-eval-second", "name": "🐤 Later"},
                {"id": "uuid-fire-heart", "name": "❤️‍🔥"},
                {"id": "uuid-special", "name": "🇺🇸 1️⃣ ℹ️ 👍🏽"},
            ],
        })
        try:
            res = run_cli(["title", "W1: 🐤 Ready", "--groups-file", custom_groups], base_env)
            passed &= check(
                "first enabled group wins and resolves custom id",
                res.returncode == 0
                and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"]
                == "uuid-eval-first",
                res.stderr.strip() or repr(FakeServer.conversations["conv-abc"]["annotations"]),
            )
            res = run_cli(["title", "🔥 Fire drill", "--groups-file", custom_groups], base_env)
            passed &= check(
                "preserved group containing an emoji is not used as an auto-sort target",
                res.returncode == 0
                and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"]
                == "uuid-eval-first",
                repr(FakeServer.conversations["conv-abc"]["annotations"]),
            )
            res = run_cli(["title", "❤ Partial heart", "--groups-file", custom_groups], base_env)
            passed &= check(
                "❤ does not match joined emoji ❤️‍🔥",
                res.returncode == 0
                and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"]
                == "uuid-eval-first",
                repr(FakeServer.conversations["conv-abc"]["annotations"]),
            )
            res = run_cli(["title", "❤️‍🔥 Full fire heart", "--groups-file", custom_groups], base_env)
            passed &= check(
                "❤️‍🔥 matches joined emoji ❤️‍🔥",
                res.returncode == 0
                and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"]
                == "uuid-fire-heart",
                repr(FakeServer.conversations["conv-abc"]["annotations"]),
            )
            for emoji_title in ("🇺🇸 Flag", "1️⃣ Keycap", "ℹ️ Info", "👍🏽 Skin tone"):
                FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"] = ""
                res = run_cli(["title", emoji_title, "--groups-file", custom_groups], base_env)
                passed &= check(
                    "extended emoji token %s matches" % emoji_title.split()[0],
                    res.returncode == 0
                    and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"]
                    == "uuid-special",
                    repr(FakeServer.conversations["conv-abc"]["annotations"]),
                )
            FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"] = ""
            res = run_cli(["title", "🇺 Single regional indicator", "--groups-file", custom_groups], base_env)
            passed &= check(
                "single regional indicator does not match flag pair 🇺🇸",
                res.returncode == 0
                and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"] == "",
                repr(FakeServer.conversations["conv-abc"]["annotations"]),
            )
            FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"] = "uuid-arc-emoji"
            res = run_cli(["title", "W1: 🐤 Ready", "--groups-file", custom_groups], base_env)
            passed &= check(
                "preserved group matches via object-form name when id != name",
                res.returncode == 0
                and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"]
                == "uuid-arc-emoji",
                repr(FakeServer.conversations["conv-abc"]["annotations"]),
            )
        finally:
            os.remove(custom_groups)

        # 12. sort --all with pagination (dry-run, plain-text, and --json), plus single-conversation sort
        FakeServer.conversations = {
            "c1": {"id": "c1", "metadata": {}, "annotations": {"title": "💬 Question"}, "state": {}},
            "c2": {"id": "c2", "metadata": {}, "annotations": {"title": "W1: 🐤 Done", "pinned": True}, "state": {}},
            "c3": {"id": "c3", "metadata": {}, "annotations": {"title": "W2: 🫖 Idle", "conversationGroupId": "Arc: Keep"}, "state": {}},
            "c4": {"id": "c4", "metadata": {"parentConversationId": "c1"}, "annotations": {"title": "🧱 Sub"}, "state": {}},
            "c5": {"id": "c5", "metadata": {}, "annotations": {"title": "W3: 🪻 Merged", "conversationGroupId": "🪻"}, "state": {}},
            "c6": {"id": "c6", "metadata": {}, "annotations": {"title": ""}, "state": {}},
            "c7": {"id": "c7", "metadata": {}, "annotations": {"title": "W4: 📡 Deploy"}, "state": {}},
        }
        FakeServer.list_page_size = 3
        FakeServer.requests.clear()
        res = run_cli(["sort", "--all", "--dry-run"], base_env)
        list_calls = [r for r in FakeServer.requests if r[0].endswith("/ListConversations")]
        update_calls = [r for r in FakeServer.requests if r[0].endswith("/UpdateConversation")]
        passed &= check(
            "sort --all --dry-run paginates, prints plain-text plan, and skips updates",
            res.returncode == 0
            and len(list_calls) == 3
            and len(update_calls) == 0
            and res.stdout.splitlines() == [
                "c1\t💬 Question\t->\t💬 💭",
                "c7\tW4: 📡 Deploy\t->\t📡",
            ],
            repr((res.stdout, len(list_calls), len(update_calls))),
        )
        res = run_cli(["sort", "--all", "--json"], base_env)
        applied = json.loads(res.stdout) if res.returncode == 0 else []
        passed &= check(
            "sort --all updates matching conversations across pages",
            res.returncode == 0
            and [(c["id"], c["to"]) for c in applied] == [("c1", "💬 💭"), ("c7", "📡")]
            and FakeServer.conversations["c1"]["annotations"]["conversationGroupId"] == "💬 💭"
            and FakeServer.conversations["c7"]["annotations"]["conversationGroupId"] == "📡"
            and FakeServer.conversations["c2"]["annotations"].get("conversationGroupId") is None
            and FakeServer.conversations["c3"]["annotations"]["conversationGroupId"] == "Arc: Keep"
            and FakeServer.conversations["c4"]["annotations"].get("conversationGroupId") is None
            and FakeServer.conversations["c6"]["annotations"].get("conversationGroupId") is None,
            repr(FakeServer.conversations),
        )
        FakeServer.list_page_size = None

        # Single-conversation sort defaults to ANTIGRAVITY_CONVERSATION_ID and preserves ID if omitted
        FakeServer.conversations["conv-abc"] = {
            "id": "conv-abc",
            "metadata": {},
            "annotations": {"title": "💬 Default env id"},
            "state": {},
        }
        FakeServer.omit_get_id = True
        res = run_cli(["sort"], base_env)
        FakeServer.omit_get_id = False
        passed &= check(
            "sort without args uses ANTIGRAVITY_CONVERSATION_ID even when GetConversation omits id",
            res.returncode == 0
            and res.stdout.strip() == "conv-abc\t💬 Default env id\t->\t💬 💭"
            and FakeServer.conversations["conv-abc"]["annotations"]["conversationGroupId"] == "💬 💭",
            res.stderr.strip() or res.stdout.strip(),
        )

        # sort rejects both ID and --all
        res = run_cli(["sort", "c1", "--all"], base_env)
        passed &= check(
            "sort rejects both conversation ID and --all",
            res.returncode != 0,
            res.stderr.strip(),
        )

        # 13. start creates conversation with full RPC check, --no-sort, unmatched emoji, and pre-validation
        with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8") as f:
            f.write("Use labs W2.\nFix the thing.\n")
            prompt_file = f.name
        try:
            FakeServer.requests.clear()
            res = run_cli(["start", "--title", "W2: 🧱 Fix thing", "--prompt-file", prompt_file], base_env)
            create_req = FakeServer.requests[0] if FakeServer.requests else None
            update_req = FakeServer.requests[1] if len(FakeServer.requests) > 1 else None
            passed &= check(
                "start sends CreateConversation and one combined UpdateConversation for group and spawned-by tag",
                res.returncode == 0
                and res.stdout.strip() == "new-conv-id\tW2: 🧱 Fix thing"
                and [r[0].rsplit("/", 1)[-1] for r in FakeServer.requests]
                == ["CreateConversation", "UpdateConversation"]
                and create_req == (
                    "/product.v1.ConversationService/CreateConversation",
                    "tok-123",
                    {
                        "title": "W2: 🧱 Fix thing",
                        "prompt": [{"text": "Use labs W2.\nFix the thing.\n\n(Spawned by antigravity conv-abc.)\n"}],
                        "projectId": "proj-xyz",
                    },
                )
                and update_req == (
                    "/product.v1.ConversationService/UpdateConversation",
                    "tok-123",
                    {
                        "conversationId": "new-conv-id",
                        "annotations": {
                            "tags": ["spawned-by:conv-abc"],
                            "conversationGroupId": "⚙️ 🧱 🔍 🏗️ 🚧 🔋 🪫 💫 🦚 🟠 👀",
                        },
                    },
                ),
                res.stderr.strip() or repr(FakeServer.requests),
            )

            FakeServer.requests.clear()
            res = run_cli(
                ["start", "--title", "W2: 🧱 Already named", "--prompt", "From antigravity conv-abc.", "--no-sort"],
                base_env,
            )
            passed &= check(
                "start does not duplicate parent ID in prompt but still records spawned-by tag",
                res.returncode == 0
                and FakeServer.requests[0][2]["prompt"] == [{"text": "From antigravity conv-abc."}]
                and FakeServer.conversations["new-conv-id"]["annotations"].get("tags")
                == ["spawned-by:conv-abc"],
                repr((FakeServer.requests, FakeServer.conversations.get("new-conv-id"))),
            )

            no_parent_env = {k: v for k, v in base_env.items() if k != "ANTIGRAVITY_CONVERSATION_ID"}
            FakeServer.requests.clear()
            res = run_cli(
                ["start", "--title", "W2: 🧱 No parent env", "--prompt", "Standalone brief.", "--no-sort"],
                no_parent_env,
            )
            passed &= check(
                "start omits parent provenance and UpdateConversation when ANTIGRAVITY_CONVERSATION_ID is unset and --no-sort",
                res.returncode == 0
                and FakeServer.requests[0][2]["prompt"] == [{"text": "Standalone brief."}]
                and [r[0].rsplit("/", 1)[-1] for r in FakeServer.requests] == ["CreateConversation"],
                repr(FakeServer.requests),
            )

            FakeServer.requests.clear()
            res = run_cli(
                ["start", "--title", "W2: 🧱 No parent sorted", "--prompt", "Standalone brief."],
                no_parent_env,
            )
            passed &= check(
                "start with mapped emoji and no parent env sends conversationGroupId without tags",
                res.returncode == 0
                and [r[0].rsplit("/", 1)[-1] for r in FakeServer.requests]
                == ["CreateConversation", "UpdateConversation"]
                and FakeServer.requests[1][2]["annotations"]
                == {"conversationGroupId": "⚙️ 🧱 🔍 🏗️ 🚧 🔋 🪫 💫 🦚 🟠 👀"},
                repr(FakeServer.requests),
            )

            FakeServer.requests.clear()
            res = run_cli(["start", "--title", "W2: 🧱 Empty prompt", "--prompt", "", "--no-sort"], base_env)
            passed &= check(
                "start with empty prompt appends provenance without leading blank lines",
                res.returncode == 0
                and FakeServer.requests[0][2]["prompt"] == [{"text": "(Spawned by antigravity conv-abc.)\n"}],
                repr(FakeServer.requests),
            )

            FakeServer.requests.clear()
            res = run_cli(["start", "--title", "W2: ✅ Json start", "--prompt", "hi", "--json"], base_env)
            started_json = json.loads(res.stdout) if res.returncode == 0 else {}
            passed &= check(
                "start --json returns updated conversation with conversationGroupId and spawned-by tag",
                res.returncode == 0
                and started_json.get("conversation", {}).get("annotations", {}).get("conversationGroupId") == "✅"
                and started_json.get("conversation", {}).get("annotations", {}).get("tags")
                == ["spawned-by:conv-abc"],
                res.stderr.strip() or res.stdout.strip(),
            )

            FakeServer.requests.clear()
            res = run_cli(["start", "--title", "W2: 🧱 No sort", "--prompt", "hi", "--no-sort"], base_env)
            passed &= check(
                "start --no-sort skips group sorting while still recording spawned-by tag",
                res.returncode == 0
                and [r[0].rsplit("/", 1)[-1] for r in FakeServer.requests]
                == ["CreateConversation", "UpdateConversation"]
                and FakeServer.requests[1][2]["annotations"] == {"tags": ["spawned-by:conv-abc"]},
                repr(FakeServer.requests),
            )

            FakeServer.requests.clear()
            res = run_cli(["start", "--title", "W2: 🍄 Unmatched", "--prompt", "hi"], no_parent_env)
            passed &= check(
                "start with unmapped emoji and no parent env skips UpdateConversation",
                res.returncode == 0
                and [r[0].rsplit("/", 1)[-1] for r in FakeServer.requests] == ["CreateConversation"],
                repr(FakeServer.requests),
            )

            FakeServer.requests.clear()
            res = run_cli(["start", "--title", "W2: 🍄 Unmatched", "--prompt", "hi"], base_env)
            passed &= check(
                "start with unmapped emoji and parent env sends UpdateConversation with tags only",
                res.returncode == 0
                and [r[0].rsplit("/", 1)[-1] for r in FakeServer.requests]
                == ["CreateConversation", "UpdateConversation"]
                and FakeServer.requests[1][2]["annotations"] == {"tags": ["spawned-by:conv-abc"]},
                repr(FakeServer.requests),
            )

            blank_parent_env = dict(base_env, ANTIGRAVITY_CONVERSATION_ID="   ")
            FakeServer.requests.clear()
            res = run_cli(
                ["start", "--title", "W2: 🧱 Blank parent", "--prompt", "Standalone.", "--no-sort"],
                blank_parent_env,
            )
            passed &= check(
                "start treats whitespace-only ANTIGRAVITY_CONVERSATION_ID as unset",
                res.returncode == 0
                and FakeServer.requests[0][2]["prompt"] == [{"text": "Standalone."}]
                and [r[0].rsplit("/", 1)[-1] for r in FakeServer.requests] == ["CreateConversation"],
                repr(FakeServer.requests),
            )

            try:
                FakeServer.create_tags = ["existing-tag"]
                FakeServer.requests.clear()
                res = run_cli(["start", "--title", "W2: 🧱 Keep tags", "--prompt", "hi", "--no-sort"], base_env)
                passed &= check(
                    "start preserves pre-existing annotations.tags returned by CreateConversation",
                    res.returncode == 0
                    and FakeServer.requests[1][2]["annotations"]
                    == {"tags": ["existing-tag", "spawned-by:conv-abc"]},
                    repr(FakeServer.requests),
                )

                FakeServer.create_tags = ["existing-tag", "spawned-by:conv-abc"]
                FakeServer.requests.clear()
                res = run_cli(["start", "--title", "W2: 🧱 Dup tag", "--prompt", "hi", "--no-sort"], base_env)
                passed &= check(
                    "start skips duplicate spawned-by tag when CreateConversation already includes it",
                    res.returncode == 0
                    and [r[0].rsplit("/", 1)[-1] for r in FakeServer.requests] == ["CreateConversation"],
                    repr(FakeServer.requests),
                )
            finally:
                FakeServer.create_tags = None

            FakeServer.requests.clear()
            res = run_cli(
                ["start", "--title", "W2: 🧱 Bad cfg", "--prompt", "hi", "--groups-file", "/nonexistent/cfg.json"],
                base_env,
            )
            passed &= check(
                "start with invalid/missing --groups-file fails before CreateConversation",
                res.returncode != 0
                and len(FakeServer.requests) == 0
                and "failed to read" in res.stderr,
                repr((res.returncode, res.stderr.strip(), FakeServer.requests)),
            )
        finally:
            os.remove(prompt_file)

        # 14. Config validation fails loudly on invalid files and empty config rejects sort
        bad_configs = [
            ("malformed JSON", "{not json"),
            ("non-object JSON", ["🧱"]),
            ("unknown top-level key", {"groups": ["🧱"], "extra": True}),
            ("string preservePrefixes", {"preservePrefixes": "Arc:", "groups": ["🧱"]}),
            ("empty item in preservePrefixes", {"preservePrefixes": [""], "groups": ["🧱"]}),
            ("non-list groups", {"groups": "🧱"}),
            ("non-string non-dict group", {"groups": [123]}),
            ("empty string group", {"groups": [""]}),
            ("object missing name", {"groups": [{"id": "x"}]}),
            ("object empty id", {"groups": [{"id": "", "name": "🧱"}]}),
            ("object non-string id", {"groups": [{"id": 123, "name": "🧱"}]}),
            ("object non-bool enabled", {"groups": [{"name": "🧱", "enabled": "false"}]}),
            ("object unknown key", {"groups": [{"name": "🧱", "typo": True}]}),
        ]
        for label, payload in bad_configs:
            bad_path = write_temp_json(payload)
            try:
                res = run_cli(["sort", "--all", "--groups-file", bad_path], base_env)
                passed &= check(
                    "rejects invalid config (%s)" % label,
                    res.returncode != 0 and res.stderr.startswith("antigravity-session:"),
                    repr((res.returncode, res.stderr.strip())),
                )
            finally:
                os.remove(bad_path)

        # Invalid UTF-8 bytes and empty --groups-file fail cleanly
        raw_bad = tempfile.NamedTemporaryFile("wb", suffix=".json", delete=False)
        with raw_bad:
            raw_bad.write(b"\xff\xfe")
        try:
            res = run_cli(["sort", "--all", "--groups-file", raw_bad.name], base_env)
            passed &= check(
                "rejects non-UTF-8 config cleanly",
                res.returncode != 0 and res.stderr.startswith("antigravity-session: failed to read"),
                res.stderr.strip(),
            )
        finally:
            os.remove(raw_bad.name)

        res = run_cli(["title", "W1: 🧱 Empty path", "--groups-file", ""], base_env)
        passed &= check(
            "empty --groups-file fails loudly instead of falling back",
            res.returncode != 0 and res.stderr.startswith("antigravity-session: failed to read"),
            res.stderr.strip(),
        )

        empty_path = write_temp_json({"groups": []})
        try:
            res = run_cli(["sort", "--all", "--groups-file", empty_path], base_env)
            passed &= check(
                "sort exits with error when no groups are configured",
                res.returncode != 0 and "no groups configured" in res.stderr,
                res.stderr.strip(),
            )
        finally:
            os.remove(empty_path)

        # Implicit missing default file allows title without sorting, rejects sort, and fails on broken symlink
        with tempfile.TemporaryDirectory() as empty_home:
            no_cfg_env = dict(base_env, HOME=empty_home)
            no_cfg_env.pop("ANTIGRAVITY_SESSION_GROUPS", None)
            FakeServer.conversations = {
                "conv-abc": {"id": "conv-abc", "metadata": {}, "annotations": {"title": "old"}, "state": {}}
            }
            res = run_cli(["title", "W1: 🧱 No default config"], no_cfg_env)
            passed &= check(
                "missing implicit default config allows title without sorting",
                res.returncode == 0
                and "conversationGroupId" not in FakeServer.conversations["conv-abc"]["annotations"],
                res.stderr.strip() or repr(FakeServer.conversations["conv-abc"]["annotations"]),
            )
            res = run_cli(["sort"], no_cfg_env)
            passed &= check(
                "sort fails when implicit default config is missing",
                res.returncode != 0 and "no groups configured" in res.stderr,
                res.stderr.strip(),
            )
            cfg_dir = os.path.join(empty_home, ".gemini", "config")
            os.makedirs(cfg_dir)
            os.symlink("/nonexistent/target.json", os.path.join(cfg_dir, "session-groups.json"))
            res = run_cli(["title", "W1: 🧱 Broken link"], no_cfg_env)
            passed &= check(
                "broken symlink at default config path fails loudly",
                res.returncode != 0 and res.stderr.startswith("antigravity-session: failed to read"),
                res.stderr.strip(),
            )
    finally:
        server.shutdown()
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
