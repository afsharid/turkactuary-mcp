"""actuaryllm_mcp: stdio JSON-RPC üzerinden el sıkışma, araç listesi, arama ve hesap (ağsız)."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from actuaryllm.storage import InputError  # noqa: E402


def session(*messages, env_extra=None, delay=0.0):
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "ACTUARYLLM_SEARCH": "v2", **(env_extra or {})}
    if delay:  # ısınma iş parçacığı bitsin diye ilk mesajdan sonra bekle
        proc = subprocess.Popen([sys.executable, "-m", "actuaryllm_mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, env=env, cwd=ROOT)
        proc.stdin.write(json.dumps(messages[0]) + "\n"); proc.stdin.flush()
        time.sleep(delay)
        rest = "\n".join(json.dumps(m) for m in messages[1:]) + "\n"
        stdout, stderr = proc.communicate(rest, timeout=120)
        assert proc.returncode == 0, stderr
        return {r["id"]: r for r in (json.loads(l) for l in stdout.splitlines())}
    stdin = "\n".join(json.dumps(m) for m in messages) + "\n"
    out = subprocess.run([sys.executable, "-m", "actuaryllm_mcp"], input=stdin, capture_output=True, text=True, env=env,
                         timeout=120, cwd=ROOT)
    assert out.returncode == 0, out.stderr
    return {r["id"]: r for r in (json.loads(l) for l in out.stdout.splitlines())}


class McpServerTest(unittest.TestCase):
    def test_handshake_list_search_calculate(self):
        r = session(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "mevzuat_ara", "arguments": {"sorgu": "zorunlu deprem sigortası", "adet": 3}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "chain_ladder", "arguments": {"triangle": [["80", "100"], ["120"]], "basis": "paid"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "present_value", "arguments": {"cashflows": [{"period": 1, "amount": "110"}], "rate": "0.10"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "prompts/get", "params": {"name": "turkactuary"}},
        )
        self.assertEqual(r[1]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(len(r), 6)  # bildirime cevap yok
        names = {t["name"] for t in r[2]["result"]["tools"]}
        self.assertTrue({"mevzuat_ara", "belge_getir", "madde_getir", "chain_ladder", "bornhuetter_ferguson", "poisson_glm",
                         "odeme_guncelle", "police_teminat_limiti"} <= names)
        self.assertEqual(len(names), 22)
        hits = json.loads(r[3]["result"]["content"][0]["text"])["parcalar"]
        self.assertEqual(len(hits), 3)
        self.assertTrue(all(h["id"] and h["excerpt"] for h in hits))
        self.assertEqual(json.loads(r[4]["result"]["content"][0]["text"])["total_reserve"], "30")
        self.assertEqual(json.loads(r[5]["result"]["content"][0]["text"])["present_value"], "100")
        self.assertIn("uzman veya yetkili kurum yerine geçmez", r[6]["result"]["messages"][0]["content"]["text"])

    def test_errors_are_reported_not_crashing(self):
        r = session(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "exec", "arguments": {"code": "x"}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "belge_getir", "arguments": {"kimlik": "yok"}}},
            {"jsonrpc": "2.0", "id": 3, "method": "bilinmeyen"},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "present_value", "arguments": {"cashflows": [], "rate": "NaN"}}},
        )
        self.assertTrue(r[1]["result"]["isError"])
        self.assertTrue(r[2]["result"]["isError"])
        self.assertEqual(r[3]["error"]["code"], -32601)
        self.assertTrue(r[4]["result"]["isError"])

    def test_get_document_by_id(self):
        r = session({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "belge_getir", "arguments": {"kimlik": "edu_risk_pool"}}})
        doc = json.loads(r[1]["result"]["content"][0]["text"])
        self.assertEqual(doc["id"], "edu_risk_pool")
        self.assertIn("sentetik", doc["excerpt"])


class ArticleLabelTest(unittest.TestCase):
    """Her resmî parçada kapsanan madde numarası (küçük modeller atıfta madde uydurmasın; 2026-11-18)."""

    def test_article_map_covers_all_official_chunks(self):
        sys.path.insert(0, str(ROOT / "src"))
        from actuaryllm.retrieval import load_corpus
        from actuaryllm_mcp.server import article_map
        docs = load_corpus(ROOT).documents
        m = article_map(docs)
        self.assertEqual(m["mevzuat-5684_consolidated:25"], ["Madde 23"])  # önceki parçada başlayan madde taşınır
        self.assertEqual(m["mevzuat-5684_consolidated:24"], ["Madde 22", "Madde 23"])
        self.assertIn("Genel Şartlar A.3", m["mevzuat-teb_14982:1"])  # genel şartlarda bölüm numarası
        self.assertIn("Geçici Madde 1", m["mevzuat-teb_20752:17"])  # "GEÇİCİ\n\nMADDE 1" ve doğru Türkçe yazım
        self.assertEqual([d.cite_id for d in docs if d.kind == "official" and not m.get(d.cite_id)], [])
        self.assertNotIn("edu_risk_pool", m)

    def test_search_and_get_include_article_numbers(self):
        r = session(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "belge_getir", "arguments": {"kimlik": "mevzuat-5684_consolidated:25"}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "mevzuat_ara", "arguments": {"sorgu": "sigorta acentelerinin levhaya kaydı", "adet": 3}}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "belge_getir", "arguments": {"kimlik": "edu_risk_pool"}}},
        )
        doc = json.loads(r[1]["result"]["content"][0]["text"])
        self.assertEqual(doc["maddeler"], ["Madde 23"])
        self.assertTrue(doc["excerpt"].startswith("(Bu parça: Madde 23)\n"))
        hits = json.loads(r[2]["result"]["content"][0]["text"])["parcalar"]
        self.assertTrue(all(h["maddeler"] for h in hits if h["id"].startswith("mevzuat-")))
        self.assertNotIn("maddeler", json.loads(r[3]["result"]["content"][0]["text"]))


class FakeEmbeddings(BaseHTTPRequestHandler):
    """Metnin özetinden belirlenimli 8 boyutlu vektör döner (gerçek model değildir)."""
    calls = 0

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeEmbeddings.calls += 1
        data = [{"index": i, "embedding": [b / 255 for b in hashlib.sha256(t.encode()).digest()[:8]]}
                for i, t in enumerate(body["input"])]
        payload = json.dumps({"data": data}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class FlakyEmbeddings(FakeEmbeddings):
    """`server.failing` doğruysa HTTP 503 döner; değilse FakeEmbeddings gibi çalışır."""
    failing = False

    def do_POST(self):
        self.server.requests += 1
        if self.server.failing:
            self.rfile.read(int(self.headers["Content-Length"]))  # drain
            self.send_error(503)
            return
        super().do_POST()


def poll_search(env_extra, done, timeout=60):
    """Sunucuyu başlatır, `done(sonuç)` doğru olana kadar her saniye arar (ısınma zamanlamasına bağımlı olmamak için)."""
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), **env_extra}
    proc = subprocess.Popen([sys.executable, "-m", "actuaryllm_mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, env=env, cwd=ROOT)
    try:
        deadline, i, out = time.time() + timeout, 0, None
        while time.time() < deadline:
            i += 1
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {
                "name": "mevzuat_ara", "arguments": {"sorgu": "zorunlu deprem sigortası", "adet": 3}}}) + "\n")
            proc.stdin.flush()
            out = json.loads(json.loads(proc.stdout.readline())["result"]["content"][0]["text"])
            if done(out):
                break
            time.sleep(1)
        return out
    finally:
        proc.stdin.close()
        proc.wait(timeout=30)
        proc.stdout.close()
        proc.stderr.close()


class McpV5Test(unittest.TestCase):
    SEARCH = {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
              "params": {"name": "mevzuat_ara", "arguments": {"sorgu": "zorunlu deprem sigortası", "adet": 3}}}
    INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}

    def test_v5_with_local_embedding_server_and_cache(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeEmbeddings)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as cache:
                env = {"ACTUARYLLM_SEARCH": "auto", "ACTUARYLLM_CACHE": cache, "ACTUARYLLM_EMBED_MODEL": "fake-embed",
                       "ACTUARYLLM_EMBED_URL": f"http://127.0.0.1:{server.server_port}/v1"}
                # auto: hazır vektörlerle uyumsuz model (ya da hazır vektör yok) → tam hesap yok, v2 ve nedeni
                before = FakeEmbeddings.calls
                out = poll_search(env, lambda o: o["v5_durumu"].startswith("kapalı"))
                self.assertEqual(out["profil"], "v2")
                self.assertIn("ACTUARYLLM_SEARCH=v5", out["v5_durumu"])
                self.assertLessEqual(FakeEmbeddings.calls - before, 1)  # yalnız 3 parçalık uyum yoklaması
                self.assertEqual(list(Path(cache).glob("vectors-*.json")), [])
                # v5 açıkça istenince bütün parçalar hesaplanır ve önbelleğe yazılır
                out = poll_search({**env, "ACTUARYLLM_SEARCH": "v5"}, lambda o: o.get("profil") == "v5")
                self.assertEqual(out["profil"], "v5", out)
                self.assertEqual(len(out["parcalar"]), 3)
                self.assertEqual(len(list(Path(cache).glob("vectors-*.json"))), 1)
                before = FakeEmbeddings.calls
                out = poll_search(env, lambda o: o["profil"] == "v5")  # auto önbelleği kullanır, yeniden hesaplamaz
                self.assertEqual(out["profil"], "v5")
                self.assertLessEqual(FakeEmbeddings.calls - before, 3)  # yalnız sorgu vektörleri (yoklama sayısı kadar)
        finally:
            server.shutdown()
            server.server_close()

    def test_auto_falls_back_to_v2_without_embedding_server(self):
        with tempfile.TemporaryDirectory() as cache:
            env = {"ACTUARYLLM_SEARCH": "auto", "ACTUARYLLM_CACHE": cache, "ACTUARYLLM_EMBED_URL": "http://127.0.0.1:9/v1"}
            out = poll_search(env, lambda o: "kullanılamıyor" in o["v5_durumu"])
            self.assertEqual(out["profil"], "v2")
            self.assertIn("kullanılamıyor", out["v5_durumu"])

    def test_ready_auto_retries_bm25_on_embedding_error(self):
        # Hazır v5 vektörleriyle auto; embedding hatasında v2'ye düşer, sonra v5 geri döner.
        from unittest.mock import patch
        from actuaryllm_mcp.server import Server
        server = ThreadingHTTPServer(("127.0.0.1", 0), FlakyEmbeddings)
        server.failing = False
        server.requests = 0
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as cache:
                embed_url = f"http://127.0.0.1:{server.server_port}/v1"
                env = {"ACTUARYLLM_CACHE": cache, "ACTUARYLLM_EMBED_URL": embed_url, "ACTUARYLLM_EMBED_MODEL": "fake-embed"}
                with patch.dict(os.environ, {**env, "ACTUARYLLM_SEARCH": "v5"}, clear=False):
                    explicit = Server(ROOT)
                    explicit._warm()
                    self.assertIsNotNone(explicit._store)
                with patch.dict(os.environ, {**env, "ACTUARYLLM_SEARCH": "auto"}, clear=False):
                    auto = Server(ROOT)
                    auto._index = explicit.index  # korpusu yeniden yükleme
                    auto._warm()
                    self.assertIsNotNone(auto._store)
                    args = {"sorgu": "zorunlu deprem sigortası", "adet": 3, "tarih": "2026-11-26"}
                    # Her ikisi de hazır v5 ile çalışır.
                    v5_out = auto.call("mevzuat_ara", args)
                    self.assertEqual(v5_out["profil"], "v5")
                    # Hizmeti boz; auto v2'ye düşer ve aynı BM25 sonucunu döner.
                    server.failing = True
                    server.requests = 0
                    fail_out = auto.call("mevzuat_ara", args)
                    self.assertEqual(fail_out["profil"], "v2")
                    self.assertIn("embedding hatası", fail_out["v5_durumu"])
                    self.assertIn("503", fail_out["v5_durumu"])
                    self.assertGreater(server.requests, 0)  # failing 503 counted
                    # Aynı sorgu ve tarihte doğrudan v2 ile karşılaştır.
                with patch.dict(os.environ, {**env, "ACTUARYLLM_SEARCH": "v2"}, clear=False):
                    v2_only = Server(ROOT)
                    v2_only._index = explicit.index
                    v2_out = v2_only.call("mevzuat_ara", args)
                    self.assertEqual([h["id"] for h in fail_out["parcalar"]], [h["id"] for h in v2_out["parcalar"]])
                # Açık v5 aynı hatada InputError verir (auto'ya düşmez).
                with patch.dict(os.environ, {**env, "ACTUARYLLM_SEARCH": "v5"}, clear=False):
                    with self.assertRaises(InputError):
                        explicit.call("mevzuat_ara", args)
                # Boş sorgu: sorgu hatası, uç nokta POST sayısı artmaz.
                with patch.dict(os.environ, {**env, "ACTUARYLLM_SEARCH": "auto"}, clear=False):
                    server.requests = 0
                    with self.assertRaisesRegex(InputError, "Arama sorgusu"):
                        auto.call("mevzuat_ara", {"sorgu": "  ", "adet": 3, "tarih": "2026-11-26"})
                    self.assertEqual(server.requests, 0)
                    # Hizmeti aç; auto tekrar v5 döner.
                    server.failing = False
                    ok_out = auto.call("mevzuat_ara", args)
                    self.assertEqual(ok_out["profil"], "v5")
        finally:
            server.shutdown()
            server.server_close()


class SurfaceTest(unittest.TestCase):
    def test_all_tools_are_annotated_read_only(self):
        r = session({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools = r[1]["result"]["tools"]
        self.assertEqual(len(tools), 22)
        for t in tools:
            self.assertEqual(t["annotations"], {"readOnlyHint": True, "destructiveHint": False,
                                                "idempotentHint": True, "openWorldHint": False}, t["name"])

    def test_asgari_ucret_tool_feeds_compensation(self):
        call = lambda i, name, args: {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": args}}
        r = session(call(1, "asgari_ucret", {"baslangic": "2024-01-01", "bitis": "2026-01-01"}))
        out = json.loads(r[1]["result"]["content"][0]["text"])
        self.assertEqual([p["aylik_net"] for p in out["gelir_donemleri"]], ["17002.12", "22104.67"])
        # Dönen liste aylik_brut içerir; ikinci hesapta aynı liste (mutasyonsuz) beslenir.
        periods = out["gelir_donemleri"]
        self.assertTrue(all("aylik_brut" in p for p in periods))
        # Mevcut geçerli fixture'lardan hesap_tarihi ve gelir_donemleri beslenir; parasal yeniden hesap yok.
        is_args = {**_support_fixture("is_goremezlik"), "hesap_tarihi": "2026-01-01", "gelir_donemleri": periods}
        r = session(call(2, "is_goremezlik", is_args))
        self.assertFalse(r[2]["result"]["isError"], r[2]["result"]["content"][0]["text"][:300])
        # Destek: aynı dönemler bilinen dönem aralığından alıntı.
        sup_args = {**_support_fixture("destekten_yoksun_kalma"), "hesap_tarihi": "2026-01-01", "gelir_donemleri": periods}
        r = session(call(3, "destekten_yoksun_kalma", sup_args))
        self.assertFalse(r[3]["result"]["isError"], r[3]["result"]["content"][0]["text"][:300])

    def test_compensation_overflow_is_tool_error(self):
        # Bir gerçek Decimal taşma (son_aylik_net='1e50') ve bir tarih taşması; ardından ping (interleaved).
        call = lambda i, name, args: {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": args}}
        overflow_args = dict(cinsiyet="erkek", dogum_tarihi="1990-01-01", kaza_tarihi="2024-01-01",
                             hesap_tarihi="2026-01-01", surekli_maluliyet_orani="0.10", son_aylik_net="1e50",
                             pasif_aylik_net="1000",
                             gelir_donemleri=[{"baslangic": "2024-01-01", "bitis": "2026-01-01", "aylik_net": "2000"}])
        date_args = dict(cinsiyet="erkek", dogum_tarihi="9950-01-01", kaza_tarihi="9985-01-01",
                        hesap_tarihi="9986-01-01", surekli_maluliyet_orani="0.10", son_aylik_net="2000",
                        pasif_aylik_net="1000", aktif_donem_sonu_yasi=60, bakiye_omur_yil="2",
                        gelir_donemleri=[{"baslangic": "9985-01-01", "bitis": "9986-01-01", "aylik_net": "2000"}])
        r = session(call(1, "is_goremezlik", overflow_args),
                    {"jsonrpc": "2.0", "id": 3, "method": "ping"},
                    call(2, "is_goremezlik", date_args),
                    {"jsonrpc": "2.0", "id": 4, "method": "ping"})
        for i in (1, 2):
            self.assertTrue(r[i]["result"]["isError"], f"id {i}: isError olmalı")
            text = json.loads(r[i]["result"]["content"][0]["text"])["hata"]
            self.assertIn("aralığının dışında", text, f"id {i}: taşma iletisi beklenen, var: {text}")
        self.assertEqual(r[3], {"jsonrpc": "2.0", "id": 3, "result": {}})
        self.assertEqual(r[4], {"jsonrpc": "2.0", "id": 4, "result": {}})

    def test_no_annotations_for_2024_11_05_clients(self):
        r = session({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual(r[1]["result"]["protocolVersion"], "2024-11-05")
        self.assertFalse(any("annotations" in t for t in r[2]["result"]["tools"]))

    def test_seed_from_other_corpus_is_reported_not_crashing(self):
        import gzip
        sys.path.insert(0, str(ROOT / "src"))
        from actuaryllm_mcp.server import SEED_VECTORS, Server

        class Client:
            calls = 0

            def embed(self, texts):
                Client.calls += 1
                return [[1.0, 0.0] for _ in texts]
        s = Server(ROOT)
        docs = s.index.corpus.documents
        with tempfile.TemporaryDirectory() as tmp:
            seed = Path(tmp) / SEED_VECTORS
            seed.parent.mkdir(parents=True)
            seed.write_bytes(gzip.compress(json.dumps({"model": "m", "vectors": {"baska": [1.0, 0.0]}}).encode()))
            s.root = Path(tmp)
            vectors, note = s._seed(Client(), docs, "m")
        self.assertEqual((vectors, note), ({}, ": hazır vektörler bu korpusla eşleşmiyor"))
        self.assertEqual(Client.calls, 1)  # yalnız erişim yoklaması

    def test_turkish_case_folding_in_search(self):
        sys.path.insert(0, str(ROOT / "src"))
        from actuaryllm.retrieval import tokens
        self.assertEqual(tokens("İSTANBUL IĞDIR SİGORTA ısı"), ["istanbul", "ığdır", "sigorta", "ısı"])
        ask = lambda i, q: {"jsonrpc": "2.0", "id": i, "method": "tools/call",
                            "params": {"name": "mevzuat_ara", "arguments": {"sorgu": q, "adet": 3}}}
        r = session(ask(1, "zorunlu deprem sigortası"), ask(2, "ZORUNLU DEPREM SİGORTASI"))
        ids = [[h["id"] for h in json.loads(r[i]["result"]["content"][0]["text"])["parcalar"]] for i in (1, 2)]
        self.assertEqual(ids[0], ids[1])


def _public_pyproject() -> Path | None:
    """Açık paketin pyproject'i: özel depoda şablon, açık depoda kökteki dosya."""
    for p in (ROOT / "scripts/mcp_public_pyproject.toml", ROOT / "pyproject.toml"):
        if p.is_file() and 'name = "turkactuary-mcp"' in p.read_text(encoding="utf-8"):
            return p
    return None


def _public_readme() -> Path:
    p = ROOT / "scripts/mcp_public_README.md"
    return p if p.is_file() else ROOT / "README.md"


class PackagingTest(unittest.TestCase):
    """Kurulu tekerlek (wheel) düzeni: veri paket içinde, depo yok. Sürüm ve README sayıları tek kaynaktan."""

    @classmethod
    def setUpClass(cls):
        if str(ROOT / "src") not in sys.path:
            sys.path.insert(0, str(ROOT / "src"))

    def test_version_has_single_source(self):
        import re
        from actuaryllm_mcp import __version__
        from actuaryllm_mcp.server import SERVER_VERSION
        self.assertEqual(SERVER_VERSION, __version__)
        pyproject = _public_pyproject().read_text(encoding="utf-8")
        self.assertIn('dynamic = ["version"]', pyproject)
        self.assertIn('path = "src/actuaryllm_mcp/__init__.py"', pyproject)
        self.assertIsNone(re.search(r"(?m)^version\s*=", pyproject))

    def test_registry_metadata_matches_package(self):
        from actuaryllm_mcp import __version__
        path = next(p for p in (ROOT / "scripts/mcp_public_server.json", ROOT / "server.json") if p.is_file())
        server = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual({server["version"], *(p["version"] for p in server["packages"])}, {__version__})
        self.assertEqual([(p["registryType"], p["identifier"]) for p in server["packages"]], [("pypi", "turkactuary-mcp")])
        self.assertLessEqual(len(server["description"]), 100)  # MCP Registry sınırı
        self.assertIn(f"<!-- mcp-name: {server['name']} -->", _public_readme().read_text(encoding="utf-8"))

    def test_readme_counts_match_corpus_and_tools(self):
        from actuaryllm.retrieval import load_corpus
        from actuaryllm_mcp.server import ALL_TOOLS, COMPENSATION_TOOLS, Server
        n = len(load_corpus(ROOT, files=Server(ROOT).corpus_files()).documents)
        text = _public_readme().read_text(encoding="utf-8")
        self.assertIn(f"toplam {n} parça", text)
        self.assertIn(f"{n} chunks", text)
        self.assertIn(f"{len(ALL_TOOLS) + len(COMPENSATION_TOOLS)} araç, çağrı sınırı yok", text)

    def test_wage_coverage_matches_table(self):
        from actuaryllm_mcp.server import Server
        server = Server(ROOT)
        uri = "turkactuary://tablo/asgari_ucret"
        table = json.loads(server.read_resource(uri)["contents"][0]["text"])
        rows = table["rows"]
        years = f"{rows[0]['baslangic'][:4]}–{rows[-1]['bitis'][:4]}"
        tool = next(t for t in server.tools() if t["name"] == "asgari_ucret")
        resource = next(r for r in server.resources_list() if r["uri"] == uri)
        self.assertIn(years, table["name"])
        self.assertIn(years, tool["description"])
        self.assertIn(years, resource["name"])
        self.assertIn(years, _public_readme().read_text(encoding="utf-8"))

    def test_installed_wheel_layout_runs_search_and_compensation(self):
        import shutil
        import tomllib
        pyproject = _public_pyproject()
        if pyproject is None or pyproject.parent != ROOT:
            self.skipTest("yalnız açık depoda (özel depoda artifacts/ çok büyük; dışa aktarılan kopyada koşar)")
        conf = tomllib.loads(pyproject.read_text(encoding="utf-8"))["tool"]["hatch"]["build"]["targets"]["wheel"]
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site-packages"
            for pkg in conf["packages"]:  # hatchling: src/<paket> → <paket>
                shutil.copytree(ROOT / pkg, site / Path(pkg).name, ignore=shutil.ignore_patterns("__pycache__"))
            for src, dest in conf["force-include"].items():
                shutil.copytree(ROOT / src, site / dest)
            msgs = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "mevzuat_ara", "arguments": {"sorgu": "zorunlu deprem sigortası", "adet": 2}}},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "is_goremezlik", "arguments": dict(
                    cinsiyet="erkek", dogum_tarihi="1990-01-01", kaza_tarihi="2024-01-01", hesap_tarihi="2026-01-01",
                    surekli_maluliyet_orani="0.10", son_aylik_net="22000", pasif_aylik_net="22000",
                    gelir_donemleri=[{"baslangic": "2024-01-01", "bitis": "2026-01-01", "aylik_net": "20000"}])}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "destekten_yoksun_kalma", "arguments": dict(
                    destek_cinsiyet="erkek", destek_dogum_tarihi="1990-01-01", olum_tarihi="2024-01-01", hesap_tarihi="2025-01-01",
                    gelir_donemleri=[{"baslangic": "2024-01-01", "bitis": "2025-01-01", "aylik_net": "20000"}],
                    son_aylik_net="20000", pasif_donem_destegi=False,
                    hak_sahipleri=[{"etiket": "es", "tip": "es", "cinsiyet": "kadin", "dogum_tarihi": "1992-01-01"}])}},
            ]
            env = {k: v for k, v in os.environ.items() if k not in ("ACTUARYLLM_ROOT", "PYTHONPATH")}
            env.update(PYTHONPATH=str(site), ACTUARYLLM_SEARCH="v2", ACTUARYLLM_CACHE=str(Path(tmp) / "cache"))
            out = subprocess.run([sys.executable, "-m", "actuaryllm_mcp"], input="\n".join(map(json.dumps, msgs)) + "\n",
                                 capture_output=True, text=True, env=env, cwd=tmp, timeout=120)
            self.assertEqual(out.returncode, 0, out.stderr)
            r = {x["id"]: x for x in map(json.loads, out.stdout.splitlines())}
            for i in (2, 3, 4):
                self.assertFalse(r[i]["result"].get("isError"), r[i]["result"]["content"][0]["text"][:300])
            self.assertEqual(len(json.loads(r[2]["result"]["content"][0]["text"])["parcalar"]), 2)


def _raw_session(lines, *, env_extra=None, timeout=120):
    """Ham bayt stdin ile tek bir sunucu süreci çalıştırır; stdout/stderr bayt döner.

    `lines` öğeleri `bytes`, `str` ya da `dict` olabilir; dict'ler JSON olarak serileştirilir.
    Her öğe satır başına yazılır (\\n eklenir).
    """
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "ACTUARYLLM_SEARCH": "v2", **(env_extra or {})}

    def _to_bytes(l):
        if isinstance(l, (bytes, bytearray)):
            return l
        if isinstance(l, dict):
            return json.dumps(l, ensure_ascii=False).encode("utf-8")
        return str(l).encode("utf-8")

    payload = b"".join(_to_bytes(l) + b"\n" for l in lines)
    out = subprocess.run([sys.executable, "-m", "actuaryllm_mcp"], input=payload,
                         capture_output=True, env=env, cwd=ROOT, timeout=timeout)
    return out.returncode, out.stdout, out.stderr


def _ping(i):
    return {"jsonrpc": "2.0", "id": i, "method": "ping"}


class ProtocolBoundaryTest(unittest.TestCase):
    """P0A: stdio sınırı — zarf, kimlik, yöntem, params ve arguments türleri; satır başına hata yalıtımı."""

    def _two_replies(self, stdout):
        lines = [l for l in stdout.splitlines() if l.strip()]
        self.assertEqual(len(lines), 2, f"beklenen 2 yanıt satırı, var: {lines!r}")
        return [json.loads(l) for l in lines]

    def test_invalid_envelope_pairs(self):
        """Her geçersiz zarf, ardından geçerli ping; doğru kod + ping yanıt + satır başına yalıtım."""
        cases = [
            ('{"jsonrpc": "2.0", "id": 1, "method":', -32700, None),  # bozuk JSON
            ('{"jsonrpc": "2.0", "id": 1, "method": "ping", "id": 2}', -32700, None),  # yinelenen anahtar
            (b'{"jsonrpc": "2.0", "id": 1, "method": "ping"}\xff\xfe', -32700, None),  # geçersiz UTF-8
            ('[1, 2, 3]', -32600, None),  # nesne değil
            ('{"jsonrpc": "1.0", "id": 1, "method": "ping"}', -32600, 1),  # yanlış sürüm
            ('{"jsonrpc": "2.0", "id": 1}', -32600, 1),  # yöntem yok
            ('{"jsonrpc": "2.0", "id": 1, "method": 5}', -32600, 1),  # sayısal yöntem
            ('{"jsonrpc": "2.0", "id": 1, "method": ""}', -32600, 1),  # boş yöntem
            ('{"jsonrpc": "2.0", "id": null, "method": "ping"}', -32600, None),  # null id
            ('{"jsonrpc": "2.0", "id": true, "method": "ping"}', -32600, None),  # bool id
            ('{"jsonrpc": "2.0", "id": 1.5, "method": "ping"}', -32600, None),  # ondalık id
            ('{"jsonrpc": "2.0", "id": 1, "method": "ping", "params": "oops"}', -32602, 1),  # params dizgi
            ('{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "ping", "arguments": []}}', -32602, 1),
            ('{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "mevzuat_ara", "arguments": null}}',
             -32602, 1),  # null arguments
            ('{"jsonrpc": "2.0", "id": 1, "method": "bilinmeyen"}', -32601, 1),  # bilinmeyen yöntem
        ]
        for idx, (bad, code, mid) in enumerate(cases):
            with self.subTest(case=idx):
                rc, out, err = _raw_session([bad, _ping(100 + idx)])
                self.assertEqual(rc, 0, err)
                a, b = self._two_replies(out)
                self.assertEqual(a["error"]["code"], code, f"case {idx}: {a}")
                self.assertEqual(a["id"], mid, f"case {idx}: id beklenen {mid}, var {a['id']}")
                self.assertEqual(b, {"jsonrpc": "2.0", "id": 100 + idx, "result": {}})

    def test_params_string_notification_silent(self):
        rc, out, err = _raw_session(['{"jsonrpc": "2.0", "method": "ping", "params": "oops"}', _ping(1)])
        self.assertEqual(rc, 0, err)
        lines = [l for l in out.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, f"bildirim sessiz kalmalı; var: {lines!r}")
        self.assertEqual(json.loads(lines[0]), {"jsonrpc": "2.0", "id": 1, "result": {}})

    def test_initialize_all_supported_protocol_versions(self):
        rc, out, err = _raw_session([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
            {"jsonrpc": "2.0", "id": 3, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "id": 4, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
        ])
        self.assertEqual(rc, 0, err)
        r = {json.loads(l)["id"]: json.loads(l) for l in out.splitlines() if l.strip()}
        self.assertEqual(r[1]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(r[2]["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(r[3]["result"]["protocolVersion"], "2024-11-05")
        self.assertEqual(r[4]["result"]["protocolVersion"], "2025-11-25")

    def test_initialize_fallback_for_unknown_protocol_version(self):
        rc, out, err = _raw_session([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2030-01-01"}}])
        self.assertEqual(rc, 0, err)
        r = json.loads(out.splitlines()[0])
        self.assertEqual(r["result"]["protocolVersion"], "2025-11-25")  # ilk (desteklenen en yeni) sürüme düşer

    def test_initialize_protocol_version_must_be_string(self):
        rc, out, err = _raw_session([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": 20250618}},
            _ping(2)])
        self.assertEqual(rc, 0, err)
        a, b = self._two_replies(out)
        self.assertEqual(a["error"]["code"], -32602)
        self.assertEqual(a["id"], 1)
        self.assertEqual(b, {"jsonrpc": "2.0", "id": 2, "result": {}})

    def test_initialize_protocol_version_null_rejected(self):
        # protocolVersion: null present -> null str değil -> -32602 (plan: "in params and not isinstance str").
        rc, out, err = _raw_session([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": None}},
            _ping(2)])
        self.assertEqual(rc, 0, err)
        a, b = self._two_replies(out)
        self.assertEqual(a["error"]["code"], -32602)
        self.assertEqual(a["id"], 1)
        self.assertEqual(b, {"jsonrpc": "2.0", "id": 2, "result": {}})

    def test_notification_silence(self):
        rc, out, err = _raw_session([
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "method": "ping"},  # id yok -> bildirim
        ])
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.strip(), b"", f"bildirimlere yanıt olmamalı; var: {out!r}")

    def test_query_over_max_returns_tool_error_then_ping_ok(self):
        from actuaryllm.retrieval import MAX_QUESTION_CHARS
        long_query = "x" * (MAX_QUESTION_CHARS + 1)
        rc, out, err = _raw_session([
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "mevzuat_ara", "arguments": {"sorgu": long_query}}},
            _ping(2)])
        self.assertEqual(rc, 0, err)
        a, b = self._two_replies(out)
        self.assertTrue(a["result"]["isError"], a)
        self.assertEqual(b, {"jsonrpc": "2.0", "id": 2, "result": {}})

    def test_utf8_turkish_query_round_trips(self):
        rc, out, err = _raw_session([
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "mevzuat_ara", "arguments": {"sorgu": "zorunlu deprem sigortası İĞİŞÇ", "adet": 2}}},
        ])
        self.assertEqual(rc, 0, err)
        # stdout geçerli UTF-8 olarak çözümlenebilmeli.
        text = out.decode("utf-8")
        r = json.loads(text.splitlines()[0])
        self.assertFalse(r["result"].get("isError"), r)
        # Türkçe karakterler kaynak metinde korunmalı (ör. "Zorunlu Deprem Sigortası").
        self.assertIn("Zorunlu Deprem Sigortası", text)

    def test_closed_stdout_valid_and_malformed_request_exit_cleanly(self):
        # stdout okuma ucu kapatılır; hem geçerli hem bozuk istek BrokenPipe'ı temiz ele almalı.
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "ACTUARYLLM_SEARCH": "v2"}
        for label, line in [("valid", json.dumps(_ping(1)).encode("utf-8") + b"\n"),
                           ("malformed", b'{"jsonrpc": "2.0", "id": 1, "method":')]:
            with self.subTest(case=label):
                read_fd, write_fd = os.pipe()
                os.close(read_fd)
                try:
                    result = subprocess.run([sys.executable, "-m", "actuaryllm_mcp"], input=line,
                                            stdout=write_fd, stderr=subprocess.PIPE, env=env, cwd=ROOT, timeout=30)
                finally:
                    os.close(write_fd)
                err = result.stderr
                self.assertEqual(result.returncode, 0, err.decode("utf-8", "replace"))
                self.assertNotIn(b"Traceback", err)
                self.assertNotIn(b"SIGPIPE", err)
                self.assertNotIn(b"BrokenPipe", err)

    def test_unexpected_exception_keeps_stdio_alive(self):
        # Sunucu.call RuntimeError fırlatsın; ilk araç çağrısı -32603 döner, aynı süreçte ping yanıt alır.
        script = (
            "import sys\n"
            "sys.path.insert(0, " + repr(str(ROOT / "src")) + ")\n"
            "import os; os.environ['ACTUARYLLM_SEARCH'] = 'v2'\n"
            "from unittest.mock import patch\n"
            "from actuaryllm_mcp.server import Server, main\n"
            "with patch.object(Server, 'call', side_effect=RuntimeError('private diagnostic')):\n"
            "    sys.exit(main())\n"
        )
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "ACTUARYLLM_SEARCH": "v2"}
        proc = subprocess.Popen([sys.executable, "-c", script], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=ROOT)
        tool_call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                     "params": {"name": "mevzuat_ara", "arguments": {"sorgu": "deprem"}}}
        out, err = proc.communicate(
            input=(json.dumps(tool_call) + "\n" + json.dumps(_ping(2)) + "\n").encode("utf-8"), timeout=120)
        self.assertEqual(proc.returncode, 0, err)
        lines = [l for l in out.splitlines() if l.strip()]
        self.assertEqual(len(lines), 2, f"beklenen 2 yanıt; var: {lines!r}")
        a, b = json.loads(lines[0]), json.loads(lines[1])
        self.assertEqual(a, {"jsonrpc": "2.0", "id": 1, "error": {"code": -32603, "message": "İç hata."}})
        self.assertEqual(b, {"jsonrpc": "2.0", "id": 2, "result": {}})
        self.assertNotIn(b"private diagnostic", out)
        self.assertNotIn(b"private diagnostic", err)
        self.assertNotIn(b"Traceback", err)

    def test_no_request_body_in_parse_error_diagnostics(self):
        # Bozuk JSON satırı yanıtta kendini tekrar etmemeli.
        bad = b'{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "exec", "arguments": {"code": "secret"}}'
        rc, out, err = _raw_session([bad, _ping(2)])
        self.assertEqual(rc, 0, err)
        a, b = self._two_replies(out)
        self.assertEqual(a["error"]["code"], -32700)
        self.assertNotIn(b"secret", out)
        self.assertNotIn(b"secret", err)
        self.assertEqual(b, {"jsonrpc": "2.0", "id": 2, "result": {}})


class ToolSchemaContractTest(unittest.TestCase):
    """P0A: araç şema sözleşmesi — tools/list üzerinden keşif; zorunlu, bilinmeyen, enum."""

    @classmethod
    def setUpClass(cls):
        r = session({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        cls.tools = {t["name"]: t for t in r[1]["result"]["tools"]}

    def _call(self, i, name, args):
        return {"jsonrpc": "2.0", "id": i, "method": "tools/call",
                "params": {"name": name, "arguments": args}}

    def test_every_tool_has_nonempty_name_and_schema(self):
        for name, t in self.tools.items():
            self.assertIsInstance(name, str)
            self.assertTrue(name, t)
            sch = t["inputSchema"]
            self.assertEqual(sch["type"], "object")
            self.assertIn("properties", sch)
            self.assertIs(sch["additionalProperties"], False, f"{name}: P0A sözleşmesi additionalProperties=False")

    def test_missing_required_field_rejected_for_each_tool(self):
        # Her araç için zorunlu alanlardan ilkini tamamen çıkar; hata iletisi prefix'i kontrol et.
        calls = []
        expected = []
        for i, (name, t) in enumerate(self.tools.items(), start=1):
            sch = t["inputSchema"]
            required = sch.get("required", [])
            if not required:
                continue
            field = required[0]
            # Zorunlu enum alanları için geçerli ilk değer; diğerleri None.
            base = {}
            for f in required:
                if f == field:
                    continue  # bu alan eksik
                allowed = sch["properties"][f].get("enum")
                base[f] = allowed[0] if allowed is not None else None
            calls.append(self._call(i, name, base))
            expected.append((name, field))
        r = session(*calls)
        for i, (name, field) in enumerate(expected, start=1):
            self.assertTrue(r[i]["result"]["isError"], f"{name}: {r[i]}")
            text = json.loads(r[i]["result"]["content"][0]["text"])["hata"]
            self.assertTrue(text.startswith(f"Eksik parametre: {field} "),
                            f"{name}: hata '{text}' '{field}' ile başlamalı")

    def test_unknown_field_rejected_for_each_tool(self):
        calls = []
        expected = []
        for i, (name, t) in enumerate(self.tools.items(), start=1):
            sch = t["inputSchema"]
            required = sch.get("required", [])
            base = {}
            for f in required:
                allowed = sch["properties"][f].get("enum")
                base[f] = allowed[0] if allowed is not None else None
            calls.append(self._call(i, name, {**base, "adeet": 1}))
            expected.append(name)
        r = session(*calls)
        for i, name in enumerate(expected, start=1):
            self.assertTrue(r[i]["result"]["isError"], f"{name}: {r[i]}")
            text = json.loads(r[i]["result"]["content"][0]["text"])["hata"]
            self.assertTrue(text.startswith("Bilinmeyen parametre: adeet "),
                            f"{name}: hata '{text}' 'Bilinmeyen parametre: adeet' ile başlamalı")

    def test_invalid_enum_top_level_rejected(self):
        # Her üst düzey enum hedefi dinamik olarak keşfedilir; 'not-a-member' ile hata prefix'i kontrol et.
        calls = []
        expected = []
        for i, (name, t) in enumerate(self.tools.items(), start=1):
            sch = t["inputSchema"]
            required = sch.get("required", [])
            for key, prop in sch["properties"].items():
                allowed = prop.get("enum")
                if allowed is None:
                    continue
                # Zorunlu alanlar için geçerli değer; hedef enum 'not-a-member'.
                base = {}
                for f in required:
                    if f == key:
                        continue
                    f_allowed = sch["properties"][f].get("enum")
                    base[f] = f_allowed[0] if f_allowed is not None else None
                base[key] = "not-a-member"
                calls.append(self._call(len(calls) + 1, name, base))
                expected.append((name, key))
        r = session(*calls)
        for i, (name, key) in enumerate(expected, start=1):
            self.assertTrue(r[i]["result"]["isError"], f"{name}.{key}: {r[i]}")
            text = json.loads(r[i]["result"]["content"][0]["text"])["hata"]
            self.assertTrue(text.startswith(f"{key}: izinli değerlerden biri gerekli."),
                            f"{name}.{key}: hata '{text}' '{key}: izinli değerlerden biri gerekli.' ile başlamalı")

    def test_invalid_nested_beneficiary_tip_rejected(self):
        fixture = _support_fixture("destekten_yoksun_kalma")
        # Önce fixture geçerli olduğunu kanıtla.
        r = session(self._call(1, "destekten_yoksun_kalma", dict(fixture)))
        self.assertFalse(r[1]["result"].get("isError"), f"fixture geçerli olmalı: {r[1]}")
        fixture["hak_sahipleri"][0]["tip"] = "arkadas"
        r = session(self._call(2, "destekten_yoksun_kalma", fixture))
        # İç içe enum tazminat tarafından doğrulanır; araç hatası (isError) beklenir.
        self.assertTrue(r[2]["result"]["isError"], r[2])

    def test_invalid_nested_beneficiary_sex_rejected(self):
        fixture = _support_fixture("destekten_yoksun_kalma")
        fixture["hak_sahipleri"][0]["cinsiyet"] = "belirsiz"
        r = session(self._call(1, "destekten_yoksun_kalma", fixture))
        self.assertTrue(r[1]["result"]["isError"], r[1])

    def test_valid_null_search_tarih_accepted(self):
        # mevzuat_ara.tarih null olabilir (varsayılan); geçerli sorgu başarılı olmalı.
        r = session(self._call(1, "mevzuat_ara", {"sorgu": "deprem sigortası", "tarih": None, "adet": 2}))
        self.assertFalse(r[1]["result"].get("isError"), r[1])

    def test_valid_compensation_defaults_accepted(self):
        # is_goremezlik: pasif_aylik_net null (varsayılan) ve artis_orani/iskonto_orani verilmemiş.
        fixture = dict(cinsiyet="erkek", dogum_tarihi="1990-01-01", kaza_tarihi="2024-01-01",
                       hesap_tarihi="2026-01-01", surekli_maluliyet_orani="0.10",
                       son_aylik_net="28075.50", pasif_aylik_net=None,
                       gelir_donemleri=[{"baslangic": "2024-01-01", "bitis": "2026-01-01", "aylik_net": "20000"}])
        r = session(self._call(1, "is_goremezlik", fixture))
        self.assertFalse(r[1]["result"].get("isError"), r[1]["result"]["content"][0]["text"][:300])

    def test_optional_boolean_null_defaults(self):
        disability = _support_fixture("is_goremezlik")
        support = _support_fixture("destekten_yoksun_kalma")
        spouse, = support["hak_sahipleri"]
        child = {"etiket": "cocuk", "tip": "cocuk", "cinsiyet": "erkek", "dogum_tarihi": "2020-01-01"}
        support["hak_sahipleri"] = [spouse, child]
        replies = session(
            self._call(1, "is_goremezlik", disability),
            self._call(2, "is_goremezlik", {**disability, "kaza_tarihinde_calisiyor": None}),
            self._call(3, "destekten_yoksun_kalma", support),
            self._call(4, "destekten_yoksun_kalma", {
                **support, "hak_sahipleri": [spouse, {**child, "varsayimsal": None, "yuksek_ogrenim": None}],
            }),
            self._call(5, "destekten_yoksun_kalma", {**support, "pasif_donem_destegi": None}),
        )
        for omitted_id, null_id in ((1, 2), (3, 4)):
            with self.subTest(request_id=null_id):
                omitted, explicit_null = (replies[i]["result"] for i in (omitted_id, null_id))
                self.assertFalse(omitted["isError"], omitted["content"][0]["text"])
                self.assertFalse(explicit_null["isError"], explicit_null["content"][0]["text"])
                self.assertEqual(omitted, explicit_null)
        required_null = replies[5]["result"]
        self.assertTrue(required_null["isError"])
        self.assertIn("pasif_donem_destegi zorunlu", required_null["content"][0]["text"])

    def test_belge_getir_rejects_nonempty_kimlik_without_echoing_bad_value(self):
        # Boş kimlik -> araç hatası; hata iletisi kötü değeri yankılamamalı.
        r = session(self._call(1, "belge_getir", {"kimlik": ""}))
        self.assertTrue(r[1]["result"]["isError"], r[1])
        text = r[1]["result"]["content"][0]["text"]
        self.assertNotIn('""', text)

    def test_tool_envelope_nonstring_name_is_invalid_params(self):
        # tools/call params.name sayısal -> zarf doğrulaması; -32602 beklenir.
        r = session({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                     "params": {"name": 5, "arguments": {}}})
        self.assertEqual(r[1]["error"]["code"], -32602, r[1])

    def test_tool_envelope_empty_name_is_invalid(self):
        r = session({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                     "params": {"name": "", "arguments": {}}})
        self.assertEqual(r[1]["error"]["code"], -32602, r[1])

    def test_unknown_tool_name_retains_iserror_envelope(self):
        # Bilinmeyen araç adı (geçerli string) -> isError: true (mevcut davranış korunur).
        r = session({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                     "params": {"name": "yok_olan_arac", "arguments": {}}})
        self.assertTrue(r[1]["result"]["isError"], r[1])


def _support_fixture(name):
    """Yalnız iç içe hata ve başarı testleri için destek fixture'ı (tazminat araçları)."""
    if name == "destekten_yoksun_kalma":
        return dict(
            destek_cinsiyet="erkek", destek_dogum_tarihi="1990-01-01", olum_tarihi="2024-01-01",
            hesap_tarihi="2025-01-01",
            gelir_donemleri=[{"baslangic": "2024-01-01", "bitis": "2025-01-01", "aylik_net": "20000"}],
            son_aylik_net="20000", pasif_donem_destegi=False,
            hak_sahipleri=[{"etiket": "es", "tip": "es", "cinsiyet": "kadin", "dogum_tarihi": "1992-01-01"}])
    if name == "is_goremezlik":
        return dict(cinsiyet="erkek", dogum_tarihi="1990-01-01", kaza_tarihi="2024-01-01",
                    hesap_tarihi="2026-01-01", surekli_maluliyet_orani="0.10",
                    son_aylik_net="28075.50", pasif_aylik_net=None,
                    gelir_donemleri=[{"baslangic": "2024-01-01", "bitis": "2026-01-01", "aylik_net": "20000"}])
    raise KeyError(f"destek fixture eksik: {name}")


class DateProvenanceTest(unittest.TestCase):
    """P0C: tarih kapsamı, kaynak türü ve karar/erişim tarihi ayrımı; Document.evidence MCP anahtarı kazanmaz."""

    def test_fixed_date_queries_scope_counts_and_warnings(self):
        # Üç yeni kopya 24 Aralık'ta edinildi, 1 Ocak'ta aramaya girer.
        dates = ["2025-12-31", "2026-10-18", "2026-10-23", "2026-12-09", "2026-12-24", "2027-01-01"]
        calls = []
        for i, d in enumerate(dates, start=1):
            calls.append({"jsonrpc": "2.0", "id": i, "method": "tools/call",
                          "params": {"name": "mevzuat_ara",
                                     "arguments": {"sorgu": "zorunlu deprem sigortası", "adet": 2, "tarih": d}}})
        r = session(*calls)
        expected_counts = {1: 0, 2: 338, 3: 608, 4: 677, 5: 698, 6: 702}
        for i, count in expected_counts.items():
            scope = r[i]["result"]["content"][0]["text"]
            obj = json.loads(scope)
            self.assertIn("tarih_kapsami", obj, f"id {i}: tarih_kapsami yok")
            tk = obj["tarih_kapsami"]
            self.assertEqual(tk["mevzuat_uygun_parca_sayisi"], count,
                             f"id {i}: beklenen {count}, var {tk['mevzuat_uygun_parca_sayisi']}")
            self.assertEqual(tk["mevzuat_toplam_parca_sayisi"], 786)
            self.assertFalse(tk["yururluk_dogrulandi"], f"id {i}: yururluk_dogrulandi False olmalı")
            self.assertEqual(tk["mevzuat_kopya_tarihleri"], ["2026-10-18", "2026-10-23", "2026-12-09", "2026-12-24"],
                             f"id {i}: kopya tarihleri yanlış: {tk['mevzuat_kopya_tarihleri']}")
            self.assertEqual(tk["istenen_tarih"], dates[i - 1])
            note = obj["not"]
            if count == 0:
                self.assertIn("Bu tarih kesiminde mevzuat kopyası yok.", note, f"id {i}: sıfır uyarısı yok")
            else:
                self.assertNotIn("Bu tarih kesiminde mevzuat kopyası yok.", note, f"id {i}: sıfır olmamalı")

    def test_null_tarih_still_works(self):
        # tarih: null -> bugüne göre; hata değil, tarih_kapsami var.
        r = session({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                     "params": {"name": "mevzuat_ara", "arguments": {"sorgu": "deprem", "adet": 2, "tarih": None}}})
        obj = json.loads(r[1]["result"]["content"][0]["text"])
        self.assertFalse(r[1]["result"].get("isError"), r[1])
        self.assertIn("tarih_kapsami", obj)
        self.assertIsNone(obj["tarih_kapsami"]["istenen_tarih"])

    def test_belge_getir_yargitay_date_strings_and_source_type(self):
        # belge_getir Yargıtay kararı: aynı kimlik, boş olmayan metin, karar_tarihi ve erisim_tarihi.
        r = session({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                     "params": {"name": "belge_getir", "arguments": {"kimlik": "yargitay-1229028600:0"}}})
        self.assertFalse(r[1]["result"].get("isError"), r[1])
        obj = json.loads(r[1]["result"]["content"][0]["text"])
        self.assertEqual(obj["id"], "yargitay-1229028600:0")
        self.assertTrue(obj.get("text") or obj.get("excerpt"), "metin boş olmamalı")
        self.assertEqual(obj["source_type"], "official_court_decisions")
        self.assertIn("karar_tarihi", obj)
        self.assertIn("erisim_tarihi", obj)
        # karar_tarihi hüküm tarihi (2026-05-18); erisim_tarihi kopya erişim tarihi (2026-11-18).
        self.assertEqual(obj["karar_tarihi"], "2026-05-18")
        self.assertEqual(obj["erisim_tarihi"], "2026-11-18")

    def test_court_search_decision_docket_no_erisim_aliasing(self):
        # Yargıtay karar sorgusu: karar künyesi döner, erisim_tarihi karar_tarihi'ne eşitlenmez.
        r = session({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                     "params": {"name": "mevzuat_ara",
                                "arguments": {"sorgu": "iş göremezlik pasif dönem TRH 2010", "adet": 5}}})
        obj = json.loads(r[1]["result"]["content"][0]["text"])
        self.assertFalse(r[1]["result"].get("isError"), r[1])
        court_hits = [h for h in obj["parcalar"] if h.get("source_type") == "official_court_decisions"]
        self.assertTrue(court_hits, "en az bir Yargıtay parçası dönmeli")
        h = court_hits[0]
        self.assertIn("karar_tarihi", h)
        self.assertIn("erisim_tarihi", h)
        # Aynı karar 2026-05-18 hüküm, 2026-11-18 erişim; erisim_tarihi karar_tarihi'ne eşit olmamalı.
        self.assertNotEqual(h["erisim_tarihi"], h["karar_tarihi"],
                            f"erisim_tarihi karar_tarihi'ne eşitlenmemeli: {h}")

    def test_document_evidence_does_not_gain_mcp_keys(self):
        # Document.evidence() generic; source_type ve karar_tarihi anahtarları içermez.
        sys.path.insert(0, str(ROOT / "src"))
        from actuaryllm.retrieval import Document
        from datetime import date
        d = Document(id="x", title="t", text="txt", source_id="s", domain="non_life", kind="official",
                      effective_from=date(2026, 5, 18), effective_until=None, url="https://x",
                      cite="x:0", source_type="official_court_decisions", accessed_at="2026-11-18T11:28:27Z")
        ev = d.evidence(1.0, "query")
        self.assertNotIn("source_type", ev)
        self.assertNotIn("karar_tarihi", ev)
        self.assertEqual(ev["erisim_tarihi"], "2026-05-18")  # generic evidence effective_from kullanır


class ExactArticleTest(unittest.TestCase):
    def test_madde_getir_numeric_alias_and_source_id(self):
        # Tek stdio oturumu: numeric alias, source_id/label, unknown, belge_getir refs.
        raw = (ROOT / "data/official/mevzuat/mevzuat_5684_consolidated.txt").read_text(encoding="utf-8")
        start = raw.index("MADDE 23 –")
        end = raw.index("MADDE 24 –", start)
        expected_metin = raw[start:end].strip()
        expected_refs = [f"mevzuat-5684_consolidated:{i}" for i in range(24, 28)]
        r = session(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "madde_getir", "arguments": {"kaynak": "5684", "madde": 23}}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "madde_getir", "arguments": {"kaynak": "mevzuat_5684_consolidated", "madde": "Madde 23"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "madde_getir", "arguments": {"kaynak": "5684", "madde": 9999}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "madde_getir", "arguments": {"kaynak": "bilinmeyen", "madde": 23}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "belge_getir", "arguments": {"kimlik": "mevzuat-5684_consolidated:24"}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "belge_getir", "arguments": {"kimlik": "mevzuat-5684_consolidated:25"}}},
            {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "belge_getir", "arguments": {"kimlik": "mevzuat-5684_consolidated:26"}}},
            {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "belge_getir", "arguments": {"kimlik": "mevzuat-5684_consolidated:27"}}},
        )
        o2 = json.loads(r[2]["result"]["content"][0]["text"])
        o3 = json.loads(r[3]["result"]["content"][0]["text"])
        self.assertEqual(o2["metin"], expected_metin)
        self.assertEqual(o2["atiflar"], expected_refs)
        self.assertEqual(o3, o2)
        self.assertTrue(r[4]["result"]["isError"])
        self.assertTrue(r[5]["result"]["isError"])
        for i in (6, 7, 8, 9):
            doc = json.loads(r[i]["result"]["content"][0]["text"])
            self.assertTrue(doc["id"])
            self.assertTrue(doc["excerpt"])

    def test_madde_getir_header_with_footnote_number(self):
        # Başlıkta dipnot numarası olan maddeler: "MADDE 4 (2) –", "MADDE 6 (1) –", "MADDE 14 (3) –".
        from actuaryllm_mcp.server import Server
        s = Server(ROOT)
        cases = [
            ("mevzuat_reg_11493", 4, "MADDE 4 (2)", "MADDE 5 –", [0, 1]),
            ("mevzuat_reg_11514", 6, "MADDE 6 (1) –", "MADDE 7 –", [3, 4]),
            ("mevzuat_reg_11514", 14, "MADDE 14 (3) –", "MADDE 14/A –", [12, 13, 14]),
        ]
        for source, article, begin, following, chunks in cases:
            with self.subTest(source=source, article=article):
                raw = (ROOT / f"data/official/mevzuat/{source}.txt").read_text(encoding="utf-8")
                start = raw.index(begin)
                out = s.call("madde_getir", {"kaynak": source, "madde": article, "tarih": "2027-01-01"})
                self.assertEqual(out["madde"], f"Madde {article}")
                self.assertEqual(out["metin"], raw[start:raw.index(following, start)].strip())
                base = source.replace("mevzuat_", "mevzuat-", 1)
                if source == "mevzuat_reg_11493":
                    base += "-20261224"
                self.assertEqual(out["atiflar"], [f"{base}:{i}" for i in chunks])

    def test_footnoted_header_ends_previous_article(self):
        from actuaryllm_mcp.server import Server
        s = Server(ROOT)
        for source, article, following in (("mevzuat_reg_11493", 3, "MADDE 4"), ("mevzuat_reg_11514", 5, "MADDE 6"),
                                           ("mevzuat_reg_11514", "13/B", "MADDE 14")):
            with self.subTest(source=source, article=article):
                self.assertNotIn(following, s.call("madde_getir", {"kaynak": source, "madde": article})["metin"])
        # Yalnız m.14 metni taşıyan parça önceden "Madde 13/B" diye etiketleniyordu.
        self.assertEqual(s.articles["mevzuat-reg_11514:13"], ["Madde 14"])

    def test_paragraph_number_after_dash_is_not_part_of_header(self):
        from actuaryllm_mcp.server import ARTICLE
        self.assertEqual([m.group(2) for m in ARTICLE.finditer("MADDE 5 – (1) Metin\nMADDE 6 (1) –\n(1) Metin\n")], ["5", "6"])
        self.assertIsNone(ARTICLE.search("Madde 7 (2) uyarınca başvuru yapılır."))

    def test_madde_getir_missing_tail_chunk_fails(self):
        from dataclasses import replace
        from actuaryllm_mcp.server import Server, _exact_article
        s = Server(ROOT)
        docs = s.index.corpus.documents
        legs = [d for d in docs if d.source_id == "mevzuat_5684_consolidated"]
        legs.sort(key=lambda d: int(d.cite_id.rpartition(":")[2]))
        short = [replace(legs[0], chunk_count=2)]
        with self.assertRaisesRegex(InputError, "onaylı parçaları eksik"):
            _exact_article(short, "5684", 23)


class StructuredOutputTest(unittest.TestCase):
    def _validate(self, schema, value):
        t = schema["type"]
        if t == "object":
            self.assertIsInstance(value, dict)
            if "properties" in schema:
                for k in schema.get("required", []):
                    self.assertIn(k, value)
                for k in value:
                    self.assertIn(k, schema["properties"])
                for k, sub in schema["properties"].items():
                    if k in value:
                        self._validate(sub, value[k])
            elif isinstance(schema.get("additionalProperties"), dict):
                for v in value.values():
                    self._validate(schema["additionalProperties"], v)
        elif t == "array":
            self.assertIsInstance(value, list)
            for item in value:
                self._validate(schema["items"], item)
        elif t == "string":
            self.assertIsInstance(value, str)
        elif t == ["string", "null"]:
            self.assertTrue(value is None or isinstance(value, str))
        elif t == "integer":
            self.assertTrue(type(value) is int)
        elif t == "boolean":
            self.assertTrue(type(value) is bool)
        elif t == "number":
            self.assertTrue(type(value) in (int, float))
        elif t == ["integer", "string"]:
            self.assertTrue(isinstance(value, (int, str)) and not isinstance(value, bool))
        elif t == ["number", "string"]:
            self.assertTrue(isinstance(value, (int, float, str)) and not isinstance(value, bool))
        else:
            self.fail(f"unknown schema kind: {t!r}")

    def test_structured_content_2025_11_25(self):
        self._check_structured_content("2025-11-25")

    def test_structured_content_2025_06_18(self):
        self._check_structured_content("2025-06-18")

    def _check_structured_content(self, proto):
        # 22 tools advertise outputSchema; structuredContent on success.
        from actuaryllm.storage import read_jsonl
        r = session(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": proto, "capabilities": {}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "mevzuat_ara", "arguments": {"sorgu": "zorunlu deprem sigortası", "adet": 3, "tarih": "2026-11-26"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "belge_getir", "arguments": {"kimlik": "yargitay-1229028600:0"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "asgari_ucret", "arguments": {"baslangic": "2025-12-01", "bitis": "2026-02-01"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "asgari_ucret", "arguments": {"baslangic": "2020-01-01", "bitis": "2020-06-01"}}},  # bad: 2022 öncesi, agi_dahil yok
        )
        self.assertEqual(r[1]["result"]["protocolVersion"], proto)
        tools = r[2]["result"]["tools"]
        self.assertTrue(all("annotations" in t for t in tools))
        schemas = {t["name"]: t["outputSchema"] for t in tools if "outputSchema" in t}
        self.assertEqual(len(schemas), 22)
        self.assertEqual(set(schemas), {t["name"] for t in tools})
        for i, name in ((3, "mevzuat_ara"), (4, "belge_getir"), (5, "asgari_ucret")):
            sc = r[i]["result"]["structuredContent"]
            self.assertEqual(sc, json.loads(r[i]["result"]["content"][0]["text"]))
            self._validate(schemas[name], sc)
        # 22 aracın tamamını örnek geçerli çağrılarla doğrula
        seen_tools = set()
        eval_calls = []
        for case in read_jsonl(ROOT / "tests/fixtures/mcp_public_eval.jsonl"):
            for g in case["golden_calls"]:
                if g["name"] not in seen_tools:
                    seen_tools.add(g["name"])
                    eval_calls.append({"jsonrpc": "2.0", "id": 100 + len(eval_calls), "method": "tools/call",
                                       "params": {"name": g["name"], "arguments": g["arguments"]}})
        self.assertEqual(len(seen_tools), 22)
        r_all = session(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": proto, "capabilities": {}}},
            *eval_calls,
        )
        for call_msg in eval_calls:
            cid = call_msg["id"]
            tname = call_msg["params"]["name"]
            self.assertFalse(r_all[cid]["result"].get("isError"), f"{tname}: {r_all[cid]}")
            sc_item = r_all[cid]["result"]["structuredContent"]
            self._validate(schemas[tname], sc_item)
        # asgari_ucret: kaynaklar exactly two, clipped intervals, not attached to income rows.
        sc5 = r[5]["result"]["structuredContent"]
        self.assertEqual(len(sc5["kaynaklar"]), 2)
        self.assertEqual(sc5["kaynaklar"][0]["baslangic"], "2025-12-01")
        self.assertEqual(sc5["kaynaklar"][0]["bitis"], "2026-01-01")
        self.assertEqual(sc5["kaynaklar"][1]["baslangic"], "2026-01-01")
        self.assertEqual(sc5["kaynaklar"][1]["bitis"], "2026-02-01")
        # URL'ler tablo satır kaynaklarıyla birebir.
        table = json.loads((ROOT / "data/tables/asgari_ucret.json").read_text(encoding="utf-8"))
        url_2025 = next(row["kaynak_url"] for row in table["rows"] if row["baslangic"] == "2025-01-01")
        url_2026 = next(row["kaynak_url"] for row in table["rows"] if row["baslangic"] == "2026-01-01")
        self.assertEqual(sc5["kaynaklar"][0]["url"], url_2025)
        self.assertEqual(sc5["kaynaklar"][1]["url"], url_2026)
        for row in sc5["gelir_donemleri"]:
            self.assertNotIn("url", row)
        # bad wage: error, no structuredContent.
        self.assertTrue(r[6]["result"]["isError"])
        self.assertNotIn("structuredContent", r[6]["result"])

    def test_structured_content_absent_in_older_protocols(self):
        for proto in ("2025-03-26", "2024-11-05"):
            with self.subTest(proto=proto):
                r = session(
                    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": proto, "capabilities": {}}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                    {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "mevzuat_ara", "arguments": {"sorgu": "zorunlu deprem sigortası", "adet": 3}}},
                )
                tools = r[2]["result"]["tools"]
                if proto == "2025-03-26":
                    self.assertTrue(all("annotations" in t for t in tools))
                self.assertFalse(any("outputSchema" in t for t in tools))
                self.assertNotIn("structuredContent", r[3]["result"])
                self.assertTrue(json.loads(r[3]["result"]["content"][0]["text"])["parcalar"])


@unittest.skipUnless(os.environ.get('ACTUARYLLM_TEST_PACKAGE') == '1', 'installed artifacts are opt-in')
class InstalledArtifactTest(unittest.TestCase):
    def test_installed_artifacts_outside_checkout(self):
        artifacts = Path(os.environ.get('ACTUARYLLM_PACKAGE_DIR', ROOT / 'dist')).resolve()
        wheel = sorted(artifacts.glob('*.whl'))
        sdist = sorted(artifacts.glob('*.tar.gz'))
        self.assertEqual(len(wheel), 1)
        if os.environ.get('ACTUARYLLM_PACKAGE_REQUIRE_SDIST') == '1':
            self.assertEqual(len(sdist), 1)
        self.assertLessEqual(len(sdist), 1)
        is_args = _support_fixture('is_goremezlik')
        sup_args = _support_fixture('destekten_yoksun_kalma')
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "mevzuat_ara", "arguments": {"sorgu": "zorunlu deprem sigortası", "tarih": "2026-11-26", "adet": 2}}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "is_goremezlik", "arguments": is_args}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "belge_getir", "arguments": {"kimlik": "mevzuat-5684_consolidated:25"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "destekten_yoksun_kalma", "arguments": sup_args}},
        ]
        stdin = "\n".join(json.dumps(m) for m in messages) + "\n"
        for artifact in wheel + sdist:
            with self.subTest(artifact=artifact.name), tempfile.TemporaryDirectory() as tmp:
                clean = Path(tmp)
                venv = clean / 'venv'
                env = {k: v for k, v in os.environ.items() if k not in ('ACTUARYLLM_ROOT', 'PYTHONPATH', 'PYTHONHOME')}
                env.update(ACTUARYLLM_SEARCH='v2', ACTUARYLLM_CACHE=str(clean / 'cache'))

                def run(args, *, stdin=None):
                    result = subprocess.run(args, input=stdin, capture_output=True, encoding='utf-8',
                                            env=env, cwd=clean, timeout=180)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    return result.stdout

                run([sys.executable, '-m', 'venv', str(venv)])
                python = venv / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
                entry = venv / ('Scripts/turkactuary-mcp.exe' if os.name == 'nt' else 'bin/turkactuary-mcp')
                run([str(python), '-m', 'pip', 'install', '--disable-pip-version-check', '--no-deps', str(artifact)])
                stdout = run([str(entry)], stdin=stdin)
                results = {}
                for line in stdout.splitlines():
                    obj = json.loads(line)
                    if obj.get("id") is not None:
                        results[obj["id"]] = obj
                self.assertEqual(set(results), {1, 2, 3, 4, 5})
                self.assertEqual(results[1]["result"]["protocolVersion"], "2025-06-18")
                self.assertEqual(results[1]["result"]["serverInfo"]["name"], "turkactuary")
                for i in (2, 3, 4, 5):
                    self.assertIs(results[i]["result"].get("isError"), False)
                search = json.loads(results[2]["result"]["content"][0]["text"])
                self.assertEqual(len(search["parcalar"]), 2)
                self.assertTrue(all(h["id"] and h["excerpt"] for h in search["parcalar"]))
                is_res = json.loads(results[3]["result"]["content"][0]["text"])
                self.assertIn("tazminat", is_res)
                doc = json.loads(results[4]["result"]["content"][0]["text"])
                self.assertEqual(doc["id"], "mevzuat-5684_consolidated:25")
                self.assertTrue(doc["excerpt"])
                sup_res = json.loads(results[5]["result"]["content"][0]["text"])
                self.assertIn("toplam_tazminat", sup_res)


class V020FeaturesTest(unittest.TestCase):
    def test_search_filters_neighbor_chunks_and_full_document(self):
        r = session(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "mevzuat_ara", "arguments": {
                "sorgu": "destekten yoksun kalma tazminat", "tur": "karar", "adet": 3}}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "mevzuat_ara", "arguments": {
                "sorgu": "ölüm ve bedensel zarar", "kaynak": "6098", "adet": 3}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "belge_getir", "arguments": {
                "kimlik": "mevzuat-5684_consolidated:25", "komsu": 1}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "belge_getir", "arguments": {
                "kimlik": "mevzuat-3095_consolidated", "tam_belge": True}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "mevzuat_ara", "arguments": {
                "sorgu": "sigorta", "kaynak": "olmayan_kaynak_999"}}},
        )
        court_hits = r[2]["result"]["structuredContent"]["parcalar"]
        self.assertTrue(court_hits and all(h["source_type"] == "official_court_decisions" for h in court_hits))
        tbk_hits = r[3]["result"]["structuredContent"]["parcalar"]
        self.assertTrue(tbk_hits and all(h["source_id"] == "mevzuat_6098_haksiz_fiil" for h in tbk_hits))
        neigh = r[4]["result"]["structuredContent"]["komsular"]
        self.assertEqual([n["id"] for n in neigh], ["mevzuat-5684_consolidated:24", "mevzuat-5684_consolidated:26"])
        full = r[5]["result"]["structuredContent"]
        self.assertEqual(full["parca_sayisi"], 3)
        self.assertEqual(len(full["atiflar"]), 3)
        self.assertTrue(r[6]["result"]["isError"])

    def test_mcp_resources_and_cli_doctor(self):
        r = session(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}},
            {"jsonrpc": "2.0", "id": 2, "method": "resources/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "resources/templates/list"},
            {"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "turkactuary://katalog"}},
            {"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": "turkactuary://mevzuat/3095"}},
            {"jsonrpc": "2.0", "id": 6, "method": "resources/read", "params": {"uri": "turkactuary://yargitay/1229028600"}},
            {"jsonrpc": "2.0", "id": 7, "method": "resources/read", "params": {"uri": "turkactuary://tablo/trh2010_bakiye_omur"}},
            {"jsonrpc": "2.0", "id": 8, "method": "resources/read", "params": {"uri": "turkactuary://olmayan"}},
        )
        self.assertIn("resources", r[1]["result"]["capabilities"])
        uris = {x["uri"] for x in r[2]["result"]["resources"]}
        self.assertIn("turkactuary://katalog", uris)
        self.assertIn("turkactuary://mevzuat/mevzuat_6098_haksiz_fiil", uris)
        templates = {x["uriTemplate"] for x in r[3]["result"]["resourceTemplates"]}
        self.assertIn("turkactuary://yargitay/{karar_id}", templates)
        katalog = json.loads(r[4]["result"]["contents"][0]["text"])
        self.assertEqual(katalog["toplam_parca"], 1005)
        self.assertIn("MADDE 1", r[5]["result"]["contents"][0]["text"].upper())
        self.assertIn("Yargıtay", r[6]["result"]["contents"][0]["text"])
        self.assertIn("erkek", json.loads(r[7]["result"]["contents"][0]["text"]))
        self.assertEqual(r[8]["error"]["code"], -32602)

        env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "ACTUARYLLM_SEARCH": "v2"}
        ver = subprocess.run([sys.executable, "-m", "actuaryllm_mcp", "--version"], capture_output=True, text=True, env=env, cwd=ROOT)
        self.assertEqual(ver.returncode, 0)
        from actuaryllm_mcp import __version__
        self.assertIn(f"turkactuary-mcp {__version__}", ver.stdout)
        doc = subprocess.run([sys.executable, "-m", "actuaryllm_mcp", "doctor", "--json"], capture_output=True, text=True, env=env, cwd=ROOT)
        self.assertEqual(doc.returncode, 0)
        rep = json.loads(doc.stdout)
        self.assertEqual(rep["arac_sayisi"], 22)
        self.assertEqual(rep["korpus_parca"]["toplam"], 1005)
        self.assertEqual(len(rep["hazir_vektorler"]), 3)
        for seed in rep["hazir_vektorler"]:
            self.assertTrue(seed["tam_uyum"])
            self.assertEqual(seed["eslesen_parca"], 1005)

    def test_multi_seed_auto_selects_matching_dimension_and_model(self):
        import gzip
        from actuaryllm.dense import document_text, text_key
        from actuaryllm_mcp.server import Server

        s = Server(ROOT)
        docs = s.index.corpus.documents
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            (troot / "data/vectors").mkdir(parents=True)
            # 4B: 4 boyutlu, 0.6B: 2 boyutlu
            vec4 = {text_key(document_text(d), "m4b"): [1.0, 0.0, 0.0, 0.0] for d in docs}
            vec06 = {text_key(document_text(d), "m06b"): [0.0, 1.0] for d in docs}
            (troot / "data/vectors/qwen3-embedding-4b.json.gz").write_bytes(
                gzip.compress(json.dumps({"model": "m4b", "vectors": vec4}).encode()))
            (troot / "data/vectors/qwen3-embedding-0.6b.json.gz").write_bytes(
                gzip.compress(json.dumps({"model": "m06b", "vectors": vec06}).encode()))
            s.root = troot

            class SmallClient:
                def embed(self, texts):
                    return [[0.0, 1.0] for _ in texts]

            matched, note = s._seed(SmallClient(), docs, "local-06b")
            # Farklı kopyalardaki özdeş parçalar aynı metin anahtarını paylaşır.
            for doc in docs:
                key = text_key(document_text(doc), "local-06b")
                self.assertEqual(matched[key], [0.0, 1.0], doc.cite_id)
            self.assertIn("m06b", note)


if __name__ == "__main__":
    unittest.main()
