"""Yargıtay uygulamasına göre iş göremezlik ve destekten yoksun kalma tazminatı hesapları (Decimal, yalnız stdlib).

Varsayılan değerler Yargıtay kararlarından çıkarıldı (data/caselaw, evidence/caselaw-method-2026-11-18) ve çıktıda karar
kimliğiyle gösterilir. Kararlarda kaynağı bulunamayan değerler zorunlu girdidir. Hesap bilirkişi raporu yerine geçmez.

Yöntem (özet):
- Bakiye ömür: TRH 2010, kaza/ölüm tarihindeki yaşa göre, kesirli yaşta doğrusal ara değer.
- Bilinen dönem (kaza → hesap tarihi): verilen dönem gelirleriyle, artırım ve iskonto olmadan.
- Bilinmeyen dönem (hesap tarihi → sonrası): bilinen son gelir her yıl artış oranıyla artırılıp iskonto oranıyla iskonto
  edilir (progresif rant; %10/%10). Aktif dönem 60 yaşa kadar, pasif dönem 60 yaştan bakiye ömür sonuna kadar.
- İndirim sırası: kusur oranı → hatır taşıması → müterafik kusur (ayrı ayrı, toplanmaz) → rücuya tabi SGK peşin sermaye
  değeri → güncellenmiş önceki ödemeler.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, DecimalException
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from actuaryllm.storage import InputError

YEAR_DAYS = Decimal("365")
AGE_DAYS = Decimal("365.25")
CENT = Decimal("0.01")
SOURCES = {
    "trh2010": "TRH 2010 (Yargıtay 4. HD: 1106451400, 1229028600; tablo doğrulaması 1172658100)",
    "kaza_yasi": "Bakiye ömür kaza tarihindeki yaşa göre (Yargıtay 4. HD 2024: 1229028600)",
    "progresif": "Progresif rant, %10 artış ve %10 iskonto; AYM 17.07.2020 2019/40 E. 2020/40 K. sonrası %1,8 uygulanmaz (4. HD: 1106451400, 895421400)",
    "bilinen": "Bilinen dönem iskontosuz, bilinen gelirlerle (4. HD: 1106451400; 21. HD: 149785000)",
    "aktif60": "Aktif dönem 60 yaşa kadar, sonra bakiye ömre kadar pasif dönem (4. HD: 1229028600; 21. HD: 149785000)",
    "indirim_sirasi": "Önce hatır taşıması, sonra müterafik kusur indirimi; oranlar toplanmaz (4. HD: 957691200)",
    "pay": "Destek 2, eş 2, her çocuk 1, ana ve baba 1'er pay; çocuksuz eşte %50–%50 (17. HD kararları, data/caselaw)",
    "cocuk_yas": "Çocuk desteği erkekte 18, kızda 22, yüksek öğrenimde 25 yaşa kadar (17. HD kararları, data/caselaw)",
    "ana_baba": "Çocuklar destekten çıkınca payları ana-babaya verilmez; ana-babadan biri çıkınca payı diğerine geçer (17. HD kararları, data/caselaw)",
    "sgk": "Yalnız rücuya tabi SGK gelirlerinin ilk peşin sermaye değeri düşülür (17. HD kararları, data/caselaw)",
    "asgari": "ÇSGB asgari ücret tablosu, data/tables/asgari_ucret.json; karar tarihine en yakın bilinen asgari ücret (4. HD: 1139546000)",
    "ayim": "AYİM tablosu, data/tables/ayim_evlenme_ihtimali.json; 18 yaş altı her çocuk için 5 puan indirim (4. HD: 920837400; 17. HD: 453879800, 470876100)",
    "faiz_guncelleme": "3095 s. Kanun m.3 ve TBK m.121: kısmi ödemeler hesap tarihine kadar basit faizle güncellenir, bileşik faiz yürütülmez",
    "kanuni_faiz": "Kanuni faiz oranları, data/tables/kanuni_faiz.json (3095 s. Kanun m.1; Resmî Gazete ve TCMB; YZ incelemesi, insan uzman onayı yok)",
    "garame": "2918 s. KTK m.96 ve 6102 s. TTK m.1427: zararlar toplamı kaza başı teminat limitini aşarsa limit hak sahiplerine alacakları oranında (garame) paylaştırılır",
}
AGI_END = date(2022, 1, 1)  # 7349 s. Kanun: 2022'den itibaren asgari geçim indirimi yok
_TABLE: dict[str, dict[int, Decimal]] | None = None


_JSON: dict[str, Any] = {}


def _json_table(name: str) -> Any:
    if name not in _JSON:
        from actuaryllm_mcp import default_root
        base = default_root() or Path(__file__).resolve().parents[2]
        _JSON[name] = json.loads((base / "data/tables" / name).read_text(encoding="utf-8"))
    return _JSON[name]


def _table() -> dict[str, dict[int, Decimal]]:
    global _TABLE
    if _TABLE is None:
        data = _json_table("trh2010_bakiye_omur.json")
        _TABLE = {sex: {int(a): Decimal(v) for a, v in data[sex].items()} for sex in ("erkek", "kadin")}
    return _TABLE


def _wage_rows() -> list[dict[str, Any]]:
    return [{**r, "_a": date.fromisoformat(r["baslangic"]), "_b": date.fromisoformat(r["bitis"])}
            for r in _json_table("asgari_ucret.json")["rows"]]


def _wage_at(when: date) -> dict[str, Any]:
    rows = _wage_rows()
    for r in rows:
        if r["_a"] <= when <= r["_b"]:
            return r
    raise InputError(f"Asgari ücret tablosu {rows[0]['baslangic']} – {rows[-1]['bitis']} arasını kapsar; {when} bu aralığın dışında.")


def _calculation_input_errors(fn: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    @wraps(fn)
    def wrapped(**args: Any) -> dict[str, Any]:
        try:
            return fn(**args)
        except (DecimalException, OverflowError) as exc:
            raise InputError("Tutar veya tarih hesaplama aralığının dışında.") from exc
    return wrapped


@_calculation_input_errors
def asgari_ucret(**args: Any) -> dict[str, Any]:
    """Tarih aralığındaki aylık asgari ücret dönemleri; çıktı doğrudan gelir_donemleri olarak verilebilir."""
    start = _date(args.get("baslangic"), "baslangic")
    end = _date(args["bitis"], "bitis") if args.get("bitis") is not None else start + timedelta(days=1)
    if end <= start:
        raise InputError("bitis baslangic'tan sonra olmalı.")
    agi = args.get("agi_dahil")
    if agi is not None and not isinstance(agi, bool):
        raise InputError("agi_dahil true ya da false olmalı.")
    if start < AGI_END and agi is None:
        raise InputError("Aralık 2022 öncesini kapsıyor: agi_dahil (true/false) zorunlu. Asgari geçim indirimi 2022'de kaldırıldı; "
                         "kararlarda gelire katılıp katılmayacağı konusunda açık kural bulunamadı.")
    _wage_at(start)
    _wage_at(end - timedelta(days=1))
    out, sources = [], []
    for r in _wage_rows():
        a, b = max(r["_a"], start), min(r["_b"] + timedelta(days=1), end)  # dönemler [a, b)
        if b > a:
            net = r["net_agi_dahil"] if agi and r["net_agi_dahil"] else r["net_agi_haric"]
            out.append({"baslangic": str(a), "bitis": str(b), "aylik_net": net, "aylik_brut": r["brut"]})
            sources.append({"baslangic": str(a), "bitis": str(b), "url": r["kaynak_url"]})
    meta = _json_table("asgari_ucret.json")
    agi_note = "yok (2022'den beri)" if start >= AGI_END else ("dahil" if agi else "hariç") + (
        " (yalnız 2022 öncesi dönemlerde; 2022'den beri AGİ yok)" if end > AGI_END else "")
    return {"gelir_donemleri": out, "kaynaklar": sources, "agi": agi_note,
            "kaynak": meta["source"], "erisim": meta["accessed"],
            "not": "bitis günü dahil değildir (gelir_donemleri ile aynı); 16 yaş üstü işçi asgari ücreti."}


def _default_pasif(args: dict[str, Any], hesap: date, notes: list[str], *, needed: bool) -> Decimal | None:
    if args.get("pasif_aylik_net") is not None:
        return _d(args["pasif_aylik_net"], "pasif_aylik_net", lo="0")
    if not needed:
        return None
    if hesap < AGI_END:
        raise InputError("pasif_aylik_net verilmedi ve hesap tarihi 2022 öncesi (AGİ dönemi): net asgari ücreti AGİ seçimiyle "
                         "asgari_ucret aracından alıp verin.")
    r = _wage_at(hesap)
    notes.append(f"Pasif dönem geliri verilmedi: hesap tarihindeki net asgari ücret {r['net_agi_haric']} TL "
                 f"({r['baslangic']} – {r['bitis']}) kullanıldı ({SOURCES['asgari']}).")
    return Decimal(r["net_agi_haric"])


def evlenme_ihtimali(yas: Any, cocuk_sayisi: int = 0) -> Decimal:
    """AYİM tablosu (dul kadın): yaş bandının oranı − 18 yaş altı çocuk başına 5 puan, sıfırın altına inmez; 0–1 arası döner.
    Kesirli yaş tamamlanmış yıla indirilir (40,5 → 36–40 bandı; kaynaklarda açık kural yok). 55 yaş üstü 0 (tablo 55'te biter)."""
    a = _d(yas, "yas", lo="0", hi="120")
    t = _json_table("ayim_evlenme_ihtimali.json")
    if a < t["kadin"][0]["yas_alt"]:
        raise InputError(f"AYİM tablosu {t['kadin'][0]['yas_alt']} yaşından başlar; evlenme_ihtimali_orani verin.")
    rate = Decimal(0)
    for r in t["kadin"]:
        if r["yas_alt"] <= int(a) <= r["yas_ust"]:
            rate = Decimal(str(r["oran"]))
    return max(rate - Decimal(t["cocuk_indirimi_puan"]) * cocuk_sayisi, Decimal(0)) / 100


def _d(value: Any, name: str, *, lo: str | None = None, hi: str | None = None) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        raise InputError(f"{name} sayı olmalı.")
    try:
        x = Decimal(str(value))
    except Exception as exc:
        raise InputError(f"{name} geçerli bir sayı değil.") from exc
    if not x.is_finite() or (lo is not None and x < Decimal(lo)) or (hi is not None and x > Decimal(hi)):
        raise InputError(f"{name} {lo}–{hi} aralığında olmalı.")
    return x


def _whole(value: Any, name: str, *, lo: str | None = None, hi: str | None = None) -> Decimal:
    x = _d(value, name, lo=lo, hi=hi)
    if x != x.to_integral_value():
        raise InputError(f"{name} tam sayı olmalı.")
    return x


def _bool_arg(args: dict[str, Any], name: str, default: bool = False) -> bool:
    value = args.get(name)
    if value is None:
        return default
    if type(value) is not bool:
        raise InputError(f"{name} true ya da false olmalı.")
    return value


def _date(value: Any, name: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise InputError(f"{name} YYYY-AA-GG biçiminde tarih olmalı.") from exc


def _sex(value: Any) -> str:
    if value not in ("erkek", "kadin"):
        raise InputError("cinsiyet 'erkek' ya da 'kadin' olmalı.")
    return value


def _age(birth: date, when: date) -> Decimal:
    return Decimal((when - birth).days) / AGE_DAYS


def bakiye_omur(yas: Any, cinsiyet: str) -> Decimal:
    """TRH 2010; kesirli yaşta doğrusal ara değer; 97 yaş üstünde 97 değeri."""
    a = _d(yas, "yas", lo="0", hi="120")
    t = _table()[_sex(cinsiyet)]
    if a >= 97:
        return t[97]
    lo = int(a)
    return t[lo] - (a - lo) * (t[lo] - t[lo + 1])


def _omur(args: dict[str, Any], yas: Decimal, sex: str) -> Decimal:
    """TRH 2010; taleple bağlılık (ör. PMF 1931 talebi) için bakiye_omur_yil elle verilebilir."""
    if args.get("bakiye_omur_yil") is not None:
        return _d(args["bakiye_omur_yil"], "bakiye_omur_yil", lo="0", hi="120")
    return bakiye_omur(yas, sex)


def _plus_years(d: date, years: Decimal) -> date:
    return d + timedelta(days=int((years * AGE_DAYS).to_integral_value(ROUND_HALF_UP)))


def _birthday(birth: date, age: int) -> date:
    try:
        return birth.replace(year=birth.year + age)
    except ValueError:  # 29 Şubat
        return birth.replace(year=birth.year + age, day=28)


def _checked_birthday(birth: date, age: int) -> date:
    if birth.year + age > date.max.year:
        raise OverflowError("Takvim yılı aralık dışında.")
    return _birthday(birth, age)


def _money(x: Decimal) -> str:
    return str(x.quantize(CENT, ROUND_HALF_UP))


def _known_income(periods: Any, start: date, end: date) -> list[tuple[date, date, Decimal]]:
    """Bilinen dönem gelir dilimleri; [start, end) aralığını boşluksuz kaplamalı."""
    if not isinstance(periods, list) or (not periods and start != end):
        raise InputError("gelir_donemleri boş olmayan liste olmalı: [{baslangic, bitis, aylik_net}].")
    rows = []
    for p in periods:
        if not isinstance(p, dict):
            raise InputError("gelir_donemleri öğeleri nesne olmalı.")
        a = _date(p.get("baslangic"), "baslangic")
        b = _date(p.get("bitis"), "bitis")
        if b <= a:
            raise InputError("gelir_donemleri bitişi başlangıcından sonra olmalı.")
        rows.append((a, b, _d(p.get("aylik_net"), "aylik_net", lo="0")))
    rows.sort()
    for (_, previous_end, _), (current_start, _, _) in zip(rows, rows[1:]):
        if current_start < previous_end:
            raise InputError("gelir_donemleri çakışan veya yinelenen kayıt içeriyor.")
    cur = start
    out = []
    for a, b, w in rows:
        if a > cur:
            raise InputError(f"gelir_donemleri {cur} tarihinden itibaren boşluk bırakıyor.")
        a2, b2 = max(a, cur), min(b, end)
        if b2 > a2:
            out.append((a2, b2, w))
            cur = b2
    if cur < end:
        raise InputError(f"gelir_donemleri {end} tarihine kadar uzanmalı (son: {cur}).")
    return out


def _future_segments(start: date, aktif_end: date, life_end: date, son: Decimal, pasif: Decimal | None,
                     artis: Decimal, iskonto: Decimal) -> list[dict[str, Any]]:
    """Hesap tarihinden ömür sonuna dilimler. t. yıl = hesap tarihinin (t-1). ve t. yıldönümü arası; katsayı ((1+a)/(1+i))^t.
    Aktif dönem sonu yılın içine düşerse o yıl iki dilime bölünür, ikisi de aynı t katsayısını alır."""
    out, ratio, t = [], (1 + artis) / (1 + iskonto), 1
    year_start = start
    while year_start < life_end:
        anniversary = _checked_birthday(start, t)
        year_end = min(anniversary, life_end)
        points = [year_start] + ([aktif_end] if year_start < aktif_end < year_end else []) + [year_end]
        for a, b in zip(points, points[1:]):
            donem = "aktif" if a < aktif_end else "pasif"
            aylik = son if donem == "aktif" else pasif
            if aylik is None:
                continue
            full = a == year_start and b == anniversary  # tam yıl dilimi: artık yılda da 1 yıl (Uzman B incelemesi)
            years = Decimal(1) if full else Decimal((b - a).days) / YEAR_DAYS
            out.append({"baslangic": a, "bitis": b, "donem": donem, "yil": years, "aylik": aylik,
                        "katsayi": ratio ** t, "tutar": aylik * 12 * years * ratio ** t})
        year_start, t = year_end, t + 1
    return out


def _reductions(gross: Decimal, kusur: Decimal, hatir: Decimal, muterafik: Decimal, sgk: Decimal, onceki: Decimal) -> list[dict]:
    steps, x = [{"adim": "gerçek zarar", "tutar": gross}], gross
    for name, rate in (("sorumlu tarafın kusur oranı", kusur), ("hatır taşıması indirimi", hatir),
                       ("müterafik kusur indirimi", muterafik)):
        if name.startswith("sorumlu"):
            x = x * rate
        elif rate:
            x = x * (1 - rate)
        steps.append({"adim": f"{name} ({rate})", "tutar": x})
    for name, amount in (("rücuya tabi SGK peşin sermaye değeri", sgk), ("güncellenmiş önceki ödemeler", onceki)):
        if amount:
            x = x - amount
            steps.append({"adim": f"− {name}", "tutar": x})
    if x < 0:
        x = Decimal(0)
        steps.append({"adim": "eksiye düşmez", "tutar": x})
    return steps


def _common(args: dict[str, Any]) -> dict[str, Decimal]:
    return {
        "artis": _d(args.get("artis_orani", "0.10"), "artis_orani", lo="0", hi="1"),
        "iskonto": _d(args.get("iskonto_orani", "0.10"), "iskonto_orani", lo="0", hi="1"),
        "aktif_yas": _whole(args.get("aktif_donem_sonu_yasi", 60), "aktif_donem_sonu_yasi", lo="1", hi="100"),
        "kusur": _d(args.get("sorumlu_kusur_orani", 1), "sorumlu_kusur_orani", lo="0", hi="1"),
        "hatir": _d(args.get("hatir_indirimi", 0), "hatir_indirimi", lo="0", hi="1"),
        "muterafik": _d(args.get("muterafik_kusur_indirimi", 0), "muterafik_kusur_indirimi", lo="0", hi="1"),
    }


@_calculation_input_errors
def is_goremezlik(**args: Any) -> dict[str, Any]:
    """Sürekli (ve isteğe bağlı geçici) iş göremezlik tazminatı."""
    c = _common(args)
    sex = _sex(args.get("cinsiyet"))
    birth = _date(args.get("dogum_tarihi"), "dogum_tarihi")
    kaza = _date(args.get("kaza_tarihi"), "kaza_tarihi")
    hesap = _date(args.get("hesap_tarihi"), "hesap_tarihi")
    if not birth < kaza <= hesap:
        raise InputError("Tarih sırası doğum < kaza ≤ hesap olmalı.")
    oran = _d(args.get("surekli_maluliyet_orani"), "surekli_maluliyet_orani", lo="0", hi="1")
    gecici = int(_whole(args.get("gecici_is_goremezlik_gun", 0), "gecici_is_goremezlik_gun", lo="0", hi="36500"))
    son = _d(args.get("son_aylik_net"), "son_aylik_net", lo="0")
    calisiyor = _bool_arg(args, "kaza_tarihinde_calisiyor", default=False)
    yas = _age(birth, kaza)
    if _years(birth, kaza) < 18 and gecici and not calisiyor:
        raise InputError("Kaza tarihinde 18 yaşından küçük ve çalışmayan kişi için geçici iş göremezlik zararı doğmaz (4. HD); "
                         "çalışıyorsa kaza_tarihinde_calisiyor=true verin.")
    omur = _omur(args, yas, sex)
    life_end = _plus_years(kaza, omur)
    aktif_end = _checked_birthday(birth, int(c["aktif_yas"]))
    extra: list[str] = []
    pasif = _default_pasif(args, hesap, extra, needed=max(hesap, aktif_end) < life_end)
    rows = []
    gecici_end = min(kaza + timedelta(days=gecici), hesap)
    for a, b, w in _known_income(args.get("gelir_donemleri"), kaza, hesap):
        for s, e, r, label in ((a, min(b, gecici_end), Decimal(1), "geçici iş göremezlik (%100)"),
                               (max(a, gecici_end), b, oran, "bilinen dönem")):
            if e > s:
                rows.append({"baslangic": s, "bitis": e, "donem": label, "aylik": w, "oran": r,
                             "tutar": w * 12 * Decimal((e - s).days) / YEAR_DAYS * r})
    future = _future_segments(hesap, aktif_end, life_end, son, pasif, c["artis"], c["iskonto"])
    for f in future:
        f["oran"] = oran
        f["tutar"] = f["tutar"] * oran
    gross = sum((r["tutar"] for r in rows + future), Decimal(0))
    sgk_oran = _d(args.get("sgk_mahsup_orani", 1), "sgk_mahsup_orani", lo="0", hi="1")
    steps = _reductions(gross, c["kusur"], c["hatir"], c["muterafik"],
                        _d(args.get("sgk_pesin_sermaye_degeri", 0), "sgk_pesin_sermaye_degeri", lo="0") * sgk_oran,
                        _d(args.get("onceki_odemeler_guncel", 0), "onceki_odemeler_guncel", lo="0"))
    life_source = "girdi" if args.get("bakiye_omur_yil") is not None else "TRH 2010"
    life_method = "elle verilen bakiye ömür" if life_source == "girdi" else life_source
    return {
        "yontem": f"Yargıtay uygulaması: {life_method} + progresif rant (bilirkişi raporu yerine geçmez)",
        "kaza_tarihindeki_yas": str(yas.quantize(CENT)), "bakiye_omur_yil": str(omur.quantize(CENT)),
        "bakiye_omur_kaynagi": life_source,
        "omur_sonu": str(life_end), "aktif_donem_sonu": str(aktif_end),
        "bilinen_donem": [_fmt(r) for r in rows], "bilinmeyen_donem": [_fmt(f) for f in future],
        "ozet": {"bilinen_donem": _money(sum((r["tutar"] for r in rows), Decimal(0))),
                 "bilinmeyen_aktif": _money(sum((f["tutar"] for f in future if f["donem"] == "aktif"), Decimal(0))),
                 "bilinmeyen_pasif": _money(sum((f["tutar"] for f in future if f["donem"] == "pasif"), Decimal(0)))},
        "indirimler": [{"adim": s["adim"], "tutar": _money(s["tutar"])} for s in steps],
        "tazminat": _money(steps[-1]["tutar"]),
        "varsayimlar": _assumptions(c, ["trh2010", "kaza_yasi", "bilinen", "progresif", "aktif60", "indirim_sirasi", "sgk"],
                                    manual_life=life_source == "girdi") + extra,
    }


def _fmt(r: dict[str, Any]) -> dict[str, Any]:
    out = {"baslangic": str(r["baslangic"]), "bitis": str(r["bitis"]), "donem": r["donem"], "aylik_net": str(r["aylik"]),
           "tutar": _money(r["tutar"])}
    if "katsayi" in r:
        out["progresif_katsayi"] = str(r["katsayi"].quantize(Decimal("0.000001")))
    if "oran" in r:
        out["oran"] = str(r["oran"])
    if "pay" in r:
        out["pay"] = str(r["pay"].quantize(Decimal("0.000001")))
    return out


def _assumptions(c: dict[str, Decimal], keys: list[str], *, manual_life: bool = False) -> list[str]:
    if manual_life:
        keys = [k for k in keys if k not in ("trh2010", "kaza_yasi")]
    out = [SOURCES[k] for k in keys]
    if c["artis"] != Decimal("0.10") or c["iskonto"] != Decimal("0.10"):
        out.append(f"Artış {c['artis']} ve iskonto {c['iskonto']} varsayılandan (%10/%10) farklı verildi.")
    if c["aktif_yas"] != 60:
        out.append(f"Aktif dönem sonu {c['aktif_yas']} yaş verildi (varsayılan 60).")
    out.append("18 yaş eşiği tamamlanmış takvim yaşıyla belirlenir.")
    out.append("TRH 2010 kesirli yaşı için yıl 365,25 gündür.")
    out.append("Süre hesabında yıl 365 gün; tutarlar kuruşa yuvarlandı.")
    if manual_life:
        out.append("Bakiye ömür kullanıcı girdisinden alındı.")
    return out


@_calculation_input_errors
def destekten_yoksun_kalma(**args: Any) -> dict[str, Any]:
    """Destekten yoksun kalma tazminatı; hak sahibi başına."""
    c = _common(args)
    sex = _sex(args.get("destek_cinsiyet"))
    birth = _date(args.get("destek_dogum_tarihi"), "destek_dogum_tarihi")
    olum = _date(args.get("olum_tarihi"), "olum_tarihi")
    hesap = _date(args.get("hesap_tarihi"), "hesap_tarihi")
    if not birth < olum <= hesap:
        raise InputError("Tarih sırası doğum < ölüm ≤ hesap olmalı.")
    if "pasif_donem_destegi" not in args or type(args["pasif_donem_destegi"]) is not bool:
        raise InputError("pasif_donem_destegi zorunlu (true/false): kararlarda destekten yoksun kalmada pasif dönem için açık kural bulunamadı.")
    pasif_donem = args["pasif_donem_destegi"]
    son = _d(args.get("son_aylik_net"), "son_aylik_net", lo="0")
    yas_olum = _age(birth, olum)
    omur = _omur(args, yas_olum, sex)
    life_end = _plus_years(olum, omur)
    gelir_bas = None
    if _years(birth, olum) < 18:
        if "destek_gelir_baslangic_yasi" not in args:
            raise InputError("Destek ölüm tarihinde 18 yaşından küçük: destek_gelir_baslangic_yasi zorunlu (4. HD: kazanç elde edeceği yaş, "
                             "kural olarak 18) ve yetistirme_gideri_indirimi verilebilir (4. HD uygulaması %5).")
        gelir_bas = _checked_birthday(birth, int(_whole(args["destek_gelir_baslangic_yasi"], "destek_gelir_baslangic_yasi", lo="0", hi="30")))
    elif args.get("destek_gelir_baslangic_yasi") is not None:
        _whole(args["destek_gelir_baslangic_yasi"], "destek_gelir_baslangic_yasi")
    aktif_end = _checked_birthday(birth, int(c["aktif_yas"]))
    extra: list[str] = []
    yas_ref = args.get("evlenme_yas_tarihi", "hesap")
    if yas_ref not in ("hesap", "olum"):
        raise InputError("evlenme_yas_tarihi 'hesap' (rapor tarihi; 4. HD 920837400, HGK 2019/979) ya da 'olum' (olay tarihi; eski 17. HD) olmalı.")
    people = _beneficiaries(args.get("hak_sahipleri"), olum, life_end, hesap if yas_ref == "hesap" else olum, extra)
    passive_start = max(hesap, aktif_end, gelir_bas or hesap)
    needs_passive = any(max(passive_start, p["baslangic"]) < p["bitis"]
                        for p in people if not p["varsayimsal"])
    pasif = _default_pasif(args, hesap, extra, needed=needs_passive) if pasif_donem else None
    income = [{"baslangic": a, "bitis": b, "donem": "bilinen dönem", "aylik": w, "katsayi": Decimal(1),
               "tutar": w * 12 * Decimal((b - a).days) / YEAR_DAYS} for a, b, w in _known_income(args.get("gelir_donemleri"), olum, hesap)]
    income += _future_segments(hesap, aktif_end, life_end, son, pasif, c["artis"], c["iskonto"])
    if gelir_bas:  # küçük destek: kazanç başlangıcından önceki dilimler düşer
        income = [{**x, "baslangic": max(x["baslangic"], gelir_bas),
                   "tutar": x["tutar"] * Decimal((x["bitis"] - max(x["baslangic"], gelir_bas)).days) / Decimal((x["bitis"] - x["baslangic"]).days)}
                  for x in income if x["bitis"] > gelir_bas]
    yetistirme = _d(args.get("yetistirme_gideri_indirimi", 0), "yetistirme_gideri_indirimi", lo="0", hi="1")
    # Ana-baba payı ölüm tarihindeki pay birimiyle sabitlenir; çocuklar çıkınca boşalan pay ana-babaya gitmez.
    # Ana-baba payı: ana-baba birimi / (o ana kadar katılmış herkesin birimi). Çocuk çıkınca payı artmaz (17. HD);
    # varsayımsal eş/çocuk eklendikçe azalır (4. HD: genç desteğin ileride evlenme ve çocuk sahibi olma ihtimali).
    def parents_total(at: date) -> Decimal:
        joined = [p for p in people if p["baslangic"] <= at]
        n_par = sum(1 for p in joined if p["tip"] in ("anne", "baba"))
        return Decimal(n_par) / Decimal(2 + sum(2 if p["tip"] == "es" else 1 for p in joined)) if n_par else Decimal(0)
    totals = {p["etiket"]: Decimal(0) for p in people}
    detail = {p["etiket"]: [] for p in people}
    for seg in _split(income, sorted({p["bitis"] for p in people} | {p["baslangic"] for p in people})):
        mid = seg["baslangic"]
        active = [p for p in people if p["baslangic"] <= mid < p["bitis"]]
        parents = [p for p in active if p["tip"] in ("anne", "baba")]
        pt = parents_total(mid) if parents else Decimal(0)
        rest = Decimal(1) - pt
        units = 2 + sum(2 if p["tip"] == "es" else 1 for p in active if p["tip"] not in ("anne", "baba"))
        for p in active:
            share = (pt / Decimal(len(parents)) if p["tip"] in ("anne", "baba")
                     else rest * Decimal(2 if p["tip"] == "es" else 1) / Decimal(units))
            amount = seg["tutar"] * share
            totals[p["etiket"]] += amount
            detail[p["etiket"]].append({**seg, "pay": share, "tutar": amount})
    sgk = args.get("sgk_pesin_sermaye_degeri")
    onceki = args.get("onceki_odemeler_guncel")
    sgk = {} if sgk is None else sgk
    onceki = {} if onceki is None else onceki
    if not isinstance(sgk, dict) or not isinstance(onceki, dict):
        raise InputError("sgk_pesin_sermaye_degeri ve onceki_odemeler_guncel {etiket: tutar} nesnesi olmalı.")
    labels = {p["etiket"] for p in people if not p["varsayimsal"]}
    for name, amounts in (("sgk_pesin_sermaye_degeri", sgk), ("onceki_odemeler_guncel", onceki)):
        if amounts.keys() - labels:
            raise InputError(f"{name}: yalnız gerçek hak sahibi etiketleri kullanılabilir.")
    results, grand = [], Decimal(0)
    for p in [q for q in people if not q["varsayimsal"]]:
        gross = totals[p["etiket"]]
        evl = p["evlenme"] if p["tip"] == "es" else Decimal(0)
        gross_after = gross * (1 - evl)
        if yetistirme and p["tip"] in ("anne", "baba"):
            gross_after = gross_after * (1 - yetistirme)
        steps = _reductions(gross_after, c["kusur"], c["hatir"], c["muterafik"],
                            _d(sgk.get(p["etiket"], 0), "sgk_pesin_sermaye_degeri", lo="0"),
                            _d(onceki.get(p["etiket"], 0), "onceki_odemeler_guncel", lo="0"))
        if evl or (yetistirme and p["tip"] in ("anne", "baba")):
            label = f"evlenme ihtimali indirimi ({evl})" if evl else f"yetiştirme gideri indirimi ({yetistirme})"
            steps.insert(1, {"adim": label, "tutar": gross_after})
            steps[0] = {"adim": "gerçek zarar (indirimsiz)", "tutar": gross}
        grand += steps[-1]["tutar"]
        results.append({"etiket": p["etiket"], "tip": p["tip"], "destek_bitis": str(p["bitis"]),
                        "dilimler": [_fmt(r) for r in detail[p["etiket"]]],
                        "indirimler": [{"adim": s["adim"], "tutar": _money(s["tutar"])} for s in steps],
                        "tazminat": _money(steps[-1]["tutar"])})
    keys = ["trh2010", "kaza_yasi", "bilinen", "progresif", "aktif60", "pay", "cocuk_yas", "ana_baba", "indirim_sirasi", "sgk"]
    life_source = "girdi" if args.get("bakiye_omur_yil") is not None else "TRH 2010"
    notes = _assumptions(c, keys, manual_life=life_source == "girdi")
    notes.append("Pasif dönem desteği: " + ("var (girdi)" if pasif_donem else "yok (girdi)") + "; kararlarda açık kural bulunamadı.")
    notes += extra
    if any(p["varsayimsal"] for p in people):
        notes.append("Varsayımsal hak sahipleri (ileride evlenme/çocuk) paylara katıldı, tazminat almadı (4. HD: genç desteklerde azalan pay).")
    else:
        notes.append("Genç/bekar desteklerde 4. HD ana-baba payının yıllara göre azalmasını arar: varsayımsal eş/çocuk (varsayimsal=true, baslangic_tarihi) ekleyin.")
    life_method = "elle verilen bakiye ömür" if life_source == "girdi" else life_source
    return {"yontem": f"Yargıtay uygulaması: {life_method} + progresif rant + pay sistemi (bilirkişi raporu yerine geçmez)",
            "olum_tarihindeki_yas": str(_age(birth, olum).quantize(CENT)), "bakiye_omur_yil": str(omur.quantize(CENT)),
            "bakiye_omur_kaynagi": life_source,
            "omur_sonu": str(life_end), "aktif_donem_sonu": str(aktif_end), "hak_sahipleri": results,
            "toplam_tazminat": _money(grand), "varsayimlar": notes}


def _years(birth: date, when: date) -> int:
    """Takvime göre tamamlanmış yaş (doğum gününde artar)."""
    return when.year - birth.year - ((when.month, when.day) < (birth.month, birth.day))


def _marriage_default(it: dict[str, Any], items: list[Any], ref: date, olum: date, notes: list[str]) -> Decimal:
    """Eş için evlenme ihtimali verilmediyse AYİM tablosu (yalnız kadın; erkek sütunu doğrulanamadı).
    Yaş ve çocuk yaşı takvime göre tamamlanmış yıldır. Ölüm tarihi esas alınınca ölümden sonra doğan (ana rahmindeki) gerçek
    çocuk da sayılır; hesap tarihi esas alınınca o tarihten sonra doğan çocuk sayılmaz."""
    if _sex(it.get("cinsiyet")) != "kadin":
        raise InputError("Erkek eş için evlenme_ihtimali_orani zorunlu: AYİM tablosunun yalnız kadın sütunu doğrulandı.")
    yas = _years(_date(it.get("dogum_tarihi"), "dogum_tarihi"), ref)
    kids = 0
    for k in items:
        if isinstance(k, dict) and k.get("tip") == "cocuk" and k.get("varsayimsal") is not True:
            kb = _date(k.get("dogum_tarihi"), "dogum_tarihi")
            if (kb <= ref and _years(kb, ref) < 18) or (kb > ref and ref == olum):
                kids += 1
    rate = evlenme_ihtimali(yas, kids)
    notes.append(f"Eşin evlenme ihtimali verilmedi: AYİM tablosu, {ref} tarihinde tamamlanmış yaş {yas}, 18 yaş altı "
                 f"{kids} çocuk → {rate} ({SOURCES['ayim']}). Yöresel örf ve adet, sağlık, ekonomik durum mahkeme takdiridir.")
    return rate


def _beneficiaries(items: Any, olum: date, life_end: date, yas_ref: date | None = None,
                   notes: list[str] | None = None) -> list[dict[str, Any]]:
    if not isinstance(items, list) or not items:
        raise InputError("hak_sahipleri boş olmayan liste olmalı.")
    out, labels = [], set()
    for it in items:
        if not isinstance(it, dict) or it.get("tip") not in ("es", "cocuk", "anne", "baba"):
            raise InputError("Her hak sahibi {etiket, tip: es|cocuk|anne|baba, cinsiyet, dogum_tarihi, ...} olmalı.")
        label = str(it.get("etiket") or f"{it['tip']}{len(out) + 1}")
        if label in labels:
            raise InputError(f"Tekrarlanan etiket: {label}")
        labels.add(label)
        sex = _sex(it.get("cinsiyet"))
        birth = _date(it.get("dogum_tarihi"), "dogum_tarihi")
        yuksek_ogrenim = _bool_arg(it, "yuksek_ogrenim", default=False)
        hyp = _bool_arg(it, "varsayimsal", default=False)
        ref = _date(it["baslangic_tarihi"], "baslangic_tarihi") if it.get("baslangic_tarihi") else olum
        own_end = _plus_years(olum, bakiye_omur(max(_age(birth, olum), Decimal(0)), sex)) if birth < olum else _plus_years(ref, Decimal(80))
        if it["tip"] == "cocuk":
            default = 25 if yuksek_ogrenim else (18 if sex == "erkek" else 22)
            limit = int(_whole(it.get("destek_bitis_yasi", default), "destek_bitis_yasi", lo="0", hi="100"))
            end = min(_checked_birthday(birth, limit), life_end)
        else:
            end = min(own_end, life_end)
        if it.get("destek_bitis_yasi") is not None and it["tip"] != "cocuk":
            _whole(it["destek_bitis_yasi"], "destek_bitis_yasi")
        if it.get("evlenme_ihtimali_orani") is not None or it["tip"] != "es" or hyp:
            evl = _d(it.get("evlenme_ihtimali_orani", 0), "evlenme_ihtimali_orani", lo="0", hi="1")
        else:
            evl = _marriage_default(it, items, yas_ref or olum, olum, notes if notes is not None else [])
        start = _date(it["baslangic_tarihi"], "baslangic_tarihi") if it.get("baslangic_tarihi") else olum
        if hyp and start <= olum:
            raise InputError(f"{label}: varsayımsal hak sahibinin baslangic_tarihi ölüm tarihinden sonra olmalı.")
        if not hyp and start != olum:
            raise InputError(f"{label}: baslangic_tarihi yalnız varsayımsal hak sahiplerinde verilir.")
        out.append({"etiket": label, "tip": it["tip"], "baslangic": start, "bitis": max(end, start), "evlenme": evl, "varsayimsal": hyp})
    if sum(p["tip"] == "es" for p in out) > 1:  # varsayımsal eş de sayılır
        raise InputError("En çok bir eş olabilir.")
    return out


def _split(segments: list[dict[str, Any]], cuts: list[date]) -> list[dict[str, Any]]:
    """Gelir dilimlerini hak sahibi bitiş tarihlerinde böler (tutar gün oranıyla)."""
    out = []
    for s in segments:
        points = [s["baslangic"]] + [c for c in cuts if s["baslangic"] < c < s["bitis"]] + [s["bitis"]]
        total = Decimal((s["bitis"] - s["baslangic"]).days)
        for a, b in zip(points, points[1:]):
            out.append({**s, "baslangic": a, "bitis": b, "tutar": s["tutar"] * Decimal((b - a).days) / total})
    return out


def _rate_periods(periods: Any, start: date, end: date) -> list[tuple[date, date, Decimal]]:
    """[start, end) aralığını boşluksuz ve örtüşmesiz kaplayan yıllık basit faiz dönemleri."""
    if not isinstance(periods, list) or (not periods and start != end):
        raise InputError("oran_donemleri boş olmayan liste olmalı: [{baslangic, bitis, yillik_faiz_orani}].")
    rows = []
    for p in periods:
        if not isinstance(p, dict) or set(p) - {"baslangic", "bitis", "yillik_faiz_orani"}:
            raise InputError("oran_donemleri öğeleri {baslangic, bitis, yillik_faiz_orani} nesnesi olmalı.")
        a = _date(p.get("baslangic"), "baslangic")
        b = _date(p.get("bitis"), "bitis")
        if b <= a:
            raise InputError("oran_donemleri bitişi başlangıcından sonra olmalı.")
        rows.append((a, b, _d(p.get("yillik_faiz_orani"), "yillik_faiz_orani", lo="0", hi="10")))
    rows.sort()
    for (_, prev_end, _), (cur_start, _, _) in zip(rows, rows[1:]):
        if cur_start < prev_end:
            raise InputError("oran_donemleri çakışan veya yinelenen kayıt içeriyor.")
    if start == end:
        return []
    cur = start
    out = []
    for a, b, r in rows:
        if a > cur:
            raise InputError(f"oran_donemleri {cur} tarihinden itibaren boşluk bırakıyor.")
        a2, b2 = max(a, cur), min(b, end)
        if b2 > a2:
            out.append((a2, b2, r))
            cur = b2
    if cur < end:
        raise InputError(f"oran_donemleri {end} tarihine kadar uzanmalı (son: {cur}).")
    return out


def _statutory_periods(start: date, end: date) -> list[tuple[date, date, Decimal, str]]:
    """[start, end) aralığının kanuni faiz dilimleri; tablo dışındaki gün için oran tahmin edilmez."""
    if start == end:
        return []
    rows = [(date.fromisoformat(r["baslangic"]), date.fromisoformat(r["bitis"]) + timedelta(days=1),
             Decimal(r["yillik_faiz_orani"]), r["dayanak"]) for r in _json_table("kanuni_faiz.json")["rows"]]
    first, last = rows[0][0], rows[-1][1]
    if start < first or end > last:
        raise InputError(f"Kanuni faiz tablosu {first} ile {last - timedelta(days=1)} arasını (son gün dahil) kapsar; {start}–{end} "
                         "aralığının dışarıda kalan günleri için oran tahmin edilmez. Resmî oranı bulup oran_donemleri ile verin.")
    return [(max(a, start), min(b, end), rate, basis) for a, b, rate, basis in rows if a < end and b > start]


@_calculation_input_errors
def odeme_guncelle(**args: Any) -> dict[str, Any]:
    """Hesap öncesi yapılan kısmi ödemeleri basit faizle hesap tarihine günceller (onceki_odemeler_guncel girdisi üretir)."""
    hesap = _date(args.get("hesap_tarihi"), "hesap_tarihi")
    yillik_gun_raw = args.get("yillik_gun")
    yillik_gun = 365 if yillik_gun_raw is None else int(_whole(yillik_gun_raw, "yillik_gun", lo="360", hi="366"))
    if yillik_gun not in (360, 365):
        raise InputError("yillik_gun yalnız 365 (varsayılan) veya 360 olabilir.")
    items = args.get("odemeler")
    if not isinstance(items, list) or not 1 <= len(items) <= 500:
        raise InputError("odemeler 1–500 öğeli liste olmalı.")
    allowed_keys = {"odeme_tarihi", "tutar", "yillik_faiz_orani", "oran_donemleri", "kanuni_faiz", "etiket"}
    statutory_used = manual_used = False
    rows_out = []
    total_principal = Decimal(0)
    total_interest = Decimal(0)
    by_label: dict[str, Decimal] = {}
    for idx, item in enumerate(items):
        if not isinstance(item, dict) or set(item) - allowed_keys:
            raise InputError(f"odemeler[{idx}]: izinli alanlar odeme_tarihi, tutar, yillik_faiz_orani, oran_donemleri, kanuni_faiz, etiket.")
        pay_date = _date(item.get("odeme_tarihi"), "odeme_tarihi")
        if pay_date > hesap:
            raise InputError("odeme_tarihi hesap_tarihi'nden sonra olamaz.")
        principal = _d(item.get("tutar"), "tutar", lo="0").quantize(CENT, ROUND_HALF_UP)
        if principal <= 0:
            raise InputError("tutar pozitif olmalı.")
        label = item.get("etiket")
        if label is not None and (not isinstance(label, str) or not label.strip()):
            raise InputError("etiket boş olmayan dizgi ya da null olmalı.")
        label = label.strip() if isinstance(label, str) else None
        has_single = item.get("yillik_faiz_orani") is not None
        has_periods = item.get("oran_donemleri") is not None
        statutory = item.get("kanuni_faiz")
        if statutory is not None and not isinstance(statutory, bool):
            raise InputError("kanuni_faiz true, false ya da null olmalı.")
        if has_single + has_periods + bool(statutory) != 1:
            raise InputError("Her ödeme için yillik_faiz_orani, oran_donemleri veya kanuni_faiz=true seçeneklerinden tam biri verilmelidir.")
        statutory_used |= bool(statutory)
        manual_used |= not statutory
        days = (hesap - pay_date).days
        slices = []
        raw_interest = Decimal(0)
        if has_single:
            rate = _d(item["yillik_faiz_orani"], "yillik_faiz_orani", lo="0", hi="10")
            raw_interest = principal * rate * Decimal(days) / Decimal(yillik_gun)
            if days > 0:
                slices.append({"baslangic": str(pay_date), "bitis": str(hesap), "gun": days,
                               "yillik_faiz_orani": str(rate), "faiz": _money(raw_interest)})
        else:
            periods = (_statutory_periods(pay_date, hesap) if statutory
                       else [(*p, None) for p in _rate_periods(item["oran_donemleri"], pay_date, hesap)])
            for a, b, rate, basis in periods:
                seg_days = (b - a).days
                seg_int = principal * rate * Decimal(seg_days) / Decimal(yillik_gun)
                raw_interest += seg_int
                slices.append({"baslangic": str(a), "bitis": str(b), "gun": seg_days,
                               "yillik_faiz_orani": str(rate), "faiz": _money(seg_int),
                               **({"dayanak": basis} if basis else {})})
        interest = raw_interest.quantize(CENT, ROUND_HALF_UP)
        updated = principal + interest
        total_principal += principal
        total_interest += interest
        if label is not None:
            by_label[label] = by_label.get(label, Decimal(0)) + updated
        rows_out.append({
            "etiket": label,
            "odeme_tarihi": str(pay_date),
            "gun": days,
            "anapara": _money(principal),
            "faiz": _money(interest),
            "guncel_tutar": _money(updated),
            "dilimler": slices,
        })
    total_updated = total_principal + total_interest
    notes = [
        f"Basit faiz uygulandı (anapara × yıllık_oran × gün / {yillik_gun}); faize faiz yürütülmedi ({SOURCES['faiz_guncelleme']}).",
    ]
    if statutory_used:
        notes.append(f"kanuni_faiz=true olan ödemelerde oranlar tablodan alındı: {SOURCES['kanuni_faiz']}. Sözleşmeyle oran belirlenmişse "
                     "ya da ticari avans faizi uygulanacaksa bu seçeneği kullanmayın; oranı elle verin.")
    if manual_used:
        notes.append("Faiz oranları kullanıcı girdisidir; uygulanacak faiz türünü (kanuni faiz / ticari avans faizi) uyuşmazlık niteliğine ve 3095 s. Kanun dönem oranlarına göre doğrulayın.")
    return {
        "hesap_tarihi": str(hesap),
        "yillik_gun": yillik_gun,
        "odemeler": rows_out,
        "toplam_anapara": _money(total_principal),
        "toplam_faiz": _money(total_interest),
        "toplam_guncel": _money(total_updated),
        "etiket_toplamlari": {k: _money(v) for k, v in by_label.items()},
        "varsayimlar": notes,
    }


@_calculation_input_errors
def police_teminat_limiti(**args: Any) -> dict[str, Any]:
    """Poliçe muafiyeti, kişi başı limit ve KTK m.96 kaza başı garame (orantılı) teminat limiti dağılımı."""
    raw_claims = args.get("talepler")
    if not isinstance(raw_claims, list) or not 1 <= len(raw_claims) <= 200:
        raise InputError("talepler 1–200 öğeli liste olmalı: [{etiket, tutar}].")
    kisi_limit = (_d(args["kisi_basi_limit"], "kisi_basi_limit", lo="0").quantize(CENT, ROUND_HALF_UP)
                  if args.get("kisi_basi_limit") is not None else None)
    kaza_limit = (_d(args["kaza_basi_limit"], "kaza_basi_limit", lo="0").quantize(CENT, ROUND_HALF_UP)
                  if args.get("kaza_basi_limit") is not None else None)
    if kisi_limit is None and kaza_limit is None:
        raise InputError("kisi_basi_limit veya kaza_basi_limit alanlarından en az biri verilmelidir.")
    onceki = (_d(args["onceki_limit_kullanim"], "onceki_limit_kullanim", lo="0").quantize(CENT, ROUND_HALF_UP)
              if args.get("onceki_limit_kullanim") is not None else Decimal(0))
    if onceki > 0 and kaza_limit is None:
        raise InputError("onceki_limit_kullanim yalnız kaza_basi_limit verildiğinde kullanılabilir.")
    muafiyet = (_d(args["muafiyet"], "muafiyet", lo="0").quantize(CENT, ROUND_HALF_UP)
                if args.get("muafiyet") is not None else Decimal(0))
    seen_labels: set[str] = set()
    claims = []
    for idx, item in enumerate(raw_claims):
        if not isinstance(item, dict) or set(item) != {"etiket", "tutar"}:
            raise InputError(f"talepler[{idx}]: yalnız etiket ve tutar alanları bekleniyor.")
        label = item.get("etiket")
        if not isinstance(label, str) or not label.strip():
            raise InputError(f"talepler[{idx}].etiket boş olmayan dizgi olmalı.")
        label = label.strip()
        if label in seen_labels:
            raise InputError(f"Tekrarlanan etiket: {label}")
        seen_labels.add(label)
        tutar = _d(item.get("tutar"), "tutar", lo="0").quantize(CENT, ROUND_HALF_UP)
        after_ded = max(Decimal(0), tutar - muafiyet)
        capped = min(after_ded, kisi_limit) if kisi_limit is not None else after_ded
        claims.append({"etiket": label, "talep": tutar, "muafiyet_sonrasi": after_ded, "kisi_limiti_sonrasi": capped})
    total_claim = sum((c["talep"] for c in claims), Decimal(0))
    total_capped = sum((c["kisi_limiti_sonrasi"] for c in claims), Decimal(0))
    remaining_agg = max(Decimal(0), kaza_limit - onceki) if kaza_limit is not None else None
    garame = bool(remaining_agg is not None and total_capped > remaining_agg and total_capped > 0)
    if not garame:
        ratio_str = "1"
        payouts = [c["kisi_limiti_sonrasi"] for c in claims]
    else:
        assert remaining_agg is not None
        ratio = remaining_agg / total_capped
        ratio_str = str(ratio.quantize(Decimal("0.000001"), ROUND_HALF_UP))
        exact = [c["kisi_limiti_sonrasi"] * ratio for c in claims]
        floored = [(v // CENT) * CENT for v in exact]
        diff_cents = int(((remaining_agg - sum(floored, Decimal(0))) / CENT).to_integral_value(ROUND_HALF_UP))
        order = sorted(range(len(claims)), key=lambda i: (exact[i] - floored[i], claims[i]["kisi_limiti_sonrasi"], -i), reverse=True)
        payouts = list(floored)
        for i in order[:max(0, diff_cents)]:
            payouts[i] += CENT
    rows_out = []
    total_payout = Decimal(0)
    total_excess = Decimal(0)
    for c, pay in zip(claims, payouts):
        excess = max(Decimal(0), c["talep"] - pay)
        total_payout += pay
        total_excess += excess
        rows_out.append({
            "etiket": c["etiket"],
            "talep": _money(c["talep"]),
            "kisi_limiti_sonrasi": _money(c["kisi_limiti_sonrasi"]),
            "sigortaci_odemesi": _money(pay),
            "asan_bakiye": _money(excess),
        })
    notes = [
        f"KTK m.96 garame (orantılı paylaştırma): {'uygulandı' if garame else 'gerekmedi (toplam talep kalan kaza limitini aşmıyor)'} ({SOURCES['garame']}).",
        "Teminat limitini aşan bakiye sigortacının sorumluluğu dışındadır; genel hükümlere göre zarar sorumlusundan talep edilebilir.",
    ]
    if muafiyet > 0:
        notes.append(f"Her talepten kişi başı limit öncesi {_money(muafiyet)} TL poliçe muafiyeti düşüldü.")
    if onceki > 0:
        notes.append(f"Kaza başı limitten önceki limit kullanımı ({_money(onceki)} TL) düşüldü.")
    return {
        "garame_uygulandi": garame,
        "garame_orani": ratio_str,
        "kalan_kaza_limiti": _money(remaining_agg) if remaining_agg is not None else None,
        "toplam_talep": _money(total_claim),
        "toplam_sigortaci_odemesi": _money(total_payout),
        "toplam_asan_bakiye": _money(total_excess),
        "hak_sahipleri": rows_out,
        "varsayimlar": notes,
    }
