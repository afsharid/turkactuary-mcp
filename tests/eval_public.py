"""Açık 22 araçlı MCP değerlendirme takımı (çevrimdışı altın çağrı doğrulaması + canlı OpenAI/vLLM MCP istemci ölçümü).

Çevrimdışı birim testi:
    python3 -m unittest tests/eval_public.py -v

Canlı model + gerçek MCP stdio sunucusu değerlendirmesi (ör. Brev GPU / LM Studio):
    python3 tests/eval_public.py --base-url http://127.0.0.1:8000/v1 --model Qwen/Qwen3-8B --output report.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from actuaryllm.storage import read_jsonl  # noqa: E402
from actuaryllm_mcp.schemas import OUTPUT_SCHEMAS  # noqa: E402
from actuaryllm_mcp.server import Server  # noqa: E402


def _normalize_num(val: str, *, allow_percent: bool = False) -> list[str]:
    """Türkçe/İngilizce ondalık ve standart yuvarlama (2/3/4 basamak) adayları üretir."""
    from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

    def add_forms(s: str, acc: set[str]) -> None:
        acc.add(s)
        if "." in s:
            acc.add(s.replace(".", ","))
            stripped = s.rstrip("0").rstrip(".")
            if stripped and stripped != "-":
                acc.add(stripped)
                acc.add(stripped.replace(".", ","))

    variants: set[str] = set()
    add_forms(val, variants)
    try:
        d = Decimal(val)
        if d.is_finite():
            for places in ("0.01", "0.001", "0.0001"):
                q = str(d.quantize(Decimal(places), rounding=ROUND_HALF_UP))
                add_forms(q, variants)
            if allow_percent and Decimal("0") < abs(d) < Decimal("5"):
                pct = d * Decimal("100")
                add_forms(str(pct.normalize()), variants)
                add_forms(str(pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)), variants)
    except InvalidOperation:
        pass
    return sorted(variants, key=len, reverse=True)


def expected_markers(tool_name: str, result: dict[str, Any], check_field: str) -> list[str]:
    value = result.get(check_field)
    ratio_field = check_field in {"loss_ratio", "combined_ratio", "expense_ratio"}
    if isinstance(value, str):
        if tool_name == "madde_getir":
            return [result["madde"]]
        return _normalize_num(value, allow_percent=ratio_field)
    if isinstance(value, int):
        return [str(value)]
    if isinstance(value, list) and value:
        first = value[0]
        if isinstance(first, dict):
            if "id" in first:
                return [str(h["id"]) for h in value[:3] if "id" in h]
            if "aylik_net" in first:
                return _normalize_num(str(first["aylik_net"]))
    return []


class StdioMcpClient:
    def __init__(self, env_extra: dict[str, str] | None = None):
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "ACTUARYLLM_SEARCH": "v2", **(env_extra or {})}
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "actuaryllm_mcp"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env=env, cwd=ROOT,
        )
        self._id = 0

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._id += 1
        msg: dict[str, Any] = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            msg["params"] = params
        assert self.proc.stdin and self.proc.stdout
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            err = self.proc.stderr.read() if self.proc.stderr else ""
            raise RuntimeError(f"MCP sunucusu kapandı: {err}")
        return json.loads(line)

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.wait(timeout=15)
        if self.proc.stdout:
            self.proc.stdout.close()
        if self.proc.stderr:
            self.proc.stderr.close()


def run_live_eval(base_url: str, model: str, *, max_turns: int = 4, temperature: float = 0.0,
                  limit_cases: int | None = None) -> dict[str, Any]:
    cases = list(read_jsonl(ROOT / "tests/fixtures/mcp_public_eval.jsonl"))
    if limit_cases:
        cases = cases[:limit_cases]
    server_direct = Server(ROOT)
    mcp = StdioMcpClient()
    try:
        mcp.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
        tools_res = mcp.request("tools/list")["result"]["tools"]
        prompt_res = mcp.request("prompts/get", {"name": "turkactuary"})["result"]["messages"][0]["content"]["text"]
        oa_tools = [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t["description"],
                    "parameters": t["inputSchema"],
                },
            }
            for t in tools_res
        ]

        results = []
        t0 = time.time()
        for case in cases:
            golden_out = None
            for g in case["golden_calls"]:
                golden_out = server_direct.call(g["name"], g["arguments"])
            assert isinstance(golden_out, dict)
            markers = expected_markers(case["golden_calls"][-1]["name"], golden_out, case["check_field"])

            messages: list[dict[str, Any]] = [
                {"role": "system", "content": prompt_res + "\n/no_think"},
                {"role": "user", "content": case["question"]},
            ]
            called_tools: list[str] = []
            tool_errors = 0
            valid_calls = 0
            final_text = ""
            api_error = None

            for _ in range(max_turns):
                body = json.dumps({
                    "model": model,
                    "messages": messages,
                    "tools": oa_tools,
                    "tool_choice": "auto",
                    "temperature": temperature,
                    "max_tokens": 1024,
                }).encode("utf-8")
                req = urllib.request.Request(
                    base_url.rstrip("/") + "/chat/completions",
                    data=body,
                    headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=180) as resp:
                        payload = json.loads(resp.read().decode("utf-8"))
                except Exception as exc:
                    api_error = str(exc)
                    break
                choice = payload["choices"][0]["message"]
                content = re.sub(r"(?s)<think>.*?</think>", "", choice.get("content") or "").strip()
                tcalls = choice.get("tool_calls") or []
                if not tcalls:
                    final_text = content
                    break
                messages.append({
                    "role": "assistant",
                    "content": choice.get("content") or "",
                    "tool_calls": tcalls,
                })
                for tc in tcalls:
                    fn = tc.get("function") or {}
                    tname = str(fn.get("name") or "")
                    called_tools.append(tname)
                    try:
                        targs = json.loads(fn.get("arguments") or "{}")
                        if not isinstance(targs, dict):
                            targs = {}
                    except ValueError:
                        targs = {"__parse_error__": True}
                    mcp_res = mcp.request("tools/call", {"name": tname, "arguments": targs}).get("result") or {}
                    is_err = bool(mcp_res.get("isError"))
                    if is_err:
                        tool_errors += 1
                    else:
                        valid_calls += 1
                    txt = ((mcp_res.get("content") or [{}])[0]).get("text") or "{}"
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.get("id") or "call_1",
                        "name": tname,
                        "content": txt,
                    })
            else:
                # Son turda araçsız nihai yanıt al
                body = json.dumps({
                    "model": model, "messages": messages, "temperature": temperature, "max_tokens": 1024,
                }).encode("utf-8")
                req = urllib.request.Request(
                    base_url.rstrip("/") + "/chat/completions",
                    data=body,
                    headers={"Content-Type": "application/json", "Authorization": "Bearer local"},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=180) as resp:
                        payload = json.loads(resp.read().decode("utf-8"))
                    final_text = re.sub(r"(?s)<think>.*?</think>", "", payload["choices"][0]["message"].get("content") or "").strip()
                except Exception as exc:
                    api_error = str(exc)

            expected_set = set(case["expected_tools"])
            tool_selected = expected_set <= set(called_tools)
            first_try_valid = tool_selected and tool_errors == 0 and valid_calls >= len(expected_set)
            schema_valid = tool_selected and valid_calls >= len(expected_set)
            # Binlik ayıracı noktalarını/virgüllerini/boşluklarını temizleyerek ve büyük-küçük harf duyarsız kontrol et
            compact_tr = re.sub(r"(?<=\d)[.\s](?=\d{3}(?!\d))", "", final_text)
            compact_en = re.sub(r"(?<=\d)[,\s](?=\d{3}(?!\d))", "", final_text)
            ft_low = final_text.casefold()
            tr_low = compact_tr.casefold()
            en_low = compact_en.casefold()
            marker_hit = (not markers) or any(
                m.casefold() in ft_low or m.casefold() in tr_low or m.casefold() in en_low
                for m in markers
            )
            answer_accurate = schema_valid and marker_hit and api_error is None
            results.append({
                "id": case["id"],
                "expected_tools": case["expected_tools"],
                "called_tools": called_tools,
                "tool_errors": tool_errors,
                "valid_calls": valid_calls,
                "tool_selected": tool_selected,
                "first_try_valid": first_try_valid,
                "schema_valid": schema_valid,
                "marker_hit": marker_hit,
                "answer_accurate": answer_accurate,
                "expected_markers": markers[:3],
                "api_error": api_error,
                "final_excerpt": final_text[:300],
            })

        n = len(results) or 1
        summary = {
            "model": model,
            "cases": len(results),
            "elapsed_sec": round(time.time() - t0, 2),
            "tool_selection_rate": round(sum(r["tool_selected"] for r in results) / n, 4),
            "first_try_schema_rate": round(sum(r["first_try_valid"] for r in results) / n, 4),
            "schema_valid_rate": round(sum(r["schema_valid"] for r in results) / n, 4),
            "end_to_end_accuracy": round(sum(r["answer_accurate"] for r in results) / n, 4),
            "total_tool_errors": sum(r["tool_errors"] for r in results),
        }
        return {"summary": summary, "results": results}
    finally:
        mcp.close()


class PublicEvalSuiteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = list(read_jsonl(ROOT / "tests/fixtures/mcp_public_eval.jsonl"))
        cls.server = Server(ROOT)

    def test_covers_all_22_tools_at_least_twice(self):
        self.assertEqual(len(self.cases), 44)
        all_names = {t["name"] for t in self.server.tools()}
        self.assertEqual(len(all_names), 22)
        counts = {name: 0 for name in all_names}
        for c in self.cases:
            for g in c["golden_calls"]:
                counts[g["name"]] += 1
        for name, cnt in counts.items():
            self.assertGreaterEqual(cnt, 2, f"{name} en az 2 vakada sınanmalı (var: {cnt})")

    def test_no_overlap_with_private_evaluation_sets(self):
        priv_dir = ROOT / "data/evaluation"
        if not priv_dir.is_dir():
            self.skipTest("yalnız özel depoda (açık kopyada data/evaluation yok)")

        def ngrams(text: str, k: int = 8) -> set[tuple[str, ...]]:
            words = re.findall(r"\w+", text.lower())
            return {tuple(words[i:i + k]) for i in range(max(0, len(words) - k + 1))}

        priv_grams: set[tuple[str, ...]] = set()
        for p in sorted(priv_dir.glob("*.jsonl")):
            for row in read_jsonl(p):
                q = str(row.get("question") or row.get("prompt") or "")
                priv_grams |= ngrams(q, 8)
        for c in self.cases:
            cg = ngrams(c["question"], 8)
            if cg:
                overlap = len(cg & priv_grams) / len(cg)
                self.assertLess(overlap, 0.25, f"{c['id']} özel eval ile örtüşüyor: {overlap:.2f}")

    def test_all_golden_calls_execute_and_match_output_schemas(self):
        mcp = StdioMcpClient()
        try:
            mcp.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
            for c in self.cases:
                for g in c["golden_calls"]:
                    with self.subTest(case=c["id"], tool=g["name"]):
                        res = mcp.request("tools/call", {"name": g["name"], "arguments": g["arguments"]})["result"]
                        self.assertFalse(res.get("isError"), f"{c['id']} ({g['name']}): {res}")
                        self.assertIn("structuredContent", res)
                        self.assertIn(g["name"], OUTPUT_SCHEMAS)
                        sc = res["structuredContent"]
                        self.assertIn(c["check_field"], sc) if g == c["golden_calls"][-1] else None
        finally:
            mcp.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", help="OpenAI uyumlu sunucu (ör. http://127.0.0.1:8000/v1)")
    ap.add_argument("--model", help="Sunulan model kimliği")
    ap.add_argument("--output", help="JSON rapor çıktı yolu")
    ap.add_argument("--max-turns", type=int, default=4)
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args(argv)
    if not args.base_url or not args.model:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(PublicEvalSuiteTest)
        res = unittest.TextTestRunner(verbosity=2).run(suite)
        return 0 if res.wasSuccessful() else 1
    report = run_live_eval(args.base_url, args.model, max_turns=args.max_turns, limit_cases=args.limit)
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
