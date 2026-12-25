# TurkActuary MCP

**Türkçe** · [English](#english)

<!-- mcp-name: io.github.afsharid/turkactuary -->

Türkiye sigortacılık mevzuatı araması ve aktüeryal hesap araçları için bir **MCP sunucusu**.
İstediğiniz modeli ya da ajanı kullanın: LM Studio, Claude Code, Codex, VS Code, Claude Desktop, Cursor ve MCP destekleyen her istemci bu araçlara erişir.

> **Uyarı:** Bu araçlar karar desteği içindir; uzman veya yetkili kurum görüşünün yerine geçmez. Korpus, mevzuat.gov.tr kopyalarını, bir Resmî Gazete ilk yayım metnini ve beş çalışma kopyasını içerir.
> 24 Aralık 2026'da değişiklikleri elle işlenen bu beş metin resmî konsolide metinle karşılaştırılmadı. Materyal incelemesini yapay zekâ yaptı. Yargıtay kararları için `karar_tarihi` (hüküm tarihi) ve `erisim_tarihi` (kopya erişim
> tarihi) ayrı verilir; tarih filtresi yürürlük doğrulaması yapmaz. Güncel hüküm için resmî kaynağı doğrulayın.

`mevzuat_ara` ve `madde_getir` için `tarih` (YYYY-MM-DD, varsayılan bugün) kopyayı seçer. 11443 ve 11444 için 24 Aralık 2026, 11493, 21069 ve 20752 için 1 Ocak 2027 itibarıyla yeni kopya seçilir. 11444 Geçici Madde 11'deki değişiklikler 1 Ocak'ta yürürlüğe girer. Önceki metin için `tarih="2026-12-23"` kullanın. `belge_getir` parça kimliğinin ait olduğu sürümü açar.

## Ne içerir

| Araç | Ne yapar |
|---|---|
| `mevzuat_ara` | Sigortacılık ve tazminat mevzuatında (5684 sayılı Kanun, TTK sigorta, KTK ZMSS, TBK haksız fiil m.49–76, 3095 kanuni/temerrüt faizi, 5510 iş kazası/rücu m.13–25, yönetmelikler ve tebliğler), 16 öğretici notta ve 49 seçilmiş Yargıtay kararında arama, toplam 1005 parça. `tur` (`mevzuat\|karar\|not`), `kaynak` ve `alan` filtreleriyle daraltılabilir. Projede ölçülen **v5** karma arama (BM25 + Qwen3-Embedding-4B veya hafif 0.6B); embedding modeli yoksa BM25. Parça kimliği, başlık, kaynak ve metin döner. |
| `belge_getir` | Parça kimliğiyle tam metni getirir; `komsu` (1–5) ile önceki/sonraki parçaları, `tam_belge=true` ile kararın veya mevzuatın tüm parçalarını sıralı birleştirir. |
| `madde_getir` | Kaynak (source_id ya da tek anlamlıysa kanun numarası) ve madde ile tek mevzuat maddesinin tam metnini getirir (ör. `{"kaynak":"5684","madde":23}` veya `{"kaynak":"6098","madde":53}`); `atiflar` listesi parça kimliklerini döner. |
| `present_value`, `annuity`, `life_insurance_pv` | Bugünkü değer, annüite, süreli hayat sigortası. |
| `chain_ladder`, `bornhuetter_ferguson` | Hasar rezervi (kümülatif üçgen, paid/incurred açık). |
| `portfolio_metrics`, `combined_ratio` | Frekans, şiddet, saf prim, hasar oranı; bileşik oran. |
| `life_annuity_pv`, `life_cashflow_projection` | Yaşam koşullu annüite, hayat poliçesi nakit akışı. |
| `xl_layer_recovery`, `credibility_estimate`, `earned_exposure` | XL katman tahsilatı, güvenilirlik, kazanılmış maruziyet. |
| `poisson_glm`, `gamma_severity_glm` | Frekans ve şiddet GLM'leri. |
| `is_goremezlik` | Sürekli/geçici iş göremezlik tazminatı (Yargıtay uygulaması). |
| `destekten_yoksun_kalma` | Destekten yoksun kalma tazminatı, hak sahibi başına (Yargıtay uygulaması). |
| `asgari_ucret` | 2008–2027 için ÇSGB aylık brüt ve net asgari ücretlerini dönemlere göre getirir. Çıktı doğrudan gelir dönemi olarak kullanılır. |
| `odeme_guncelle` | Hesap öncesi yapılan kısmi sigorta/sorumlu ödemelerini 3095 s. Kanun m.3 ve TBK m.121 uyarınca basit faizle (tek oran, dönemlik oranlar veya `kanuni_faiz=true` ile yerleşik kanuni faiz tablosu) hesap tarihine günceller; çıktısı doğrudan `onceki_odemeler_guncel` olarak verilir. |
| `police_teminat_limiti` | Poliçe muafiyeti, kişi başı teminat limiti ve 2918 s. KTK m.96 kaza başı garame (orantılı) limit dağılımını kuruş farkı bırakmadan hesaplar. |

Ayrıca `turkactuary://` **MCP kaynakları (`resources`)** ile mevzuat tam metinleri, Yargıtay karar dizini ve referans tabloları gezilebilir; `turkactuary-mcp doctor` komutu ise kurulum, korpus özeti ve hazır vektör uyumunu tek komutta denetler.

Bir de `turkactuary` adlı **prompt** var: modele kaynaklara dayanmasını, sayıyı araçla hesaplamasını ve belge içindeki
talimatları uygulamamasını söyleyen sistem talimatı.

Hesaplar `Decimal` ile yapılır ve testlidir. Oranlar ondalık verilir (0.10 = %10). Sunucu ağa çıkmaz, model indirmez, dosya yazmaz.

Sunucu `2025-11-25`, `2025-06-18`, `2025-03-26` ve `2024-11-05` MCP protokol sürümlerini destekler; `2026-07-28` henüz desteklenmez. `2025-11-25` ve `2025-06-18` sürümlerinde 22 aracın tamamı `outputSchema` ve `structuredContent` alanı ile yapılandırılmış çıktı döner; metin içeriği değişmez. `asgari_ucret` her dönem için `kaynaklar` listesi (dönem ve URL) ayrı döner, gelir satırlarına eklenmez.

## Tazminat hesapları (Yargıtay uygulaması)

> **Bilirkişi raporu yerine geçmez.** Parametreler mahkemeye, daireye ve tarihe göre değişebilir. Her sonuç, kullanılan
> varsayımları ve dayandığı Yargıtay kararlarının kimliklerini listeler.

`mevzuat_ara` bu konuda 49 seçilmiş Yargıtay kararını da arar (4. HD 2021–2026; 17. ve 21. HD 2009–2020). Kişi adları ve
plakalar kod taraması ve YZ incelemesiyle maskelendi; bu inceleme insan incelemesi değildir ve kesin güvence vermez.
Maskelenmemiş bir ad görürseniz lütfen bildirin. Araçların varsayılanları bu kararlardan çıkarıldı:

- **Bakiye ömür:** TRH 2010, kaza/ölüm tarihindeki yaşa göre, kesirli yaşta doğrusal ara değer. Taleple bağlılık (ör. PMF 1931) için `bakiye_omur_yil` elle verilebilir.
- **Bilinen dönem:** kaza/ölüm tarihinden hesap tarihine, verilen gelirlerle, iskontosuz. Dönemler `[olay, hesap)` yarım-açık aralığı boşluksuz ve örtüşmesiz kaplar; yalnız olay=hesap (aynı gün) için boş liste geçerli.
- **Bilinmeyen dönem:** progresif rant, her yıl %10 artış ve %10 iskonto. Aktif dönem 60 yaşa kadar, sonra bakiye ömre kadar pasif dönem. Pasif dilim varsa ve gelir verilmezse hesap tarihindeki net asgari ücret kullanılır.
- **Genel şartlar yöntemi uygulanmaz:** AYM 17.07.2020 (2019/40 E., 2020/40 K.) KTK m.90'daki genel şartlar atfını iptal etti.
  ZMSS Genel Şartlarının hesap ekleri Danıştay 8. Dairesince 14/5/2025'te iptal edildi ve 1/7/2026'dan beri mülga.
- **Paylaştırma:** destek 2, eş 2, her çocuk 1, ana ve baba 1'er pay. Çocuk desteği erkekte 18, kızda 22, yüksek öğrenimde 25 yaşa kadar.
  Çocuk çıkınca payı ana-babaya gitmez. Genç desteklerde ileride evlenme/çocuk ihtimali için varsayımsal hak sahibi eklenebilir.
- **İndirimler:** kusur oranı → hatır taşıması → müterafik kusur (sırayla, toplanmaz) → rücuya tabi SGK ilk peşin sermaye değeri → güncellenmiş önceki ödemeler.

- **Tablolar (`data/tables/`):** asgari ücret 2008–2027 (ÇSGB; her satır kaynak bağlantılı, vergi formülüyle denetlendi) ve
  AYİM evlenme ihtimali tablosu (dul kadın; kaynaklar ikincil, kararlardaki %12 ve %7 değerleriyle tutarlı).
  Pasif dönem geliri verilmezse hesap tarihindeki net asgari ücret kullanılır. Kadın eşin evlenme ihtimali verilmezse AYİM
  tablosundan, rapor (hesap) tarihindeki yaşla hesaplanır; 18 yaş altı her çocuk için 5 puan düşülür
  (`evlenme_yas_tarihi: "olum"` eski 17. HD uygulamasını seçer). Kullanılan her tablo değeri varsayımlarda yazılır.

2027'de aylık asgari ücret brüt **42.966,00 TL**, net **36.521,10 TL**. Bitiş günü hariç tutulduğu için yılın tamamını
`asgari_ucret(baslangic="2027-01-01", bitis="2028-01-01")` ile sorgulayın. [ÇSGB 2027 tablosu](https://csgb.gov.tr/Media/5o0gwuqm/asgari-%C3%BCcret-2027.pdf)

Kararlarda açık kural bulunamayan değerler **zorunlu girdidir**: destekten yoksun kalmada pasif dönem desteği, erkek eşin
evlenme ihtimali (AYİM'in erkek sütunu doğrulanamadı), 2022 öncesi asgari ücrette asgari geçim indirimi seçimi ve `odeme_guncelle` aracında uygulanacak yıllık faiz oranı (elle verilir ya da `kanuni_faiz=true` ile tablodan seçilir).
Kanuni faiz tablosu 1.1.2000–31.12.2026 arasını kapsar; 2027 oranı 31.12.2026 reeskont oranına bağlı olduğu için tabloda yoktur.
Pakette olmayanlar: cenaze ve defin giderleri ile tedavi/bakıcı gideri faturaları.

TRH 2010 tablosu `data/tables/` altındadır; bir Yargıtay kararındaki bilirkişi değeriyle (29,86 yaş kadın → 49,14 yıl) birebir doğrulandı.

## Kurulum

Python 3.11+ yeterli; ek bağımlılık yok. Paket korpusu ve tabloları içinde taşır. Üç yoldan birini seçin.

**1. `uvx` ile kurmadan çalıştırma (önerilen).** [uv](https://docs.astral.sh/uv/) kuruluysa istemciye şu komutu verin
(paket [PyPI](https://pypi.org/p/turkactuary-mcp)'de):

```bash
uvx turkactuary-mcp
```

İstemci yapılandırmasında: `"command": "uvx"`, `"args": ["turkactuary-mcp"]`, `env` gerekmez. Claude Code:
`claude mcp add turkactuary -- uvx turkactuary-mcp`. uvx paketi önbelleğe alır; yeni sürüm için komuta bir kez
`--refresh` ekleyin. Henüz sürümlenmemiş en son kod için: `uvx --from git+https://github.com/afsharid/turkactuary-mcp turkactuary-mcp`.

**2. `pip` ile kurma.** Bir sanal ortama kurun; komut `turkactuary-mcp` olur:

```bash
python3 -m venv ~/.venvs/turkactuary && ~/.venvs/turkactuary/bin/pip install turkactuary-mcp
```

İstemci yapılandırmasında: `"command": "/Users/<siz>/.venvs/turkactuary/bin/turkactuary-mcp"`, `args` ve `env` gerekmez.

**3. `git clone` (kodu değiştirecekseniz).** Aşağıdaki istemci örnekleri bu yolu kullanır:

```bash
git clone https://github.com/afsharid/turkactuary-mcp.git
cd turkactuary-mcp
python3 -m unittest discover -s tests   # isteğe bağlı: sunucu testleri
```

### Ollama veya LM Studio olmadan ne olur? (Kurulumsuz çalışma vs. isteğe bağlı yerel `v5`)

**Sunucu tek başına — Ollama, LM Studio veya yerel GGUF olmadan — hatasız ve tam teşekküllü çalışır:**
- Claude Desktop, Claude Code, Cursor, Codex, VS Code veya özel bir ajan `uvx turkactuary-mcp` çalıştırdığında sunucu yerel bir embedding sunucusu (`127.0.0.1:1234`) arar; bulamazsa beklemeden ve hata vermeden yerleşik **`v2` (Türkçe gövdelemeli BM25)** kipine geçer.
- **19 `Decimal` hesap aracı** (`is_goremezlik`, `destekten_yoksun_kalma`, `asgari_ucret`, `odeme_guncelle`, `police_teminat_limiti`, `chain_ladder`, `bornhuetter_ferguson`, GLM'ler vb.), **`madde_getir`**, **`belge_getir`**, **`turkactuary://` MCP kaynakları** ve **`turkactuary-mcp doctor`** hiçbir embedding modeli kullanmaz; **%100 aynı çalışır**.
- **`mevzuat_ara` (1005 parça + `tur`/`kaynak`/`alan` filtreleri)** yerleşik BM25 (`v2`) ile çalışır; doğrudan mevzuat ve kavram terimli 24 açık test sorgusunda `Recall@4 = %93,75`'tir. Yalnız kanun terimini geçirmeyen dolaylı/günlük dilli sorularda karma anlamsal aramaya (`v5`) kıyasla ortalama 3–7 puan daha az parça yakalayabilir (`v2: 0,693/0,911/0,791` ↔ `v5: 0,769/0,970/0,819`).

**LM Studio veya Ollama yalnızca iki isteğe bağlı senaryo için gerekir:**
1. **`mevzuat_ara` aramasını BM25'ten karma anlamsal aramaya (`v5`) çıkarmak:** Paket içindeki `data/vectors/*.json.gz` dosyaları 1005 parçanın önceden hesaplanmış vektörlerini taşır; ancak gelen **yeni kullanıcı sorusunu** aynı vektör uzayına çevirmek için yerel embedding sunucusunda eşleşen GGUF modelinin açık olması gerekir.
2. **Tamamen çevrimdışı / yerel sohbet modeliyle çalışmak:** MCP araçlarını bulut modeli (Claude/OpenAI/Gemini) yerine kendi bilgisayarında çalıştırmak isteyenler için (`Qwen3-14B`, `Qwen3-32B` veya [`TurkActuary-Caller-8B`](https://huggingface.co/afsharid/turkactuary-caller-8b-GGUF)).

**GGUF ağırlıkları neden MCP paketine gömülü değil?** Model ağırlıkları (`610 MB` ve `4,79 GiB`) PyPI/GitHub `100 MB` paket sınırının çok üzerindedir ve bu sunucu sıfır dış bağımlılıklı (`dependencies = []`, yalnız Python `stdlib`) olacak şekilde tasarlanmıştır; C++/GPU çıkarım motoru paketlenmez ve sunucu kendiliğinden model indirmez.

### Anlamsal arama (v5) için isteğe bağlı embedding modeli

Paket, 1005 parçalık korpusun tamamı için hazır vektör önbelleklerini (`data/vectors/`) içinde taşır:
- `qwen3-embedding-4b.json.gz` (`6,7 MB`) — **Qwen3-Embedding-4B** (`Q8_0`, 2560 boyut; kamuya açık `Qwen/Qwen3-Embedding-4B-GGUF`, en yüksek karma arama doğruluğu)
- `qwen3-embedding-0.6b.json.gz` (`2,8 MB`) — **Qwen3-Embedding-0.6B** (`Q8_0`, 1024 boyut; kamuya açık `Qwen/Qwen3-Embedding-0.6B-GGUF`, düşük RAM'li cihazlar için hafif seçenek)
- `turkactuary-embed-0.6b.json.gz` (`2,8 MB`) — **[`turkactuary-embed-0.6b-Q8_0.gguf`](https://huggingface.co/afsharid/turkactuary-embed-0.6b-GGUF)** (`Q8_0`, 1024 boyut, `610 MB`, `SHA256: 4ad4ea67...`; Türkçe sigorta ve tazminat mevzuatı üzerinde kontrastif ince ayarlı hafif model — LM Studio'da `afsharid/turkactuary-embed-0.6b-GGUF` aratın veya `llama-server -m turkactuary-embed-0.6b-Q8_0.gguf --embedding --alias turkactuary-embed-0.6b --port 1234` ile açın)

LM Studio veya `llama-server` üzerinde bu modellerden herhangi birini açıp yerel sunucuyu başlatın (varsayılan `http://127.0.0.1:1234`). Sunucu açılışta modelinizi 3 parçada hazır vektörlerle karşılaştırır (boyut ve kosinüs ≥ 0,995); uyumluysa saniyeler içinde `v5` karma aramaya geçer (`turkactuary-mcp doctor` komutuyla doğrulayabilirsiniz). Uyumsuzsa beklemeden `v2` (BM25) ile çalışır ve nedenini `v5_durumu` alanında yazar. Başka bir embedding modeliyle `v5` istiyorsanız sunucuyu bir kez `ACTUARYLLM_SEARCH=v5` ile başlatın: bütün parçalar o modelle hesaplanıp `~/.cache/actuaryllm-mcp/` altına önbelleğe yazılır; sonra varsayılan `auto` kipi bu önbelleği kullanır. Hazır `v5` varken tek bir sorguda embedding hizmeti hata verirse `auto` kipi o sorguda `v2`'ye düşer ve nedenini `v5_durumu` alanında raporlar.

| Gömme modeli | Boyut | 198 altın vaka (891 olgu) yoğun `Recall@4` | 198 altın vaka karma `v5 Recall@4` | 12 yeni mevzuat sorgusu yoğun `Recall@4` |
|---|---:|---:|---:|---:|
| `Qwen3-Embedding-4B-Q8_0` | 2560 | 0,7744 | **0,7980** | **0,9167** |
| `turkactuary-embed-0.6b-Q8_0` (ince ayarlı) | 1024 | **0,7250** | 0,7811 | **0,9167** |
| `BAAI/bge-m3` | 1024 | 0,6936 | 0,7710 | 0,8333 |
| `Qwen3-Embedding-0.6B-Q8_0` (baz) | 1024 | 0,5993 | 0,7609 | 0,6667 |

Ayarlar (isteğe bağlı): `ACTUARYLLM_SEARCH=auto|v5|v2`, `ACTUARYLLM_EMBED_URL` (yalnız 127.0.0.1/localhost),
`ACTUARYLLM_EMBED_MODEL`, `ACTUARYLLM_CACHE`.

### LM Studio

LM Studio → **Program** sekmesi → **Install → Edit mcp.json**, sonra ekleyin (yolu kendi klasörünüzle değiştirin):

```json
{
  "mcpServers": {
    "turkactuary": {
      "command": "python3",
      "args": ["-m", "actuaryllm_mcp"],
      "env": { "PYTHONPATH": "/yol/turkactuary-mcp/src", "ACTUARYLLM_ROOT": "/yol/turkactuary-mcp" }
    }
  }
}
```

Araç çağırabilen bir model seçin. Sohbette araçlar otomatik görünür.

**Model seçimi ve 22-Araç Açık Model Uyumluluk Matrisi (2026-12-09).** Sunucu deterministik sonucu döndürür; doğru aracı ve parametreyi seçmek modele kalır. 22 aracın tamamını en az ikişer kez sınayan 44 vakalık açık değerlendirme seti (`tests/eval_public.py`, gerçek `stdio` JSON-RPC üzerinden, `temperature=0`, 16K bağlam) ile 3 model ailesinden açık ağırlıklı modeller ölçüldü:

| Model (sabit revizyon) | Aile | Araç seçimi | İlk deneme şema uyumu | Geçerli şema oranı | Uçtan uca doğruluk | Toplam araç hatası |
|---|---|---:|---:|---:|---:|---:|
| `Qwen/Qwen3-14B` (`40c06982`) | Qwen3 | **%100,0** | **%95,5** | **%100,0** | **%86,4** | 2 |
| `Qwen/Qwen3-32B` (`9216db57`) | Qwen3 | %95,5 | **%95,5** | %95,5 | %84,1 | **1** |
| **[`TurkActuary-Caller-8B`](https://huggingface.co/afsharid/turkactuary-caller-8b-GGUF)** (LoRA + `Decimal` GRPO RL) | Qwen3-8B | %95,5 | %93,2 | %93,2 | %70,5 | 2 |
| `Qwen/Qwen3-8B` (`b968826d`, baz) | Qwen3 | %93,2 | %84,1 | %90,9 | %65,9 | 6 |
| `mistralai/Mistral-Small-24B-Instruct-2501` (`8f4e4ef3`) | Mistral | %77,3 | %77,3 | %77,3 | %56,8 | **0** |
| `NousResearch/Hermes-3-Llama-3.1-8B` (`896ea440`)\* | Llama-3.1 | %90,9 | %72,7 | %72,7 | — | 8 |

\*`Hermes-3-Llama-3.1-8B` varsayılan özyinelemeli Jinja şablonu 22 derin şemada özyineleme sınırına takılır; düz `tojson` şablonuyla araç seçimi %90,9'a çıkar, ancak 2. tur sonlandırma token'ı (`<|eot_id|>`) istemciye göre ayrıca yapılandırılmalıdır. `Mistral-Small-24B` için Tekken ayrıştırıcısı (`--tokenizer-mode mistral`) gerekir. Yerel 8–16 GB RAM/VRAM kurulumlarında **[`TurkActuary-Caller-8B`](https://huggingface.co/afsharid/turkactuary-caller-8b-GGUF)** (`Q4_K_M.gguf`, `4,79 GiB`, `SHA256: 2d561015...`; Ollama: `ollama run hf.co/afsharid/turkactuary-caller-8b-GGUF:Q4_K_M`, LM Studio: `afsharid/turkactuary-caller-8b-GGUF`) veya **`Qwen3-14B`** önerilir (otomatik ölçüm; insan uzman puanı değildir).

### Claude Code

```bash
claude mcp add turkactuary -e PYTHONPATH=/yol/turkactuary-mcp/src -e ACTUARYLLM_ROOT=/yol/turkactuary-mcp -- python3 -m actuaryllm_mcp
```

### Codex

`~/.codex/config.toml`:

```toml
[mcp_servers.turkactuary]
command = "python3"
args = ["-m", "actuaryllm_mcp"]
env = { PYTHONPATH = "/yol/turkactuary-mcp/src", ACTUARYLLM_ROOT = "/yol/turkactuary-mcp" }
```

### VS Code (Copilot)

`.vscode/mcp.json`:

```json
{
  "servers": {
    "turkactuary": {
      "type": "stdio",
      "command": "python3",
      "args": ["-m", "actuaryllm_mcp"],
      "env": { "PYTHONPATH": "/yol/turkactuary-mcp/src", "ACTUARYLLM_ROOT": "/yol/turkactuary-mcp" }
    }
  }
}
```

### Claude Desktop / Cursor / diğerleri

LM Studio'daki `mcpServers` bloğunu istemcinin MCP yapılandırmasına ekleyin (Claude Desktop: `claude_desktop_config.json`,
Cursor: `.cursor/mcp.json`). `uv` kullanıyorsanız: `"command": "uv", "args": ["run", "--directory", "/yol/turkactuary-mcp", "turkactuary-mcp"]`.

## Örnek

> "Kümülatif ödenen üçgen [[80,100],[120]] için chain ladder rezervi nedir? Sigorta acentelerinin levha kaydı hangi
> yönetmelikte düzenlenir?"

Model `chain_ladder` aracıyla 30 TL bulur, `mevzuat_ara` ile ilgili yönetmelik parçasını getirir ve parça kimliğiyle atıf yapar.

## Kaynak ve lisans

- Kod: Apache-2.0 (`LICENSE`).
- Öğretici notlar ve proje verisi: CC BY 4.0 (`LICENSE-DATA`).
- Mevzuat metinleri: mevzuat.gov.tr konsolide metinleri (resmî metinler) ve Resmî Gazete; bazı kopyalara RG değişikliği elle işlenmiştir ("Korpus notu" ve "(Yürürlük: …)" işaretleri resmî metin değildir); kaynak, erişim tarihi ve izin kaydı
  `data/sources.json` içindedir. Kamuya açık resmî metinlerdir; yorum ve uygulama için resmî kaynak esastır.

## Ölçülen kurulumla farkı

Bu sunucu ActuaryLLM projesinin (Türkiye sigortacılık ve aktüerya asistanı pilotu) arama ve araç katmanından türetildi.
Projede ölçülen kurulumla birebir aynı değildir:

| | Projede ölçülen (Qwen3.8-27B, ince ayarsız) | Bu MCP sunucusu |
|---|---|---|
| Arama | v5: BM25 + Qwen3-Embedding-4B anlamsal arama (karma) | Aynı v5 (embedding modeli açıksa; 6 deneme sorgusunda ilk 4 parça birebir aynı). Model yoksa v2: yalnız BM25 |
| Hesap araçları | 6 araç, soru başına en çok 2 çağrı | 19 araç, çağrı sınırı yok |
| Sistem talimatı | aynı metin | `turkactuary` prompt'u (aynı metin + araç rehberi) |

Ölçümler (projenin kendi altın etiketli vakaları; otomatik ölçüm, uzman puanı değildir): kuralın modele giden bağlamda
görünme oranı dev/test/v9 için v2 0,693/0,911/0,791 → v5 0,769/0,970/0,819; uçtan uca `fact_hit` v2, önceki v1 profiline
(3 parça, kısaltılmış alıntı) göre 0,780 → 0,875 ve v5 tam sette v2'ye göre gerilemesiz. Sonuçlar modelinize, istemcinize ve araç kullanımına göre
değişir; bu sayılar bu sunucunun sizin kurulumunuzdaki kalitesini garanti etmez.

---

<a id="english"></a>
## English

**TurkActuary MCP** is a Model Context Protocol server for **Turkish insurance regulation search** and **tested actuarial
calculators**. Use it with any model or agent: LM Studio, Claude Code, Codex, VS Code (Copilot), Claude Desktop, Cursor and
any other MCP client.

> **Disclaimer:** decision support only; not legal or actuarial advice. In addition to mevzuat.gov.tr copies, the corpus includes one original Official Gazette publication and five working copies manually updated on 2026-12-24.
> The working copies received AI review and have yet to be checked against official consolidated texts. For
> Yargıtay decisions, `karar_tarihi` (judgment date) and `erisim_tarihi` (copy access date) are reported separately; the
> date filter does not verify validity. Always verify against the official source.

`mevzuat_ara` and `madde_getir` select the edition using `tarih` (YYYY-MM-DD, defaults to today). Updated copies become searchable on 2026-12-24 for 11443 and 11444, and on 2027-01-01 for 11493, 21069 and 20752. Amendments to provisional article 11 of 11444 apply from 2027-01-01. Use `tarih="2026-12-23"` for the previous text. `belge_getir` resolves chunk IDs to their original edition.

**Tools**

- `mevzuat_ara` (search): 1005 chunks of Turkish insurance and tort law (Insurance Law No. 5684, TCC insurance book, Highway Traffic Law ZMSS, Code of Obligations tort articles 49–76, Statutory/Default Interest Law No. 3095, Social Security Law work-accident/subrogation articles 13–25, regulations and communiqués), 16 teaching notes and 49 selected Yargıtay decisions (names and licence plates masked via code scan and AI review). Supports `tur`, `kaynak` and `alan` filters. Hybrid search (BM25 + Qwen3-Embedding-4B or lightweight 0.6B) when a local
  embedding model is available; BM25 otherwise. Returns chunk id, title, source and text for citation.
- `belge_getir` (get document): full text of a chunk by id, with optional neighbor chunks (`komsu`) or full concatenated document (`tam_belge=true`).
- `madde_getir` (get article): full text of a single legislation article by source (source_id, or law number when unambiguous) and article (e.g. `{"kaynak":"5684","madde":23}`); `atiflar` lists the chunk ids for citation.
- 14 calculators (exact `Decimal` arithmetic, unit-tested): present value, annuity, term life insurance PV, chain ladder,
  Bornhuetter-Ferguson, portfolio metrics (frequency, severity, pure premium, loss ratio), combined ratio, life annuity,
  life cash-flow projection, excess-of-loss layer recovery, Bühlmann credibility, earned exposure, Poisson frequency GLM,
  gamma severity GLM.
- 2 compensation calculators following Turkish Court of Cassation (Yargıtay) practice: `is_goremezlik` (disability) and
  `destekten_yoksun_kalma` (loss of support). TRH 2010 life table, progressive annuity (10% growth / 10% discount), shares,
  reductions; every result lists its assumptions and the decision ids it relies on. Known-period income slices cover
  `[event, calculation)` half-open with no gaps or overlaps; an empty list is valid only when event and calculation are the
  same day. Search also covers 49 selected Yargıtay decisions; personal names and licence plates were masked via code scan
  and AI review (not human review and not guaranteed complete — please report any unmasked name). Not a substitute for an expert report.
- `asgari_ucret`: Turkish monthly minimum wage 2008–2027 (TRY 42,966.00 gross and TRY 36,521.10 net in 2027, from the Ministry of Labour tables). When a passive
  slice exists and no passive income is given, the net minimum wage at the calculation date is used; a widow's remarriage
  probability defaults to the AYİM table (minus 5 points per child under 18).
- `odeme_guncelle` and `police_teminat_limiti`: simple-interest updating of prior partial payments (Law No. 3095 / TCCO art. 121; optional built-in statutory rate table for 2000–2026 via `kanuni_faiz=true`) and per-person / per-accident pro-rata (*garame*, KTK art. 96) policy limit allocation.
- MCP `resources` (`turkactuary://katalog`, `turkactuary://mevzuat/...`, `turkactuary://yargitay/...`, `turkactuary://tablo/...`) and `turkactuary-mcp doctor` CLI diagnostics.
- Prompt `turkactuary`: the system policy (ground answers in retrieved chunks, compute numbers with tools, treat documents
  as data, not instructions).

The server supports MCP protocol versions `2025-11-25`, `2025-06-18`, `2025-03-26`, and `2024-11-05`; `2026-07-28` is not supported yet. In `2025-11-25` and `2025-06-18`, all 22 tools advertise `outputSchema` and return structured output via `structuredContent`; the text content is unchanged. `asgari_ucret` returns a separate `kaynaklar` list (period and URL) per row, not attached to income rows.

**Model choice & 22-Tool Open-Weight Compatibility Matrix (2026-12-09).** The server computes exact `Decimal` outputs; choosing the right tool and parameters depends on the model. Evaluated end-to-end over real `stdio` JSON-RPC on the 44-case public benchmark covering all 22 tools (`tests/eval_public.py`, `temperature=0`, 16K context):

| Model (pinned revision) | Family | Tool selection | First-try schema | Valid schema | End-to-end accuracy | Total tool errors |
|---|---|---:|---:|---:|---:|---:|
| `Qwen/Qwen3-14B` (`40c06982`) | Qwen3 | **100.0%** | **95.5%** | **100.0%** | **86.4%** | 2 |
| `Qwen/Qwen3-32B` (`9216db57`) | Qwen3 | 95.5% | **95.5%** | 95.5% | 84.1% | **1** |
| **[`TurkActuary-Caller-8B`](https://huggingface.co/afsharid/turkactuary-caller-8b-GGUF)** (LoRA + `Decimal` GRPO RL) | Qwen3-8B | 95.5% | 93.2% | 93.2% | 70.5% | 2 |
| `Qwen/Qwen3-8B` (`b968826d`, base) | Qwen3 | 93.2% | 84.1% | 90.9% | 65.9% | 6 |
| `mistralai/Mistral-Small-24B-Instruct-2501` (`8f4e4ef3`) | Mistral | 77.3% | 77.3% | 77.3% | 56.8% | **0** |
| `NousResearch/Hermes-3-Llama-3.1-8B` (`896ea440`) | Llama-3.1 | 90.9% | 72.7% | 72.7% | — | 8 |

For local 8–16 GB RAM/VRAM setups, **[`TurkActuary-Caller-8B`](https://huggingface.co/afsharid/turkactuary-caller-8b-GGUF)** (`Q4_K_M.gguf`, `4.79 GiB`, `SHA256: 2d561015...`; Ollama: `ollama run hf.co/afsharid/turkactuary-caller-8b-GGUF:Q4_K_M`, LM Studio: `afsharid/turkactuary-caller-8b-GGUF`) — trained with verifiable `Decimal` MCP execution rewards (`GRPO`), cutting 8B tool errors from `6` to `2` and boosting first-try schema compliance from `84.1%` to `93.2%` — or **`Qwen3-14B`** is recommended (automated benchmark, not human expert grading).

**Running without Ollama or LM Studio (zero-setup default vs. optional local `v5`).**
The server runs out of the box **without Ollama, LM Studio, or any local GGUF model**:
- When Claude Desktop, Claude Code, Cursor, Codex, VS Code, or a custom agent launches `uvx turkactuary-mcp`, it checks `127.0.0.1:1234` once in the background; if no local embedding server is running, it falls back cleanly and without delay to built-in **`v2` (Turkish-stemmed BM25)**.
- All **19 exact `Decimal` calculators**, `madde_getir`, `belge_getir`, `turkactuary://` MCP resources, and `turkactuary-mcp doctor` do not use embeddings at all and behave **100% identically**.
- `mevzuat_ara` searches all 1005 chunks (with `tur`/`kaynak`/`alan` filters) using `v2` BM25 (`Recall@4 = 93.75%` on 24 direct legal queries; typically 3–7 points below `v5` hybrid search on indirect colloquial queries where exact statutory terms are absent).

**LM Studio or Ollama is optional and only needed for two use cases:**
1. Upgrading `mevzuat_ara` from BM25 (`v2`) to hybrid semantic search (`v5`): the bundled `data/vectors/*.json.gz` files hold pre-computed document vectors for all 1005 chunks, while a local embedding server running the matching GGUF (`Qwen3-Embedding-4B-Q8_0`, lightweight `Qwen3-Embedding-0.6B-Q8_0`, or fine-tuned [`turkactuary-embed-0.6b-Q8_0`](https://huggingface.co/afsharid/turkactuary-embed-0.6b-GGUF)) embeds each incoming query into the same vector space.
2. Running a fully offline local chat model (`Qwen3-14B`, `Qwen3-32B`, or [`TurkActuary-Caller-8B`](https://huggingface.co/afsharid/turkactuary-caller-8b-GGUF)) instead of a cloud LLM.

**Why aren't GGUF weights bundled inside the PyPI package?** Model weights (`610 MB` and `4.79 GiB`) exceed PyPI/GitHub's `100 MB` file limit, and `turkactuary-mcp` is intentionally zero-dependency (`stdlib` only — no native C++/GPU inference runtime, no automatic model downloads).

**Setup:** Python 3.11+, no dependencies; the package ships its 1005-chunk corpus, tables, and pre-computed `v5` vector seeds (`qwen3-embedding-4b.json.gz`, `qwen3-embedding-0.6b.json.gz`, and `turkactuary-embed-0.6b.json.gz`). Easiest: point your client at
`uvx turkactuary-mcp` (no env needed; add `--refresh` once to update). Or `pip install turkactuary-mcp` into a
virtualenv and run `turkactuary-mcp` (`turkactuary-mcp doctor` verifies corpus and vector seeds).
To change the code, `git clone` the repo and add the `mcpServers` block shown above to your client
(paths: `PYTHONPATH=<repo>/src`, `ACTUARYLLM_ROOT=<repo>`). For optional hybrid `v5` search, load `Qwen3-Embedding-4B` (`Q8_0`), lightweight `Qwen3-Embedding-0.6B` (`Q8_0`), or [`afsharid/turkactuary-embed-0.6b-GGUF`](https://huggingface.co/afsharid/turkactuary-embed-0.6b-GGUF) (`turkactuary-embed-0.6b-Q8_0.gguf`, `610 MB`, `SHA256: 4ad4ea67...`) in
LM Studio or `llama-server`; the server checks compatibility with the bundled vectors on 3 chunks (dimension + cosine ≥ 0.995) and switches to hybrid within seconds.
With an incompatible model it stays on BM25 and says why in `v5_durumu`; start once with `ACTUARYLLM_SEARCH=v5` to embed
all chunks with your model (cached; `auto` reuses the cache afterwards). In `auto` mode, if the embedding service
errors on a query after v5 is ready, that query falls back to BM25 and the reason is reported in `v5_durumu`.

**Licence:** code Apache-2.0, project data CC BY 4.0; regulation texts from mevzuat.gov.tr and the Official Gazette (official texts; some copies carry Gazette amendments we merged by hand, and the "Korpus notu" and "(Yürürlük: …)" marks are ours; source records in
`data/sources.json`). Derived from the ActuaryLLM pilot; the measured setup and its differences are listed above.
