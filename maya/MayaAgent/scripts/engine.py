"""Single-step root agent state machine; no Maya or Qt imports, no provider lock-in."""
from __future__ import annotations

import hashlib
import time
import uuid

from .protocol import AgentError, FatalSafetyError, SYSTEM, clean, encode, parse_decision
from .tools import REGISTRY, Policy, validate_checks


class AgentSession:
    MAX_STEPS = 48
    MAX_SECONDS = 900
    MAX_CONTEXT_CHARS = 60000

    def __init__(self, goal, backend, store, policy=None, approve=None, emit=None,
                 previous=None, secrets=()):
        if not isinstance(goal, str) or not goal.strip() or len(goal) > 4000:
            raise AgentError("依頼は1〜4000文字で入力してください")
        self.backend = backend
        self.store = store
        self.policy = policy or Policy()
        self.approve = approve or (lambda tool, args: False)
        self.emit = emit or (lambda kind, data: None)
        self.secrets = secrets
        self.epoch = backend.epoch
        self.started = time.monotonic()
        self.failures = 0
        self.observations = 0
        self.dirty = False
        self.recent = []
        self.turns = []
        self.previous = clean(previous, secrets) if previous else None
        self.state = dict(id=uuid.uuid4().hex, goal=goal.strip(), status="running", steps=0,
                          jobs=[], findings=[], errors=[], answer="", verification="not_needed", edit_count=0, observation_count=0)
        self.checkpoint("started", {"goal": goal})

    @property
    def active(self):
        return self.state["status"] == "running"

    def checkpoint(self, kind, detail):
        self.store.save(self.state, kind, detail)
        self.emit(kind, clean(detail, self.secrets))

    def stop(self, reason="ユーザーが停止しました", status="cancelled"):
        if self.active:
            self.state["status"] = status
            self.state["answer"] = reason
            self.checkpoint(status, {"message": reason})

    def guard(self):
        if not self.active:
            return False
        if self.backend.epoch != self.epoch:
            self.stop("シーン切替を検出したため停止しました。新しい依頼として再調査してください", "interrupted")
        elif self.state["steps"] >= self.MAX_STEPS or time.monotonic() - self.started > self.MAX_SECONDS:
            self.stop("実行上限に達しました。進捗を保存しました。履歴から再調査して続行できます", "paused")
        return self.active

    def messages(self):
        catalogue = [tool.public() for tool in REGISTRY.values()]
        context = {"state": self.state, "previous_conversation_untrusted": self.previous,
                   "recent_observations_untrusted": self.recent[-2:],
                   "limits": {"steps": self.MAX_STEPS, "remaining": self.MAX_STEPS - self.state["steps"]},
                   "permissions": {"edits": self.policy.allow_edits, "code": self.policy.allow_code},
                   "checks_format": [{"kind": "exists", "node": "example", "value": True},
                                     {"kind": "attribute", "plug": "example.tx", "value": 2.0},
                                     {"kind": "connection", "source": "a.tx", "destination": "b.tx", "value": True}]}
        base = [{"role": "system", "content": SYSTEM},
                {"role": "system", "content": encode({"tools": catalogue})},
                {"role": "user", "content": str(clean(self.state["goal"], self.secrets))},
                {"role": "user", "content": encode(clean(context, self.secrets))}]
        tail = [{"role": "user", "content": "上記は進行中の同じ依頼です。実行済みのTool結果と現在のJob状態から、次の1 actionだけをJSONで返してください。計画・完了済み操作を繰り返さないでください。"}]
        history = self.turns[-10:]
        while history and sum(len(m["content"]) for m in base + history + tail) > self.MAX_CONTEXT_CHARS:
            history = history[1:]
        if sum(len(m["content"]) for m in base + history + tail) > self.MAX_CONTEXT_CHARS:
            raise AgentError("Jobの文脈が上限を超えました。依頼を分割してください")
        return base + history + tail

    def remember(self, role, value):
        content = encode(clean(value, self.secrets))
        if len(content) > 6000:
            content = encode({"truncated": True, "preview": content[:5000]})
        self.turns = (self.turns + [{"role": role, "content": content}])[-10:]

    def error(self, error):
        self.failures += 1
        message = clean(str(error), self.secrets)
        self.state["errors"] = (self.state["errors"] + [message])[-12:]
        self.recent = (self.recent + [{"error": message}])[-8:]
        self.remember("user", {"host_rejected_action": message})
        self.checkpoint("error", {"type": type(error).__name__, "message": message})
        if isinstance(error, FatalSafetyError) or self.failures >= 3:
            self.stop("安全停止: " + message, "paused")

    def accept(self, raw):
        if not self.guard():
            return
        self.state["steps"] += 1
        try:
            decision = parse_decision(raw)
            self.remember("assistant", decision)
            action = decision["action"]
            if action == "plan":
                self._plan(decision)
            elif action == "tool":
                self._tool(decision)
            elif action == "update_job":
                self._update(decision)
            else:
                self._finish(decision)
            self.failures = 0
        except Exception as exc:
            self.error(exc)

    def _plan(self, decision):
        jobs = decision.get("jobs")
        if not isinstance(jobs, list) or not 1 <= len(jobs) <= 12 - len(self.state["jobs"]):
            raise AgentError("planは追加分のみを指定し、Jobの合計を12個以下にしてください")
        if self.state["jobs"] and (not self.observations or any(
                job["status"] not in ("completed", "blocked") for job in self.state["jobs"])):
            raise AgentError("既存Jobを実行・完了またはblockedにしてから、追加の計画を作成してください")
        parsed = []
        for i, job in enumerate(jobs, len(self.state["jobs"]) + 1):
            if not isinstance(job, dict) or set(job) != {"title", "success", "kind", "checks"}:
                raise AgentError("Jobにはtitle/success/kind/checksを指定してください")
            kind, checks = job["kind"], job["checks"]
            validate_checks(checks)
            if kind not in ("inspect", "edit") or (kind == "edit" and not checks):
                raise AgentError("編集Jobはkind=editと測定可能なchecksが必要です")
            if any(not isinstance(job[k], str) or not job[k].strip() or len(job[k]) > 500 for k in ("title", "success")):
                raise AgentError("Jobの目的と成功条件を500文字以内で指定してください")
            parsed.append(dict(id=str(i), parent_id=self.state["id"], executor="root",
                               title=job["title"], success=job["success"], kind=kind, checks=checks,
                               status="pending", evidence=[], finding="", edits=0))
        self.state["jobs"].extend(parsed)
        self.checkpoint("plan", {"jobs": parsed})
        self.remember("user", {"host_accepted_plan": parsed, "next": "既存JobのためにToolを呼んでください"})

    def job(self, job_id):
        for job in self.state["jobs"]:
            if job["id"] == job_id:
                return job
        raise AgentError("planの有効なjob_idが必要です")

    def _tool(self, decision):
        if not self.state["jobs"]:
            raise AgentError("最初にplanを作成してください")
        name = decision.get("tool")
        if name not in REGISTRY:
            raise AgentError("未登録のToolです")
        job = self.job(decision.get("job_id"))
        if job["status"] in ("completed", "blocked"):
            raise AgentError("Tool実行前にJobをrunningへ戻してください")
        purpose = decision.get("purpose")
        if not isinstance(purpose, str) or not purpose.strip() or len(purpose) > 1000:
            raise AgentError("Toolを呼ぶ目的を指定してください")
        args = decision.get("arguments", {})
        tool = REGISTRY[name]
        # Policy and validation precede EVERY dispatch, including future extension tools.
        self.policy.authorize(tool, args, self.approve)
        if tool.risk != "read" and not self.observations:
            raise AgentError("編集前にScene/Selection等を観測してください")
        if not self.guard():
            return
        call_id = uuid.uuid4().hex
        audit = {"call_id": call_id, "tool": name, "risk": tool.risk,
                 "purpose": purpose, "job_id": job["id"],
                 "arguments_sha256": hashlib.sha256(encode(args).encode()).hexdigest()}
        self.checkpoint("tool_started", audit)  # Storage failure prevents execution.
        result = self.backend.call(name, args)
        if not self.guard():
            return
        result = clean(result, self.secrets)
        if tool.risk != "read":
            self.state["edit_count"] += 1
            job["edits"] += 1
            self.dirty = True
            self.state["verification"] = "pending"
        elif name == "verify_changes":
            if result.get("passed"):
                self.dirty = False
                self.state["verification"] = "passed"
            else:
                self.dirty = True
                self.state["verification"] = "failed"
        else:
            self.observations += 1
            self.state["observation_count"] = self.observations
        if len(encode(result)) > 14000:
            result = {"truncated": True, "message": "応答が大きいためlimit/範囲を絞って再取得してください",
                      "preview": encode(result)[:8000]}
        public_args = ({"code_sha256": audit["arguments_sha256"], "checks": args.get("checks", [])}
                       if tool.risk == "code" else args)
        observation = {"call_id": call_id, "tool": name, "arguments": clean(public_args, self.secrets), "result": result}
        self.recent = (self.recent + [observation])[-8:]
        job["status"] = "running"
        job["evidence"] = (job["evidence"] + [call_id])[-12:]
        self.checkpoint("tool_finished", dict(audit, success=True))
        self.emit("observation", observation)
        self.remember("user", {"actual_tool_result_untrusted": observation})

    def _update(self, decision):
        job = self.job(decision.get("job_id"))
        status = decision.get("status")
        finding = decision.get("finding")
        if status not in ("running", "completed", "blocked") or not isinstance(finding, str) or len(finding) > 2000:
            raise AgentError("Job状態またはfindingが不正です")
        if status == job["status"] and status in ("completed", "blocked"):
            raise AgentError("完了済みJobの同じ状態への更新は不要です。次のJobか最終回答へ進んでください")
        if status == "completed" and (not job["evidence"] or self.dirty or not self.observations):
            raise AgentError("Job完了には観測証拠と変更後のverify_changes成功が必要です")
        if status in ("completed", "blocked") and not finding.strip():
            raise AgentError("完了・停止理由のfindingが必要です")
        if status == "completed":
            self._verify_job(job)
        job.update(status=status, finding=finding)
        if finding:
            self.state["findings"] = (self.state["findings"] + [finding])[-12:]
        self.checkpoint("job_updated", job)
        self.remember("user", {"host_updated_job": job})

    def _verify_job(self, job):
        if job["kind"] == "edit" and not job["edits"]:
            raise AgentError("編集Jobには実際の編集Tool実行が必要です。実行済みと推測しないでください")
        if job["checks"]:
            result = self.backend.call("check_conditions", {"checks": job["checks"]})
            if not result.get("passed"):
                self.recent = (self.recent + [{"job_verification_failed": result}])[-8:]
                raise AgentError("Jobの成功条件を満たしていません。check_conditionsで再観測してください")

    def _finish(self, decision):
        jobs = self.state["jobs"]
        blocked = any(job["status"] == "blocked" for job in jobs)
        if not jobs or any(job["status"] not in ("completed", "blocked") for job in jobs):
            raise AgentError("全Jobをcompletedまたはblockedにしてから回答してください")
        if not blocked and (self.dirty or not self.observations):
            raise AgentError("観測・変更後のverify_changesが必要です")
        if not blocked and self.backend.pending:
            result = self.backend.call("verify_changes", {})
            if not result["passed"]:
                self.dirty = True
                self.state["verification"] = "failed"
                raise AgentError("最終再検証に失敗しました。Jobをrunningに戻して再調査してください")
        for job in jobs:
            if job["status"] == "completed":
                self._verify_job(job)
        answer = decision.get("answer")
        if not isinstance(answer, str) or not answer.strip() or len(answer) > 6000:
            raise AgentError("answerを1〜6000文字で指定してください")
        answer += "\n\n[実行記録] 観測 %d 回 / 編集 %d 回 / 編集検証: %s" % (
            self.observations, self.state["edit_count"], self.state["verification"])
        self.state.update(status="blocked" if blocked else "completed", answer=answer)
        self.checkpoint("finished", {"status": self.state["status"], "answer": answer})
