# 2.1. Aktif ve Pasif Sinyal Taksonomisi

> *"Bilgi güçtür; ancak bağlamından koparılmış veri yalnızca gürültüdür."*  
> — **Nate Silver** (*The Signal and the Noise*)

Statik bir ICP listesine rastgele bir günde soğuk e-posta göndermek, bir alıcının tam o anda bütçe ve aciliyet penceresinde olması üzerine kör bir bahis oynamaktır. B2B pazarlarda herhangi bir anda hedef pazarınızın (TAM) yalnızca **%3 ila %5'i** aktif olarak bir çözüm arayışındadır. GTM Mühendisliğinin temel görevi, geriye kalan %95'i spam ile yormak yerine; dijital ayak izlerinden bu aktif %5'i ve yakında aktifleşecek %15'i **matematiksel kesinlikle tespit etmektir**.

Bu bölümde niyet sinyallerini (**Intent Signals**) kaynak sahipliğine göre (1P, 2P, 3P) sınıflandıracak, zamanla değer kaybını **üstel sönümleme (exponential decay)** ile modelleyecek ve gürültüyü filtreleyen bileşik bir niyet skorlama matrisi inşa edeceğiz.

---

## 1. Sinyal Taksonomisi: 1P, 2P ve 3P Sinyaller

Sinyaller iki eksende sınıflandırılır: **Kaynak Sahipliği (1P / 2P / 3P)** ve **Niyet Türü (Aktif vs. Pasif)**.

| Kategori | Kaynak Sahipliği | Somut B2B Örnekleri | Tipik Güven (Precision) | Tipik Kapsama (Recall) | Yarı Ömür ($t_{1/2}$) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1P (Birinci Taraf)** | Kendi mülkleriniz (Ürün, Web, Dokümantasyon) | Fiyatlandırma sayfasında >90 sn kalma, API dokümantasyonunda SSO/SAML araması, ücretsiz planda koltuk/kota limitinin %85'ine ulaşma, `docs.sirket.com` üzerinde 3 farklı çalışanın aynı hafta aktif olması | Çok Yüksek (%60–90) | Düşük (Yalnızca sizi bilenler) | 2 – 7 gün |
| **2P (İkinci Taraf)** | Ekosistem & Pazar Yerleri | G2/Capterra kategori karşılaştırma incelemesi, entegrasyon ortağının (örn. Snowflake/AWS Marketplace) ortak müşteri sinyali, topluluk Slack/Discord/Reddit'te rakip şikayeti | Yüksek (%35–60) | Orta | 7 – 21 gün |
| **3P (Üçüncü Taraf)** | Açık Web ve Kamusal Kayıtlar | Kariyer sayfasında "SOC2 Compliance" veya "Data Platform Engineer" ilanı, DNS MX/SPF kaydında yeni SaaS aracı eklenmesi, Seri A/B yatırım duyurusu, yeni VP of Engineering/Sales atanması, GitHub deposunda yüksek yıldız/commit ivmesi | Orta (%15–40) | Çok Yüksek (Tüm TAM) | 14 – 60 gün |

### Aktif vs. Pasif Sinyaller

* **Aktif Sinyaller (Explicit / Active Intent):** Alıcının doğrudan bir problemi çözmek için aksiyon aldığını gösterir (örn. fiyatlandırma sayfası ziyareti, G2 karşılaştırması, rakip API anahtarının kaldırılması, RFP/ihale ilanı). **Tepki süresi:** Dakikalar–saatler.
* **Pasif / Yapısal Sinyaller (Implicit / Structural Change):** Alıcının yakında bir acı noktası yaşayacağını haber veren öncü göstergelerdir (örn. yeni CTO atanması — ilk 90 gün bütçe ve araç değişikliği penceresi; 20 milyon dolarlık Seri B — ölçeklenme darboğazı; 5 yeni satış temsilcisi ilanı — CRM ve veri altyapısı baskısı). **Tepki süresi:** Günler–haftalar.

---

## 2. Sinyal Yarı Ömrü ve Üstel Sönümleme (Exponential Decay)

Bir sinyalin değeri zamandan bağımsız değildir. Dün fiyatlandırma sayfanızı ziyaret eden bir CTO ile 45 gün önce ziyaret eden bir CTO aynı skoru almamalıdır. Sinyal mühendisliğinde zaman sönümlemesi, radyoaktif bozunma denklemine özdeş olan **üstel sönümleme (exponential decay)** fonksiyonuyla modellenir:

$$S(t) = S_0 \cdot e^{-\lambda t}$$

Burada:
* $S_0$: Sinyalin oluştuğu andaki ($t = 0$) taban ağırlığı ve güven skoru çarpımı ($S_0 = w_{\text{base}} \cdot c_{\text{confidence}}$).
* $t$: Sinyalin oluşmasından bu yana geçen süre (gün cinsinden, $t \ge 0$).
* $\lambda$: Sönümleme sabiti (decay constant), sinyalin **yarı ömrü ($t_{1/2}$)** üzerinden belirlenir:

$$\lambda = \frac{\ln(2)}{t_{1/2}} \approx \frac{0.6931}{t_{1/2}}$$

Bu formül sayesinde bir sinyalin yaşı tam $t_{1/2}$ güne ulaştığında skoru tam olarak yarıya iner ($S(t_{1/2}) = 0.5 \cdot S_0$).

```text
Sinyal Skoru S(t)
100 |*
    | *  (1P Fiyatlandırma Ziyareti: t_1/2 = 3 gün -> Hızlı sönümleme)
 75 |  *   . . .
    |   *         . . .  (3P Yeni VP Ataması: t_1/2 = 30 gün -> Yavaş sönümleme)
 50 |....*............... . . .
    |      *                    . . . .
 25 |        *                          . . . . .
    |            *                                . . . .
  0 +----+----+----+----+----+----+----+----+----+----+----► Zaman (Gün)
    0    3    6    9   12   15   20   25   30   40   50
```

### 2.1. Bileşik Niyet Skoru ve Doygunluk (Saturation / Diminishing Returns)

Bir şirketten aynı hafta içinde 15 adet düşük kaliteli blog ziyareti geldiğinde, bunları doğrusal olarak toplarsanız (`15 × 5 = 75`) yanlış pozitif (false positive) bir "sıcak hesap" alarmı üretirsiniz. Bunu önlemek için iki mekanizma birlikte uygulanır:

1. **Tür Bazlı Tavan (Per-Type Cap):** Aynı `signal_type` için toplam katkı belirli bir tavanı (örn. `max_type_contribution = 25`) aşamaz.
2. **Çeşitlilik Çarpanı (Multi-Signal Synergy Bonus):** Farklı kategorilerden (örneğin 1P dokümantasyon ziyareti + 3P iş ilanı + 3P teknoloji eklemesi) eşzamanlı sinyal gelmesi **bağımsız doğrulama (corroboration)** sağlar ve skoru logaritmik olarak güçlendirir:

$$\text{Composite\_Intent}(a, t_{\text{now}}) = 100 \cdot \left(1 - \exp\left(-\frac{\gamma \cdot \sum_{k \in \mathcal{K}} \min\left(C_k, \sum_{i \in \mathcal{S}_{a,k}} S_{i,0} e^{-\lambda_k \Delta t_i}\right)}{100}\right)\right)$$

Burada $\gamma = 1 + 0.15 \cdot (\text{distinct\_signal\_types} - 1)$ çeşitlilik çarpanıdır. Dıştaki $1 - e^{-x}$ dönüşümü (soft saturation), skorun her zaman $[0, 100)$ aralığında pürüzsüz biçimde sınırlandırılmasını garantiler.

---

## 3. Sinyal-Gürültü Filtreleme (Signal-to-Noise Pipeline)

Ham veri kaynakları son derece gürültülüdür. Her sinyal `gtm.signals` tablosuna girmeden önce 4 aşamalı bir gürültü filtresinden geçirilmelidir:

```text
Ham Gözlem ─► [1. Bot & İç Trafik] ─► [2. Tekrar/Cooldown] ─► [3. Bağlam/NLP] ─► [4. ICP Kapısı] ─► Temiz Sinyal
               (ASN, UA, çalışan IP)   (Idempotency + 14g)    (Doğru departman?)  (TAM içinde mi?)
```

| Gürültü Kaynağı | Somut Örnek | Mühendislik Filtresi |
| :--- | :--- | :--- |
| **Bot & Tarayıcı Trafiği** | Veri merkezi IP'lerinden gelen fiyatlandırma sayfası ziyaretleri | ASN blok listesi (AWS/GCP/Azure/DigitalOcean) + JS yürütme kanıtı + oturum süresi > 10 sn |
| **Mükerrer İlan Yenileme** | Şirketin aynı iş ilanını her Pazartesi silip yeniden yayınlaması | Başlık + normalize edilmiş açıklama metni üzerinde **SimHash / MinHash** benzerliği > 0.85 ise bastır |
| **Yanlış Departman Eşleşmesi** | "Snowflake" kelimesinin bir perakende şirketinin kış kampanyası metninde geçmesi | Bağlamsal sınıflandırıcı (regex + küçük LLM / zero-shot classifier) ve `confidence_score >= 0.75` eşiği |
| **Mevcut Müşteri / Rakip** | Kendi müşterinizin dokümantasyon okumasını yeni satış sinyali sanmak | `accounts` tablosuyla anlık join (`is_customer = FALSE AND is_competitor = FALSE`) |

---

## 4. Python ile Bileşik Sinyal Sönümleme ve Skorlama Motoru

```python
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List

from pydantic import BaseModel, Field


class SignalRule(BaseModel):
    signal_type: str
    party: str  # "1P", "2P", "3P"
    base_weight: float
    half_life_days: float
    max_type_cap: float  # Aynı sinyal türünün tek başına verebileceği azami ham puan


# Üretim Sinyal Matrisi Konfigürasyonu (YAML/DB'den yüklenebilir)
SIGNAL_CATALOG: Dict[str, SignalRule] = {
    "pricing_page_deep_visit": SignalRule(
        signal_type="pricing_page_deep_visit", party="1P", base_weight=35.0, half_life_days=3.0, max_type_cap=45.0
    ),
    "plg_quota_threshold_85": SignalRule(
        signal_type="plg_quota_threshold_85", party="1P", base_weight=50.0, half_life_days=5.0, max_type_cap=50.0
    ),
    "g2_category_comparison": SignalRule(
        signal_type="g2_category_comparison", party="2P", base_weight=28.0, half_life_days=10.0, max_type_cap=35.0
    ),
    "job_posting_target_role": SignalRule(
        signal_type="job_posting_target_role", party="3P", base_weight=22.0, half_life_days=21.0, max_type_cap=35.0
    ),
    "tech_stack_competitor_added": SignalRule(
        signal_type="tech_stack_competitor_added", party="3P", base_weight=30.0, half_life_days=30.0, max_type_cap=30.0
    ),
    "exec_hire_vp_or_c_level": SignalRule(
        signal_type="exec_hire_vp_or_c_level", party="3P", base_weight=25.0, half_life_days=45.0, max_type_cap=30.0
    ),
}


class RawSignal(BaseModel):
    signal_type: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    occurred_at: datetime


class IntentScoreBreakdown(BaseModel):
    composite_score: float
    active_signal_count: int
    distinct_signal_types: int
    synergy_multiplier: float
    contributions_by_type: Dict[str, float]
    action_band: str  # HOT_NOW, WARM_NURTURE, MONITOR


def compute_composite_intent(
    signals: List[RawSignal],
    now: datetime | None = None,
    min_confidence: float = 0.65,
) -> IntentScoreBreakdown:
    ref_time = now or datetime.now(timezone.utc)
    raw_by_type: Dict[str, float] = defaultdict(float)
    active_count = 0

    for sig in signals:
        if sig.confidence < min_confidence:
            continue
        rule = SIGNAL_CATALOG.get(sig.signal_type)
        if not rule:
            continue

        age_days = max(0.0, (ref_time - sig.occurred_at).total_seconds() / 86400.0)
        # 5 yarı ömürden eski sinyaller (< %3.1 etki) hesaplamadan elenir
        if age_days > rule.half_life_days * 5.0:
            continue

        lam = math.log(2.0) / rule.half_life_days
        decayed_value = (rule.base_weight * sig.confidence) * math.exp(-lam * age_days)
        raw_by_type[sig.signal_type] += decayed_value
        active_count += 1

    # Tür bazlı tavan (diminishing returns) uygula
    capped_contributions: Dict[str, float] = {}
    for sig_type, total_val in raw_by_type.items():
        cap = SIGNAL_CATALOG[sig_type].max_type_cap
        capped_contributions[sig_type] = round(min(total_val, cap), 2)

    distinct_types = len(capped_contributions)
    if distinct_types == 0:
        return IntentScoreBreakdown(
            composite_score=0.0,
            active_signal_count=0,
            distinct_signal_types=0,
            synergy_multiplier=1.0,
            contributions_by_type={},
            action_band="MONITOR",
        )

    synergy_multiplier = 1.0 + 0.15 * (distinct_types - 1)
    effective_raw = sum(capped_contributions.values()) * synergy_multiplier

    # Soft saturation: [0, 100) aralığına pürüzsüz sıkıştırma
    composite = 100.0 * (1.0 - math.exp(-effective_raw / 65.0))
    composite = round(composite, 2)

    if composite >= 70.0:
        band = "HOT_NOW"       # Anında otonom araştırma + öncelikli erişim
    elif composite >= 40.0:
        band = "WARM_NURTURE"  # Sinyal odaklı kişiselleştirilmiş sekans
    else:
        band = "MONITOR"       # İzlemeye devam

    return IntentScoreBreakdown(
        composite_score=composite,
        active_signal_count=active_count,
        distinct_signal_types=distinct_types,
        synergy_multiplier=round(synergy_multiplier, 2),
        contributions_by_type=capped_contributions,
        action_band=band,
    )
```

---

## 5. Karar Matrisi: ICP Fit × Composite Intent

Sinyal skoru tek başına aksiyon belirlemez; Modül 1.1'de hesaplanan ICP Uyumu (`icp_score`) ile 2 boyutlu matriste kesiştirilir:

| | **Yüksek Intent ($\ge 70$)** | **Orta Intent ($40 - 69$)** | **Düşük Intent ($< 40$)** |
| :--- | :--- | :--- | :--- |
| **Tier 1 ICP ($\ge 80$)** | **P0 — Acil Müdahale:** Otonom Deep Research + Özel AE uyarısı + 15 dk içinde çok kanallı erişim | **P1 — Hedefli Sekans:** Sinyale özel bağlamsal e-posta + LinkedIn dokunuşu | **P3 — Pasif CDC:** Haftalık değişiklik izleme, gereksiz soğuk mesaj atma |
| **Tier 2 ICP ($60 - 79$)** | **P1 — Tam Otonom Akış:** Ajan tabanlı kişiselleştirilmiş sekans (insan müdahalesi olmadan) | **P2 — Düşük Maliyetli Sekans:** Yalnızca e-posta kanalı, standart zenginleştirme | **Arşiv / İzle:** Zenginleştirme bütçesi harcama |
| **Diskalifiye / Tier 3** | **Self-Serve Yönlendirme:** Otomatik ürün/dokümantasyon rehberi (satış kapasitesi harcama) | **Yoksay** | **Yoksay** |

---

## Mühendislik Kontrol Listesi

- [ ] Her sinyal türü için kaynak sınıfı (`1P`/`2P`/`3P`), taban ağırlık (`base_weight`), yarı ömür (`half_life_days`) ve tür tavanı (`max_type_cap`) merkezi bir katalogda tanımlandı mı?
- [ ] Sinyal skorları statik olarak değil, sorgu/tetikleme anındaki zamana göre üstel sönümleme ($e^{-\lambda \Delta t}$) ile dinamik hesaplanıyor mu?
- [ ] Tek bir sinyal türünün (örn. 20 blog tıklaması) sahte pozitif alarm üretmesini engelleyen tür bazlı tavan (`max_type_cap`) aktif mi?
- [ ] Bot/veri merkezi IP trafiği, mevcut müşteriler ve mükerrer iş ilanı yenilemeleri (cooldown / SimHash) veri ambarına girmeden filtreleniyor mu?
- [ ] Aksiyon yönlendirmesi yalnızca niyet skoruna göre değil, `ICP Fit × Composite Intent` matrisine göre mi yapılıyor?

---

**Önceki Modül:** [1.3. Modern GTM Veri Yığını ve Veri Ambarı Şeması](../01-ilk-prensipler-ve-gelir-mimarisi/03-gtm-veri-ambari-semasi.md)  
**Sonraki Bölüm:** [2.2. Dayanıklı Web Kazıma Mimarisi ve Hız Yönetimi](./02-dayanikli-web-kazima-ve-anti-bot.md)
